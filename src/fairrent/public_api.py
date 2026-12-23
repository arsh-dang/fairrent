"""The public demo mode's API (SPEC 15, ADR-0025): the local API, narrowed.

No model, no free text. A visitor sends the four form values and approves or rejects; the area is
matched to a list loaded at start-up before anything is stored. Each run belongs to the visitor who
started it and is gone after 24 hours.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from typing import Annotated, Any, Literal

import psycopg
from fastapi import FastAPI, Header
from pydantic import BaseModel, ConfigDict, Field
from starlette.responses import JSONResponse, StreamingResponse

from fairrent import api, ask, db, dbconfig, public
from fairrent.adapters.errors import AdapterError
from fairrent.adapters.nsw_bond import AreaIndex, load_area_index
from fairrent.agent import rules
from fairrent.agent.llm import UNMETERED, LLMClient
from fairrent.agent.state import FormRequest
from fairrent.agent.tools import Tools
from fairrent.checkpoints import PurgeResult
from fairrent.config import Config, ConfigError
from fairrent.public_store import RUN_LIFE, PublicStore, PurgeStore, role_problems
from fairrent.redact import Redactor, install_logging_redaction

log = logging.getLogger(__name__)

APPROVER = "the person who asked"  # never a configured name (AC-130)
VISITOR_HEADER = "X-FairRent-Visitor"  # set by the web server from its own cookie
_VISITOR = re.compile(r"[0-9a-f]{64}")
PURGE_EVERY_S = 3600.0


class PublicRun(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request: FormRequest


class PublicDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]
    draft_version: int = Field(strict=True, ge=1)


class _OwnedRun(api.CreateRun):
    owner_hash: str = Field(exclude=True)


def _owner_hash(visitor: str) -> str:
    return hashlib.sha256(visitor.encode()).hexdigest()


def _run_id(visitor: str, key: uuid.UUID) -> str:
    """The server's own id: another visitor's id sent as a key names a different run (AC-130)."""
    mixed = hmac.new(visitor.encode(), key.bytes, hashlib.sha256).digest()
    return str(uuid.UUID(bytes=mixed[:16], version=4))


def _no_model(prompt: str) -> str:
    raise RuntimeError("public mode has no model")


class PublicService(api.Service):
    store: PublicStore
    writer = False
    named_fields = frozenset(
        {*PublicRun.model_fields, *PublicDecision.model_fields, *FormRequest.model_fields}
        | {"Idempotency-Key", "body"}
    )

    def __init__(
        self,
        cfg: Config,
        *,
        token: str,
        store: PublicStore,
        purger: PurgeStore,
        redactor: Redactor,
        areas: AreaIndex,
        make_tools: Callable[[], Tools],
        submit: Callable[[Callable[[], None]], object],
        **over: Any,
    ) -> None:
        super().__init__(
            cfg,
            api.ApiSettings(token, APPROVER, None, 0.0),
            store,
            redactor,
            make_client=lambda: LLMClient(_no_model, cfg.model, redactor, UNMETERED),
            make_tools=make_tools,
            submit=submit,
            **over,
        )
        self.areas, self.purger = areas, purger

    def _gate(self, body: api.CreateRun) -> None:
        """No model reads anything here, so the free tier's rule has nothing to guard."""

    def _matched(self, request: FormRequest) -> FormRequest:
        try:
            kept = self.areas.match(request.area_text)
        except AdapterError as exc:
            extra: dict[str, Any] = {}
            if exc.candidates:
                extra["candidates"] = exc.candidates
            # one of the fixed state names, never the typed text
            found = {
                "area_text": request.area_text,
                "state": self.areas.other_state(request.area_text),
            }
            if state := rules.uncovered_state(found):
                extra["uncovered_state"] = state
            raise api.ApiError(422, exc.code, **extra) from None
        return request.model_copy(update={"area_text": kept})

    def ask(self, visitor: str | None, key: uuid.UUID, body: PublicRun) -> dict[str, str]:
        if visitor is None or not _VISITOR.fullmatch(visitor):
            raise api.ApiError(422, "INVALID", fields=["body"])
        request = self._matched(body.request)  # before anything is stored (AC-129)
        owned = _OwnedRun(request=request, synthetic=False, owner_hash=_owner_hash(visitor))
        return self.create(_run_id(visitor, key), owned)

    def _admit(self, run_id: str, body: api.CreateRun) -> tuple[str, int | None]:
        if not isinstance(body, _OwnedRun):
            raise TypeError("a public run always has an owner")
        if self.store.admit_owned(run_id, body.owner_hash):
            return "new", 0  # nothing is spent, so there is nothing to reserve
        self._row(run_id)  # an expired run is not started a second time
        return "exists", None

    def own(self, run_id: str, visitor: str | None) -> None:
        """404, exactly as for an unknown run, unless this visitor started it (AC-130)."""
        with self._db:  # anyone can ask: stay inside the role's connection limit
            row = self.store.get_run(run_id)
        stored = (row or {}).get("owner_hash")
        if (
            stored is None
            or visitor is None
            or not _VISITOR.fullmatch(visitor)
            or not hmac.compare_digest(str(stored), _owner_hash(visitor))
        ):
            raise api.ApiError(404, "NOT_FOUND")

    def _view(self, run_id: str) -> dict[str, Any]:
        seen = super()._view(run_id)
        if seen["expires_at"] is not None:  # the run goes before the approval time would
            seen["expires_at"] = (self._row(run_id)["created_at"] + RUN_LIFE).isoformat()
        return seen

    def purge(self) -> PurgeResult:
        return self.purger.purge(apply=True)


