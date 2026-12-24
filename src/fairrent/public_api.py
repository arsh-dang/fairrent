"""The public demo mode's API (SPEC 15, ADR-0025): the local API, narrowed.

No model, no free text. A visitor sends the four form values and approves or rejects; the area is
matched to a list loaded at start-up before anything is stored. Each run belongs to the visitor who
started it and is gone after 24 hours.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import logging
import math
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

from fairrent import api, ask, db, dbconfig, hardening, public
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
ADDRESS_HEADER = "X-FairRent-Address"  # set by the web server from the platform's own header
STREAMS_PER_ADDRESS = 2
DB_WAIT_S = 10.0  # for a database slot, before 503
MAX_IN_FLIGHT = 64  # connections the server holds at once; past it, 503 (load test, ADR-0025)


class PublicRun(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request: FormRequest


class PublicDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]
    draft_version: int = Field(strict=True, ge=1)


class _OwnedRun(api.CreateRun):
    owner_hash: str = Field(exclude=True)
    address_hash: str = Field(exclude=True)


def _owner_hash(visitor: str) -> str:
    return hashlib.sha256(visitor.encode()).hexdigest()


def _run_id(visitor: str, key: uuid.UUID) -> str:
    """The server's own id: another visitor's id sent as a key names a different run (AC-130)."""
    mixed = hmac.new(visitor.encode(), key.bytes, hashlib.sha256).digest()
    return str(uuid.UUID(bytes=mixed[:16], version=4))


def _network(address: str | None) -> str:
    """One visitor's network: an IPv4 address, or the /64 of an IPv6 one (AC-132)."""
    try:
        found = ipaddress.ip_address(address or "")
    except ValueError:
        raise api.ApiError(422, "INVALID", fields=["body"]) from None
    if isinstance(found, ipaddress.IPv6Address):
        if found.ipv4_mapped is None:
            return str(ipaddress.ip_network((found.packed[:8] + bytes(8), 64)))
        found = found.ipv4_mapped
    return str(found)


class _Slots(threading.BoundedSemaphore):
    """The database slots, waited for only so long: a queue with no end helps nobody."""

    def __enter__(self, blocking: bool = True, timeout: float | None = None) -> bool:
        if not self.acquire(timeout=DB_WAIT_S):
            raise api.ApiError(503, "SERVER_BUSY", retry_after=api.BUSY_RETRY_S)
        return True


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
        address_secret: bytes,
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
        self._db = _Slots(api.MAX_DB_REQUESTS)
        self._secret = address_secret
        self._open: dict[str, int] = {}  # streams by address hash
        self._over: dict[str, float] = {}  # address hash -> when it may ask again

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

    def _address_hash(self, address: str | None) -> str:
        return hmac.new(self._secret, _network(address).encode(), hashlib.sha256).hexdigest()

    def _count(self, who: str) -> None:
        """Count a run request, or refuse it. A refused address is remembered until it may ask
        again, so repeating does not use a database slot."""
        now = time.monotonic()
        with self._mutex:
            left = self._over.get(who, 0.0) - now
        if left <= 0:
            with self._db:
                full = self.store.hit(who)
            if full and full[0] == "all":  # not this address's doing, so it is not remembered
                raise api.ApiError(429, "SERVER_BUSY", retry_after=full[1])
            wait = full[1] if full else None
            with self._mutex:
                self._over = {key: until for key, until in self._over.items() if until > now}
                if wait is not None:
                    self._over[who] = now + wait
            if wait is None:
                return
            left = wait
        raise api.ApiError(429, "RATE_LIMITED", retry_after=math.ceil(left))

    def open_address_stream(self, run_id: str, address: str | None) -> Callable[[], None]:
        """Take one of the address's streams and one of the server's; returns the release."""
        who = self._address_hash(address)
        with self._mutex:
            if self._open.get(who, 0) >= STREAMS_PER_ADDRESS:
                raise api.ApiError(429, "TOO_MANY_STREAMS", retry_after=api.BUSY_RETRY_S)
            self._open[who] = self._open.get(who, 0) + 1

        def release_address() -> None:
            with self._mutex:
                self._open[who] -= 1
                if not self._open[who]:
                    del self._open[who]

        try:
            self.open_stream(run_id)
        except BaseException:
            release_address()
            raise

        def release() -> None:
            release_address()
            self.close_stream()

        return release

    def ask(
        self, visitor: str | None, address: str | None, key: uuid.UUID, body: PublicRun
    ) -> dict[str, str]:
        if visitor is None or not _VISITOR.fullmatch(visitor):
            raise api.ApiError(422, "INVALID", fields=["body"])
        who = self._address_hash(address)
        self._count(who)  # before matching: refused areas count too
        request = self._matched(body.request)  # before anything is stored (AC-129)
        owned = _OwnedRun(
            request=request, synthetic=False, owner_hash=_owner_hash(visitor), address_hash=who
        )
        try:
            return self.create(_run_id(visitor, key), owned)
        except api.ApiError as refused:
            # the shared slots are counted first: the owner of a working run is still shown it
            if refused.code != "SERVER_BUSY":
                raise
            with self._db:
                working = self.store.working_for(owned.owner_hash, who)
            if working is None:
                raise
            raise api.ApiError(
                429, "RUN_ACTIVE", retry_after=api.BUSY_RETRY_S, run_id=working
            ) from None

    def _admit(self, run_id: str, body: api.CreateRun) -> tuple[str, int | None]:
        if not isinstance(body, _OwnedRun):
            raise TypeError("a public run always has an owner")
        outcome, working = self.store.admit_owned(run_id, body.owner_hash, body.address_hash)
        if outcome == "busy":
            own = {"run_id": working} if working else {}
            raise api.ApiError(429, "RUN_ACTIVE", retry_after=api.BUSY_RETRY_S, **own)
        if outcome == "full":
            raise api.ApiError(429, "SERVER_BUSY", retry_after=self.store.room_in_s())
        if outcome == "new":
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
Address = Annotated[str | None, Header(alias=ADDRESS_HEADER)]


def create_app(service: PublicService) -> FastAPI:
    app = api.base_app(service)

    @app.post("/runs", status_code=202)
    def create(
        body: PublicRun,
        key: Annotated[uuid.UUID, Header(alias="Idempotency-Key")],
        visitor: Visitor = None,
        address: Address = None,
    ) -> dict[str, str]:
        return service.ask(visitor, address, key, body)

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
    def events(run_id: str, visitor: Visitor = None, address: Address = None) -> StreamingResponse:
        service.own(run_id, visitor)
        release = service.open_address_stream(run_id, address)
        return api.event_stream(service, run_id, release)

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
    hardening.make_undumpable()  # this process holds the database passwords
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
                address_secret=settings.address_secret,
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
            create_app(service),
            host=api.HOST,
            port=port,
            access_log=False,
            log_config=None,
            limit_concurrency=MAX_IN_FLIGHT,
        )
    finally:
        restore()
    return 0
