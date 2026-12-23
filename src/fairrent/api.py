"""The local HTTP API (SPEC 14, ADR-0017).

`fairrent serve` listens on loopback only. Every request carries the bearer token; the approver is
a setting, never part of a request. A run executes in a background thread and pauses at approval
like any other: there is no auto-approve path. Responses and events never carry the renter's raw
message, revise notes, reason text or provider text.
"""

from __future__ import annotations

import hmac
import json
import logging
import math
import re
import threading
import time
import traceback
import uuid
from collections.abc import AsyncIterator, Callable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

import psycopg
from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse, StreamingResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from fairrent import ask, dbconfig, public
from fairrent.agent import graph as agent_graph
from fairrent.agent import rules
from fairrent.agent.budget import CallBudget, Limits
from fairrent.agent.limits import DEFAULT_LIMITS
from fairrent.agent.llm import UNMETERED, LLMClient, client_from_config
from fairrent.agent.state import MAX_REVISES, RAW_INPUT_MAX, FormRequest
from fairrent.agent.tools import Tools
from fairrent.apitoken import ApiConfigError, check_token
from fairrent.checkpoints import PostgresStore
from fairrent.config import Config, ConfigError, load_config
from fairrent.redact import Redactor, forbidden_debug_settings, install_logging_redaction

log = logging.getLogger(__name__)

HOST = "127.0.0.1"  # not configurable (ADR-0017)
ALLOWED_HOSTS = ("127.0.0.1", "localhost")
DEFAULT_LOG = Path(".fairrent/api.log")
MAX_BODY_BYTES = 4096
MAX_ACTIVE_RUNS = 2
MAX_STREAMS = 8
MAX_STREAM_S = 600.0
# Requests that may use the database at once. Each holds up to 3 connections and each of the 2 jobs
# about 4, so the role's limit of 20 (migration 001) is never reached by request traffic.
MAX_DB_REQUESTS = 3
BUSY_RETRY_S = 15  # a slot or a stream frees when a run or a page finishes
DEFAULT_DAILY_SPEND_USD = 2.0
# Endings after which a billed model call may be missing from the run's usage.
COST_UNKNOWN = ("INTERNAL", "MODEL_UNAVAILABLE")
_ORIGIN = re.compile(r"https?://[A-Za-z0-9.-]+(:\d{1,5})?")
_FIELD_NAME = re.compile(r"[A-Za-z0-9_-]{1,40}")


class ApiError(Exception):
    def __init__(
        self, http: int, code: str, *, retry_after: int | None = None, **extra: Any
    ) -> None:
        super().__init__(code)
        self.http, self.code, self.extra = http, code, extra
        self.retry_after = retry_after


@dataclass(frozen=True)
class ApiSettings:
    token: str = field(repr=False)
    approver: str
    cors_origin: str | None = None
    daily_spend_usd: float = DEFAULT_DAILY_SPEND_USD


def load_api_settings(env: Mapping[str, str]) -> ApiSettings:
    token = check_token(env)
    approver = agent_graph.clean_label(env.get("FAIRRENT_APPROVER", ""), agent_graph.APPROVER_MAX)
    if not approver:
        raise ApiConfigError("FAIRRENT_APPROVER is not set")
    origin = env.get("FAIRRENT_CORS_ORIGIN") or None
    if origin is not None and not _ORIGIN.fullmatch(origin):
        raise ApiConfigError("FAIRRENT_CORS_ORIGIN must be one exact origin, such as http://host:1")
    spend = env.get("FAIRRENT_DAILY_SPEND_USD")
    try:
        cap = DEFAULT_DAILY_SPEND_USD if spend is None else float(spend)
    except ValueError:
        cap = math.nan
    if not (math.isfinite(cap) and cap >= 0):
        raise ApiConfigError("FAIRRENT_DAILY_SPEND_USD must be a number, 0 or more")
    return ApiSettings(token, approver, origin, cap)


class CreateRun(BaseModel):
    """Free text for the model to read, or the form's values for code to take (ADR-0021)."""

    model_config = ConfigDict(extra="forbid")
    message: str | None = Field(default=None, min_length=1, max_length=RAW_INPUT_MAX)
    request: FormRequest | None = None
    synthetic: StrictBool

    @model_validator(mode="after")
    def one_input(self) -> CreateRun:
        if (self.message is None) == (self.request is None):
            raise ValueError("give either message or request")
        return self


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "revise", "reject"]
    draft_version: int = Field(strict=True, ge=1)
    notes: str | None = Field(default=None, max_length=agent_graph.NOTES_MAX)


