"""The public demo mode's API (SPEC 15, ADR-0025): the local API, narrowed.

No model, no free text. A visitor sends the four form values and approves or rejects; the area is
matched to a list loaded at start-up before anything is stored.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Annotated, Any, Literal

from fastapi import FastAPI, Header
from pydantic import BaseModel, ConfigDict, Field
from starlette.responses import JSONResponse

from fairrent import api
from fairrent.adapters.errors import AdapterError
from fairrent.adapters.nsw_bond import AreaIndex
from fairrent.agent import rules
from fairrent.agent.llm import UNMETERED, LLMClient
from fairrent.agent.state import FormRequest
from fairrent.agent.tools import Tools
from fairrent.checkpoints import PostgresStore
from fairrent.config import Config
from fairrent.redact import Redactor

APPROVER = "the person who asked"  # never a configured name (AC-130)


class PublicRun(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request: FormRequest


class PublicDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]
    draft_version: int = Field(strict=True, ge=1)


def _no_model(prompt: str) -> str:
    raise RuntimeError("public mode has no model")


class PublicService(api.Service):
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
        store: PostgresStore,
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
        self.areas = areas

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
            if state := rules.uncovered_state({"area_text": request.area_text}):
                extra["uncovered_state"] = state
            raise api.ApiError(422, exc.code, **extra) from None
        return request.model_copy(update={"area_text": kept})

    def ask(self, run_id: str, body: PublicRun) -> dict[str, str]:
        request = self._matched(body.request)  # before anything is stored (AC-129)
        return self.create(run_id, api.CreateRun(request=request, synthetic=False))


def create_app(service: PublicService) -> FastAPI:
    app = api.base_app(service)

    @app.post("/runs", status_code=202)
    def create(
        body: PublicRun, key: Annotated[uuid.UUID, Header(alias="Idempotency-Key")]
    ) -> dict[str, str]:
        return service.ask(str(key), body)

    @app.post("/runs/{run_id}/decision")
    def decide(run_id: str, body: PublicDecision) -> JSONResponse:
        answer = api.Decision(decision=body.decision, draft_version=body.draft_version)
        status, payload = service.decide(run_id, answer)
        return JSONResponse(payload, status_code=status)

    return app
