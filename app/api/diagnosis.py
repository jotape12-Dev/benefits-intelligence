import asyncio
from datetime import UTC, datetime, timedelta
from time import monotonic_ns
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, Query, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import AwareDatetime

from app.ai import (
    ModelClient,
    RuleBasedIntentParser,
    build_model_client,
    refine_diagnosis_with_guardrails,
)
from app.domain.input import SensitiveInput
from app.domain.limits import JavaFailure, ReadBudget, ReadLimitExceeded, within_deadline
from app.domain.models import (
    AttemptsPage,
    DiagnosisRequest,
    DiagnosisResponse,
    ErrorResponse,
    Outcome,
)
from app.domain.orchestrator import diagnose as run_rules
from app.integrations.java import JavaClient
from app.telemetry.events import record

router = APIRouter()
MESSAGES = {
    401: "Sessão inválida.",
    403: "Perfil sem permissão.",
    404: "Tentativa indisponível.",
    422: "Entrada inválida.",
    429: "Limite de solicitações atingido.",
    503: "Serviço temporariamente indisponível.",
}


def error(
    code: int, started_ns: int, warning: SensitiveInput | None = None, reads: int = 0
) -> JSONResponse:
    request_id = uuid4()
    body = ErrorResponse.model_validate(
        {
            "requestId": str(request_id),
            "code": code,
            "message": str(warning) if warning else MESSAGES[code],
        }
    )
    record(request_id, started_ns, code, reads)
    return JSONResponse(body.model_dump(by_alias=True), status_code=code)


async def invalid_input(request: Request, exc: Exception) -> Response:
    if not isinstance(exc, RequestValidationError):
        raise exc
    if request.url.path in {"/v1/diagnoses", "/v1/attempts"}:
        return error(422, monotonic_ns())
    return await request_validation_exception_handler(request, exc)


@router.post(
    "/v1/diagnoses",
    response_model=DiagnosisResponse,
    responses={
        code: {"model": ErrorResponse, "description": message} for code, message in MESSAGES.items()
    },
)
async def diagnose(
    request: Request,
    body: DiagnosisRequest,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
    ],
) -> JSONResponse:
    start = monotonic_ns()
    if credentials is None:
        return error(401, start)
    java: JavaClient | None = request.app.state.java
    if java is None:
        return error(503, start)
    token = credentials.credentials
    rid = uuid4()
    reads = 0

    async def operation(budget: ReadBudget) -> DiagnosisResponse:
        nonlocal reads
        try:
            return await run_rules(
                body,
                token,
                java_client,
                budget,
                request.app.state.limiter,
                str(rid),
                datetime.now(UTC),
                request.app.state.sections,
            )
        finally:
            reads = budget.used

    java_client = java
    try:
        result = await within_deadline(operation, request.app.state.settings.diagnosis_timeout_ms)
    except SensitiveInput as exc:
        return error(422, start, exc, reads)
    except JavaFailure as exc:
        code = 422 if exc.status == 400 else exc.status
        return error(code if code in MESSAGES else 503, start, reads=reads)
    except ReadLimitExceeded, TimeoutError, ConnectionError:
        return error(503, start, reads=reads)

    settings = request.app.state.settings
    if settings.ai_mode != "rules" and result.outcome in (Outcome.EXPLAINED, Outcome.STATUS_ONLY):
        elapsed_ms = (monotonic_ns() - start) // 1_000_000
        remaining_ms = max(settings.diagnosis_timeout_ms - elapsed_ms, 0)
        if remaining_ms > 0:
            client: ModelClient = getattr(
                request.app.state, "model_client", None
            ) or build_model_client(settings)
            intent_res = RuleBasedIntentParser().classify(
                body.question,
                clock=lambda: datetime.now(UTC),
            )
            result = await asyncio.to_thread(
                refine_diagnosis_with_guardrails,
                baseline=result,
                question=body.question,
                intent=intent_res.intent,
                model_client=client,
                timeout_ms=int(remaining_ms),
            )

    record(rid, start, result.outcome, reads)
    return JSONResponse(result.model_dump(mode="json", by_alias=True))


@router.get(
    "/v1/attempts",
    response_model=AttemptsPage,
    responses={
        code: {"model": ErrorResponse, "description": message} for code, message in MESSAGES.items()
    },
)
async def attempts(
    request: Request,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
    ],
    start: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    end: Annotated[AwareDatetime | None, Query(alias="to")] = None,
    cursor: Annotated[str | None, Query(min_length=1, max_length=200, pattern=r"^\S+$")] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> JSONResponse:
    started = monotonic_ns()
    if not credentials:
        return error(401, started)
    try:
        until = (end or datetime.now(UTC)).astimezone(UTC)
        since = start.astimezone(UTC) if start else until - timedelta(days=30)
    except OverflowError, ValueError:
        return error(422, started)
    if not timedelta(0) < until - since <= timedelta(days=30):
        return error(422, started)
    java: JavaClient | None = request.app.state.java
    if java is None:
        return error(503, started)
    budget = ReadBudget()
    token = credentials.credentials
    try:
        async with asyncio.timeout(
            min(request.app.state.settings.diagnosis_timeout_ms, 8000) / 1000
        ):
            result = await budget.read(
                lambda: java.list_my_attempts(
                    token=token, start=since, end=until, limit=limit, cursor=cursor
                )
            )
    except JavaFailure as exc:
        code = 422 if exc.status == 400 else exc.status
        return error(code if code in MESSAGES else 503, started, reads=budget.used)
    except ReadLimitExceeded, TimeoutError, ConnectionError:
        return error(503, started, reads=budget.used)
    if not request.app.state.limiter.allow(result.subject):
        return error(429, started, reads=budget.used)
    page = result.value
    return JSONResponse(
        AttemptsPage.model_validate(
            {"items": list(page.items), "asOf": page.as_of, "nextCursor": page.cursor}
        ).model_dump(mode="json", by_alias=True)
    )