class _NoModel:
    """For reading state and delivering approve/reject, which make no model or tool call."""

    def complete(self, prompt: str) -> str:
        raise RuntimeError("no model call is allowed here")

    def call(self, name: str, args: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
        raise RuntimeError("no tool call is allowed here")


def _utc_now() -> datetime:
    return datetime.now(UTC)


class Service:
    writer = True  # public mode builds its graph with none (AC-127)
    # the only field names a refusal may repeat; None repeats any plain name (local mode)
    named_fields: frozenset[str] | None = None

    def __init__(
        self,
        cfg: Config,
        settings: ApiSettings,
        store: PostgresStore,
        redactor: Redactor,
        *,
        make_client: Callable[[], LLMClient],
        make_tools: Callable[[], Tools],
        submit: Callable[[Callable[[], None]], object],
        quota_exhausted: Callable[[], bool] = lambda: False,
        clock: Callable[[], datetime] = _utc_now,
        sleep: Callable[[float], None] = time.sleep,
        poll_s: float = 1.0,
    ) -> None:
        self.cfg, self.settings, self.store, self.redactor = cfg, settings, store, redactor
        self.make_client, self.make_tools, self.submit = make_client, make_tools, submit
        self.quota_exhausted, self.clock, self.sleep = quota_exhausted, clock, sleep
        self.poll_s = poll_s
        self.streams = 0
        self._db = threading.BoundedSemaphore(MAX_DB_REQUESTS)
        self._mutex = threading.Lock()
        self._active: set[str] = set()  # runs with a background job
        self._redrafting: dict[str, int] = {}  # run -> the draft version a redraft replaces
        self._deciding: set[str] = set()  # runs whose decision is being checked or delivered

    # ---- graphs ------------------------------------------------------------------------------

    @contextmanager
    def _agent(self, client: LLMClient, tools: Tools) -> Iterator[agent_graph.Agent]:
        with self.store.saver() as saver:
            yield agent_graph.build_graph(
                client,
                tools,
                checkpointer=saver,
                store=self.store,
                timezone=self.cfg.timezone,
                clock=lambda: self.clock(),
                end_on_replay_gap=True,  # a client must learn why (NO_RECORDING)
                writer=self.writer,
            )

    @contextmanager
    def _reader(self) -> Iterator[agent_graph.Agent]:
        nothing = _NoModel()
        client = LLMClient(nothing.complete, self.cfg.model, self.redactor, UNMETERED)
        with self._agent(client, nothing) as made:
            yield made

    def _snapshot(self, run_id: str) -> tuple[dict[str, Any], str | None]:
        with self._reader() as made:
            found = made.graph.get_state({"configurable": {"thread_id": run_id}})
        return dict(found.values), (found.next[0] if found.next else None)

    def sweep(self) -> list[str]:
        with self._reader() as made:
            return agent_graph.sweep(made, fatal=(psycopg.Error,))

    # ---- reading -----------------------------------------------------------------------------

    def _row(self, run_id: str) -> dict[str, Any]:
        row = self.store.get_run(run_id)
        if row is None:
            raise ApiError(404, "NOT_FOUND")
        return row

    def _status(self, run_id: str, row: Mapping[str, Any]) -> str:
        return "running" if run_id in self._active else str(row["status"])

    def _current_row(self, run_id: str) -> dict[str, Any]:
        """The run's row, after ending it as `expired` if its approval time has passed."""
        row = self._row(run_id)
        if row["status"] != "awaiting_approval" or run_id in self._active:
            return row
        values, _ = self._snapshot(run_id)
        expiry = agent_graph.approval_expiry(values)
        if expiry is None or self.clock() <= expiry:  # look first: locking would make others BUSY
            return row
        with self._reader() as made:
            agent_graph.expire(made, run_id)
        return self._row(run_id)

    def view(self, run_id: str) -> dict[str, Any]:
        with self._db:
            return self._view(run_id)

    def _view(self, run_id: str) -> dict[str, Any]:
        row = self._current_row(run_id)
        status = self._status(run_id, row)
        values, _ = self._snapshot(run_id)
        expires = agent_graph.approval_expiry(values) if status == "awaiting_approval" else None
        code = values.get("reason_code")
        if status == "error" and code is None:
            code = "INTERNAL"
        awaiting = status == "awaiting_approval"
        return {
            "run_id": run_id,
            "status": status,
            "reason_code": None if status in ("running", "awaiting_approval") else code,
            "redraft_error": values.get("redraft_error") if awaiting else None,
            "missing": values.get("missing") or [],
            "uncovered_state": (
                rules.uncovered_state(values.get("request")) if code == "OUT_OF_COVERAGE" else None
            ),
            "usage": {
                key: values.get(key, 0)
                for key in ("llm_calls", "tokens_total", "cost_usd", "active_s")
            },
            "expires_at": expires.isoformat() if expires else None,
            "draft": values.get("draft") if awaiting else None,
            "draft_version": values.get("draft_version") if awaiting else None,
            "revisions_left": (
                None
                if not awaiting
                else max(MAX_REVISES - int(values.get("revise_count", 0)), 0)
                if values.get("revisable", True)
                else 0
            ),
            "view": values.get("draft_view") if awaiting or status == "approved" else None,
            "approval_stamp": values.get("approval_stamp") if status == "approved" else None,
            "report": values.get("final_report") if status == "approved" else None,
        }

    def progress(self, run_id: str) -> dict[str, Any]:
        with self._db:
            row = self._current_row(run_id)
            values, step = self._snapshot(run_id)
            status = self._status(run_id, row)
            # until the redraft job writes a checkpoint, the run still reads as waiting at the
            # approval step: say what is in fact being done (AC-121)
            replacing = self._redrafting.get(run_id)
            if (
                status == "running"
                and step == "human_approval"
                and replacing is not None
                and replacing == values.get("draft_version")
            ):
                step = "draft_report"
            return {"status": status, "step": step, **rules.progress_facts(values, status)}

    async def events(self, run_id: str) -> AsyncIterator[str]:
        last: dict[str, Any] | None = None
        ends = time.monotonic() + MAX_STREAM_S
        try:
            while time.monotonic() < ends:
                now = await run_in_threadpool(self.progress, run_id)
                if now != last:
                    yield f"data: {json.dumps(now)}\n\n"
                    last = now
                if now["status"] != "running":
                    return
                yield ": heartbeat\n\n"
                await run_in_threadpool(self.sleep, self.poll_s)
        except (ApiError, psycopg.Error):
            return  # purged, or the database went away: the client asks again with GET

    def close_stream(self) -> None:
        with self._mutex:
            self.streams -= 1

    def open_stream(self, run_id: str) -> None:
        with self._db:
            self._row(run_id)
        with self._mutex:
            if self.streams >= MAX_STREAMS:
                raise ApiError(429, "TOO_MANY_STREAMS", retry_after=BUSY_RETRY_S)
            self.streams += 1

    # ---- starting and deciding ---------------------------------------------------------------

    def _reservation(self, used: float = 0.0) -> float:
        """Money to hold back for one job. Only a paid tier costs anything."""
        return max(DEFAULT_LIMITS.max_cost_usd - used, 0.0) if self.cfg.tier == "paid" else 0.0

    def _take_slot(self, run_id: str) -> None:
        """Call while holding the mutex."""
        if len(self._active) >= MAX_ACTIVE_RUNS:
            raise ApiError(429, "SERVER_BUSY", retry_after=BUSY_RETRY_S)
        self._active.add(run_id)

    def _release(self, run_id: str) -> None:
        with self._mutex:
            self._active.discard(run_id)
            self._redrafting.pop(run_id, None)

    def create(self, run_id: str, body: CreateRun) -> dict[str, str]:
        with self._db:
            return self._create(run_id, body)

    def _gate(self, body: CreateRun) -> None:
        """A free tier model may be sent synthetic input only (SPEC 12)."""
        if not body.synthetic and not self.cfg.allow_real_user_data:
            raise ApiError(403, "SYNTHETIC_REQUIRED")

    def _create(self, run_id: str, body: CreateRun) -> dict[str, str]:
        self._gate(body)
        row = self.store.get_run(run_id)
        if row is not None:  # the same key again: report, never start twice
            return {"run_id": run_id, "status": self._status(run_id, row)}
        if self.quota_exhausted():
            raise ApiError(503, "MODEL_QUOTA")
        with self._mutex:
            if run_id in self._active:
                return {"run_id": run_id, "status": "running"}
            self._take_slot(run_id)
        try:
            outcome, reservation = self.store.admit(
                run_id, amount=self._reservation(), cap=self.settings.daily_spend_usd
            )
            if outcome == "rate":
                raise ApiError(429, "RATE_LIMITED", retry_after=self.store.retry_after_s())
            if outcome == "spend":
                raise ApiError(429, "SPEND_LIMIT", retry_after=self.store.next_day_s())
            if reservation is not None:  # only a new run gets one
                asked = body.request or str(body.message)
                self._submit(
                    run_id,
                    reservation,
                    0.0,
                    lambda made: agent_graph.start_run(
                        made, asked, as_of=date.today(), run_id=run_id
                    ),
                )
            else:
                self._release(run_id)
        except BaseException:
            self._release(run_id)
            raise
        return {"run_id": run_id, "status": "running"}

    def _submit(
        self,
        run_id: str,
        reservation: int,
        spent_before: float,
        work: Callable[[agent_graph.Agent], dict[str, Any]],
    ) -> None:
        def job() -> None:
            try:
                with self._agent(self.make_client(), self.make_tools()) as made:
                    result = work(made)
                codes = (result.get("reason_code"), result.get("redraft_error"))
                if not any(code in COST_UNKNOWN for code in codes):  # else the hold stays
                    cost = float(result.get("cost_usd") or 0.0) - spent_before
                    self.store.settle_spend(reservation, max(cost, 0.0))
            except Exception:  # noqa: BLE001  the reservation stays: cost unknown, fail closed
                log.error("run %s failed: %s", run_id, self.redactor.scrub(traceback.format_exc()))
                self._record_failure(run_id)
            finally:
                self._release(run_id)

        self.submit(job)

    def _record_failure(self, run_id: str) -> None:
        try:
            with self._reader() as made:
                agent_graph.reconcile(made, run_id)
        except Exception:  # noqa: BLE001  the next start-up sweep will find it
            log.error("run %s: its status could not be recorded", run_id)

    def decide(self, run_id: str, body: Decision) -> tuple[int, dict[str, str]]:
        with self._db:
            self._row(run_id)
        with self._mutex:
            if run_id in self._active or run_id in self._deciding:
                raise ApiError(409, "BUSY")
            self._deciding.add(run_id)
        try:
            with self._db:
                return self._decide(run_id, body)
        finally:
            with self._mutex:
                self._deciding.discard(run_id)

    def _decide(self, run_id: str, body: Decision) -> tuple[int, dict[str, str]]:
        status = str(self._current_row(run_id)["status"])
        if status == "expired":
            raise ApiError(409, "EXPIRED")
        if status != "awaiting_approval":
            raise ApiError(409, "NOT_AWAITING", status=status)
        values, _ = self._snapshot(run_id)
        if body.draft_version != values.get("draft_version"):
            raise ApiError(409, "STALE_DRAFT")
        answer: dict[str, Any] = {"decision": body.decision}
        if body.decision != "revise":
            result = self._deliver(run_id, answer, body.draft_version)
            if result["status"] == "expired":  # the time ran out just now
                raise ApiError(409, "EXPIRED")
            return 200, {"run_id": run_id, "status": str(result["status"])}
        notes = body.notes or ""
        # only to see whether anything is left: the graph redacts first and cleans after, and
        # cleaning here would break a secret apart before the redactor could match it
        if not agent_graph.clean_label(notes, agent_graph.NOTES_MAX):
            raise ApiError(422, "INVALID", fields=["notes"])
        spent = int(values.get("revise_count", 0)) >= MAX_REVISES
        if spent or not values.get("revisable", True):
            raise ApiError(409, "REVISE_LIMIT")
        answer["notes"] = notes
        if self.quota_exhausted():  # a redraft that cannot run would lose the draft we have
            raise ApiError(503, "MODEL_QUOTA")
        used = float(values.get("cost_usd") or 0.0)
        with self._mutex:
            self._take_slot(run_id)
        try:
            reservation = self.store.reserve(
                run_id, amount=self._reservation(used), cap=self.settings.daily_spend_usd
            )
            if reservation is None:
                raise ApiError(429, "SPEND_LIMIT", retry_after=self.store.next_day_s())
            version = body.draft_version
            self._redrafting[run_id] = version
            self._submit(
                run_id,
                reservation,
                used,
                lambda made: agent_graph.resume_run(
                    made,
                    run_id,
                    answer,
                    approver=self.settings.approver,
                    draft_version=version,
                ),
            )
        except BaseException:
            self._release(run_id)
            raise
        return 202, {"run_id": run_id, "status": "running"}

    def _deliver(self, run_id: str, answer: dict[str, Any], version: int) -> dict[str, Any]:
        try:
            with self._reader() as made:
                return agent_graph.resume_run(
                    made, run_id, answer, approver=self.settings.approver, draft_version=version
                )
        except agent_graph.StaleDraft:
            raise ApiError(409, "STALE_DRAFT") from None
        except agent_graph.NotAwaiting:
            status = str(self._row(run_id)["status"])
            if status == "awaiting_approval":  # someone else holds the run's lock
                raise ApiError(409, "BUSY") from None
            raise ApiError(409, "NOT_AWAITING", status=status) from None


def _error(http: int, code: str, *, retry_after: int | None = None, **extra: Any) -> JSONResponse:
    headers = None if retry_after is None else {"Retry-After": str(retry_after)}
    return JSONResponse({"error": {"code": code, **extra}}, status_code=http, headers=headers)


class _Door:
    """Host, token and body checks before any routing, and one catch-all behind them."""

    def __init__(self, app: ASGIApp, *, token: str, redactor: Redactor) -> None:
        self.app, self._expected, self._redactor = app, f"Bearer {token}".encode(), redactor

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":
            return  # no websockets
        headers = dict(scope["headers"])
        host = headers.get(b"host", b"").decode("latin-1").rsplit(":", 1)[0].lower()
        if host not in ALLOWED_HOSTS:
            await _error(400, "BAD_HOST")(scope, receive, send)
            return
        if not hmac.compare_digest(headers.get(b"authorization", b""), self._expected):
            await _error(401, "UNAUTHORIZED")(scope, receive, send)
            return
        body, more = bytearray(), True
        while more:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body += message.get("body", b"")
            more = message.get("more_body", False)
            if len(body) > MAX_BODY_BYTES:
                await _error(413, "TOO_LARGE")(scope, receive, send)
                return
        kind = headers.get(b"content-type", b"").split(b";")[0].strip().lower()
        if body and kind != b"application/json":
            await _error(415, "UNSUPPORTED_MEDIA_TYPE")(scope, receive, send)
            return

        replayed = False
        started = False

        async def again() -> Message:
            nonlocal replayed
            if replayed:
                return await receive()
            replayed = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        async def track(message: Message) -> None:
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self.app(scope, again, track)
        except psycopg.Error as exc:  # driver text can name host and user: classify only
            log.error("database error: %s", dbconfig.classify_error(exc))
            if not started:
                await _error(503, "DB_UNAVAILABLE")(scope, receive, send)
        except Exception:  # noqa: BLE001
            log.error("request failed: %s", self._redactor.scrub(traceback.format_exc()))
            if not started:
                await _error(500, "INTERNAL")(scope, receive, send)


class _EventStream(StreamingResponse):
    """Frees the stream slot however the response ends, even if the body is never read."""

    def __init__(self, service: Service, run_id: str) -> None:
        super().__init__(
            service.events(run_id),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store"},
        )
        self._release = service.close_stream

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._release()


def create_app(service: Service) -> FastAPI:
    app = base_app(service)

    @app.post("/runs", status_code=202)
    def create(
        body: CreateRun, key: Annotated[uuid.UUID, Header(alias="Idempotency-Key")]
    ) -> dict[str, str]:
        return service.create(str(key), body)

    @app.post("/runs/{run_id}/decision")
    def decide(run_id: str, body: Decision) -> JSONResponse:
        status, payload = service.decide(run_id, body)
        return JSONResponse(payload, status_code=status)

    return app


def base_app(service: Service) -> FastAPI:
    """Everything both modes share: the guards, the error shapes and the two reading routes."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.exception_handler(ApiError)
    async def refused(_: Request, exc: ApiError) -> JSONResponse:
        return _error(exc.http, exc.code, retry_after=exc.retry_after, **exc.extra)

    @app.exception_handler(HTTPException)
    async def no_route(_: Request, exc: HTTPException) -> JSONResponse:
        if exc.status_code == 400:  # FastAPI's answer to a body it cannot decode
            return _error(422, "INVALID", fields=["body"])
        code = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}.get(exc.status_code, "INVALID")
        return _error(exc.status_code, code)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        # names only: the default handler echoes the values back
        names = set()
        for item in exc.errors():
            last = item["loc"][-1]
            plain = isinstance(last, str) and _FIELD_NAME.fullmatch(last)
            known = service.named_fields is None or last in service.named_fields
            names.add(str(last) if plain and known else "body")
        return _error(422, "INVALID", fields=sorted(names))

    @app.get("/runs/{run_id}")
    def read(run_id: str) -> dict[str, Any]:
        return service.view(run_id)

    @app.get("/runs/{run_id}/events")
    def events(run_id: str) -> StreamingResponse:
        service.open_stream(run_id)
        return _EventStream(service, run_id)

    app.add_middleware(_Door, token=service.settings.token, redactor=service.redactor)
    if service.settings.cors_origin:  # added last, so it is outermost and answers preflights
        app.add_middleware(
            CORSMiddleware,
            allow_origins=[service.settings.cors_origin],
            allow_methods=["GET", "POST"],
            allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
            expose_headers=["Retry-After"],
        )
    return app


def serve(
    env: Mapping[str, str],
    *,
    port: int,
    live: bool,
    say: Callable[[str], None] = print,
    log_file: Path = DEFAULT_LOG,
) -> int:
    try:
        cfg = load_config(env)
        redactor = Redactor.from_env(env)
        settings = load_api_settings(env)
        store = PostgresStore.from_env(env)
    except (ConfigError, ApiConfigError, dbconfig.DbConfigError, ValueError) as exc:
        say(f"config error: {exc}")
        return ask.EXIT_CONFIG
    if live and forbidden_debug_settings(env):
        say("--live refuses to run with debug or tracing settings on")
        return ask.EXIT_CONFIG

    budget = CallBudget(ask.DEFAULT_BUDGET, Limits())
    counted = live and cfg.provider != "ollama"

    def make_client() -> LLMClient:
        if live:  # one per run; the graph enforces the run's time limit
            return client_from_config(cfg, env, redactor, budget, deadline=None)
        return ask.build_client(
            cfg,
            env,
            redactor,
            live=False,
            recordings=ask.DEFAULT_RECORDINGS,
            budget_file=ask.DEFAULT_BUDGET,
        )

    def quota_exhausted() -> bool:
        used, cap = budget.used_today(cfg.model)
        return counted and used >= cap

    pool = ThreadPoolExecutor(max_workers=MAX_ACTIVE_RUNS, thread_name_prefix="run")
    service = Service(
        cfg,
        settings,
        store,
        redactor,
        make_client=make_client,
        make_tools=lambda: ask.stdio_tools(env),
        submit=pool.submit,
        quota_exhausted=quota_exhausted,
    )
    import uvicorn

    restore = install_logging_redaction(redactor)  # also pins the SDK loggers (SPEC 12)
    try:
        with ask.error_detail_to(log_file, agent_graph.__name__, __name__):
            try:
                swept = service.sweep()
            except psycopg.Error as exc:
                say(f"serve: FAILED, {dbconfig.classify_error(exc)}")
                return ask.EXIT_CONFIG
            mode = "live model calls" if live else "replay, no model calls"
            say(f"listening on http://{HOST}:{port} ({mode})")
            say(f"{len(swept)} unfinished run(s) checked")
            say(f"error detail goes to {log_file}")
            uvicorn.run(create_app(service), host=HOST, port=port, access_log=False)
    finally:
        restore()
    return 0


def serve_public(
    environ: Mapping[str, str],
    *,
    port: int,
    live: bool,
    from_file: Mapping[str, str] | None = None,
    say: Callable[[str], None] = print,
) -> int:
    """`fairrent serve` with FAIRRENT_MODE=public (SPEC 15): check the settings; no model."""
    try:
        public.load_public(environ, from_file=from_file)
    except ConfigError as exc:
        say(f"config error: {exc}")
        return ask.EXIT_CONFIG
    if live:
        say("config error: public mode has no model, so --live is refused")
        return ask.EXIT_CONFIG
    say("config error: public mode is not complete yet")
    return ask.EXIT_CONFIG
