import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from time import monotonic_ns
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response, StreamingResponse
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
    ProgressEvent,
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
    code: int,
    started_ns: int,
    warning: SensitiveInput | None = None,
    reads: int = 0,
    request_id: UUID | None = None,
    retry_after: int = 60,
) -> JSONResponse:
    request_id = request_id or uuid4()
    body = ErrorResponse.model_validate(
        {
            "requestId": str(request_id),
            "code": code,
            "message": str(warning) if warning else MESSAGES[code],
        }
    )
    record(request_id, started_ns, code, reads)
    headers = {"Retry-After": str(retry_after)} if code == 429 else None
    return JSONResponse(body.model_dump(by_alias=True), status_code=code, headers=headers)


async def invalid_input(request: Request, exc: Exception) -> Response:
    if not isinstance(exc, RequestValidationError):
        raise exc
    if request.url.path in {
        "/v1/diagnoses",
        "/v1/diagnoses/stream",
        "/v1/attempts",
        "/v1/merchants/nearby",
    }:
        return error(422, monotonic_ns())
    if request.url.path.startswith("/v1/ops/"):
        return JSONResponse({"code": 422, "message": "Entrada inválida."}, status_code=422)
    return await request_validation_exception_handler(request, exc)


RETRY_AFTER: dict[str, Any] = {
    "Retry-After": {
        "description": "Segundos até tentar de novo.",
        "required": True,
        "schema": {"type": "integer", "minimum": 1},
    }
}
ERRORS: dict[int | str, dict[str, Any]] = {
    code: {"model": ErrorResponse, "description": message}
    | ({"headers": RETRY_AFTER} if code == 429 else {})
    for code, message in MESSAGES.items()
}
Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))]


async def execute(
    request: Request,
    body: DiagnosisRequest,
    token: str,
    java: JavaClient,
    rid: UUID,
    start: int,
    on_authorized: Callable[[], None] | None = None,
) -> JSONResponse:
    reads = 0

    async def operation(budget: ReadBudget) -> DiagnosisResponse:
        nonlocal reads
        try:
            return await run_rules(
                body,
                token,
                java,
                budget,
                request.app.state.limiter,
                str(rid),
                datetime.now(UTC),
                request.app.state.sections,
                on_authorized,
            )
        finally:
            reads = budget.used

    try:
        result = await within_deadline(operation, request.app.state.settings.diagnosis_timeout_ms)
    except SensitiveInput as exc:
        return error(422, start, exc, reads, rid)
    except JavaFailure as exc:
        code = 422 if exc.status == 400 else exc.status
        return error(
            code if code in MESSAGES else 503,
            start,
            reads=reads,
            request_id=rid,
            retry_after=exc.retry_after,
        )
    except ReadLimitExceeded, TimeoutError, ConnectionError:
        return error(503, start, reads=reads, request_id=rid)
    except Exception as exc:
        # Falha inesperada também sai estruturada, sem detalhe interno.
        logging.getLogger(__name__).error("Falha no diagnóstico: %s", type(exc).__name__)
        return error(503, start, reads=reads, request_id=rid)

    settings = request.app.state.settings
    if settings.ai_mode != "rules" and result.outcome in (Outcome.EXPLAINED, Outcome.STATUS_ONLY):
        elapsed_ms = (monotonic_ns() - start) // 1_000_000
        remaining_ms = max(settings.diagnosis_timeout_ms - elapsed_ms, 0)
        if remaining_ms > 0:
            try:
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
            except Exception:
                # O resultado por regras já foi validado. Não registrar entrada ou exceção.
                logging.getLogger(__name__).warning(
                    "Refinamento indisponível; resposta por regras."
                )

    record(rid, start, result.outcome, reads)
    return JSONResponse(result.model_dump(mode="json", by_alias=True))


@router.post("/v1/diagnoses", response_model=DiagnosisResponse, responses=ERRORS)
async def diagnose(
    request: Request, body: DiagnosisRequest, credentials: Credentials
) -> JSONResponse:
    start = monotonic_ns()
    if credentials is None:
        return error(401, start)
    java: JavaClient | None = request.app.state.java
    if java is None:
        return error(503, start)
    return await execute(request, body, credentials.credentials, java, uuid4(), start)


def sse(event: str, data: bytes) -> bytes:
    return b"event: " + event.encode() + b"\ndata: " + data + b"\n\n"


STREAM_DOC: dict[str, Any] = {
    "description": (
        "Eventos SSE: um `progress` genérico e depois exatamente um `result` "
        "(DiagnosisResponse) ou `error` (ErrorResponse), com o mesmo requestId. "
        "Falhas anteriores à autorização usam o status HTTP e corpo ErrorResponse. "
        "Fim sem `result` nem `error` é conexão interrompida."
    ),
    "content": {
        "text/event-stream": {
            "schema": {"type": "string"},
            "x-sse-events": {
                "progress": ProgressEvent.model_json_schema(by_alias=True),
                "result": {"$ref": "#/components/schemas/DiagnosisResponse"},
                "error": {"$ref": "#/components/schemas/ErrorResponse"},
            },
        }
    },
}


@router.post(
    "/v1/diagnoses/stream",
    response_class=StreamingResponse,
    responses={200: STREAM_DOC, **ERRORS},
)
async def diagnose_stream(
    request: Request, body: DiagnosisRequest, credentials: Credentials
) -> Response:
    start = monotonic_ns()
    if credentials is None:
        return error(401, start)
    java: JavaClient | None = request.app.state.java
    if java is None or not request.app.state.settings.enable_streaming:
        return error(503, start)
    rid = uuid4()
    authorized = asyncio.Event()
    work = asyncio.create_task(
        execute(request, body, credentials.credentials, java, rid, start, authorized.set)
    )
    gate = asyncio.create_task(authorized.wait())
    try:
        await asyncio.wait({work, gate}, return_when=asyncio.FIRST_COMPLETED)
    except asyncio.CancelledError:
        work.cancel()
        raise
    finally:
        gate.cancel()
    if not authorized.is_set():
        return work.result()

    async def events() -> AsyncIterator[bytes]:
        try:
            progress = ProgressEvent.model_validate({"requestId": str(rid), "stage": "CHECKING"})
            yield sse("progress", progress.model_dump_json(by_alias=True).encode())
            response = await work
            name = "result" if response.status_code == 200 else "error"
            yield sse(name, bytes(response.body))
        finally:
            work.cancel()

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.get(
    "/v1/attempts",
    response_model=AttemptsPage,
    responses=ERRORS,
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
        return error(
            code if code in MESSAGES else 503,
            started,
            reads=budget.used,
            retry_after=exc.retry_after,
        )
    except ReadLimitExceeded, TimeoutError, ConnectionError:
        return error(503, started, reads=budget.used)
    if not request.app.state.limiter.allow(result.subject):
        wait = request.app.state.limiter.retry_after(result.subject)
        return error(429, started, reads=budget.used, retry_after=wait)
    page = result.value
    return JSONResponse(
        AttemptsPage.model_validate(
            {"items": list(page.items), "asOf": page.as_of, "nextCursor": page.cursor}
        ).model_dump(mode="json", by_alias=True)
    )