# at module level: an annotation is read from here
Visitor = Annotated[str | None, Header(alias=VISITOR_HEADER)]


def create_app(service: PublicService) -> FastAPI:
    app = api.base_app(service)

    @app.post("/runs", status_code=202)
    def create(
        body: PublicRun,
        key: Annotated[uuid.UUID, Header(alias="Idempotency-Key")],
        visitor: Visitor = None,
    ) -> dict[str, str]:
        return service.ask(visitor, key, body)

    @app.get("/runs/{run_id}")
    def read(run_id: str, visitor: Visitor = None) -> dict[str, Any]:
        service.own(run_id, visitor)
        return service.view(run_id)

    @app.post("/runs/{run_id}/decision")
    def decide(run_id: str, body: PublicDecision, visitor: Visitor = None) -> JSONResponse:
        service.own(run_id, visitor)
        answer = api.Decision(decision=body.decision, draft_version=body.draft_version)
        status, payload = service.decide(run_id, answer)
        return JSONResponse(payload, status_code=status)

    @app.get("/runs/{run_id}/events")
    def events(run_id: str, visitor: Visitor = None) -> StreamingResponse:
        service.own(run_id, visitor)
        return api.event_stream(service, run_id)

    return app


_TRACEBACKS = ("Traceback (most recent call last):", "+ Exception Group Traceback")


def _class_only(text: str) -> str:
    """A message with any traceback in it cut down to the exception's class name. The class line is
    the first unindented line under the header, so the exception's own words are never read."""
    found = [(text.find(mark), mark) for mark in _TRACEBACKS if mark in text]
    if not found:
        return text
    start, mark = min(found)
    name = "ExceptionGroup"
    if mark == _TRACEBACKS[0]:
        under = text[start:].splitlines()[1:]
        line = next((line for line in under if not line.startswith(" ")), "")
        named = re.match(r"[A-Za-z_][\w.]*", line)
        name = named.group() if named else "error"
    return f"{text[:start].rstrip()} {name}".strip()


class NoDetail(logging.Filter):
    """The host keeps these logs, and an error's text can hold the database's address or a run's
    values: keep the error's class and drop the rest (AC-133). Redaction has already turned the
    arguments and the exception into text by the time a filter runs."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = _class_only(record.getMessage())
        if record.exc_info and record.exc_info[0] is not None:
            message = f"{message} ({record.exc_info[0].__name__})"
        elif record.exc_text:
            message = f"{message} ({_class_only(record.exc_text)})"
        record.msg, record.args = message, ()
        record.exc_info = record.exc_text = record.stack_info = None
        return True


def _purge_hourly(service: PublicService, wait: Callable[[float], None] = time.sleep) -> None:
    while True:
        wait(PURGE_EVERY_S)
        try:
            service.purge()
        except Exception as exc:  # one failure must not end the deleting; names only
            log.error("purge failed: %s", type(exc).__name__)


def serve(
    environ: Mapping[str, str],
    *,
    port: int,
    live: bool,
    from_file: Mapping[str, str] | None = None,
    say: Callable[[str], None] = print,
) -> int:
    """`fairrent serve` with FAIRRENT_MODE=public: check everything, then listen on loopback."""
    try:
        settings = public.load_public(environ, from_file=from_file)
        if live:
            say("config error: public mode has no model, so --live is refused")
            return ask.EXIT_CONFIG
        redactor = Redactor.from_env(environ)
        store = PublicStore.from_env(environ)
        purger = PurgeStore.from_env(environ)
        tools = db.tools_connector(environ)
    except (ConfigError, dbconfig.DbConfigError, ValueError) as exc:
        say(f"config error: {exc}")
        return ask.EXIT_CONFIG

    restore = install_logging_redaction(redactor)
    try:
        logging.basicConfig()  # the host collects stderr
        root = logging.getLogger()
        root.setLevel(logging.WARNING)  # the command line had set INFO
        for handler in root.handlers:
            handler.addFilter(NoDetail())
        try:
            for connect in (store.connect, purger.connect, tools):
                with closing(connect()) as conn:
                    if problems := role_problems(conn):
                        say(f"config error: {'; '.join(problems)}")
                        return ask.EXIT_CONFIG
            with closing(tools()) as conn:
                areas = load_area_index(conn)
            if not areas.postcodes:
                say("config error: the database holds no rent data")
                return ask.EXIT_CONFIG
            pool = ThreadPoolExecutor(max_workers=api.MAX_ACTIVE_RUNS, thread_name_prefix="run")
            service = PublicService(
                settings.config,
                token=settings.token,
                store=store,
                purger=purger,
                redactor=redactor,
                areas=areas,
                make_tools=lambda: ask.stdio_tools(environ),
                submit=pool.submit,
            )
            service.sweep()
            service.purge()
        except psycopg.Error as exc:
            say(f"serve: FAILED, {dbconfig.classify_error(exc)}")
            return ask.EXIT_CONFIG
        threading.Thread(target=_purge_hourly, args=(service,), daemon=True).start()
        say(f"listening on http://{api.HOST}:{port} (public mode, no model)")

        import uvicorn

        uvicorn.run(  # no log config of its own: its records reach the filtered handler
            create_app(service), host=api.HOST, port=port, access_log=False, log_config=None
        )
    finally:
        restore()
    return 0
