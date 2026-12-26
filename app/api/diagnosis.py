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
    build_model_client,
)
from app.diagnosis import MESSAGES as MESSAGES
from app.diagnosis import InvalidPolicyDate, java_status
from app.diagnosis import diagnose as run_diagnosis
from app.domain.input import SensitiveInput
from app.domain.limits import JavaFailure, ReadBudget, ReadLimitExceeded
from app.domain.models import (
    AttemptsPage,
    DiagnosisRequest,
    DiagnosisResponse,
    ErrorResponse,
    ProgressEvent,
)
from app.integrations.java import JavaClient
from app.telemetry.events import record

router = APIRouter()
# A resposta pode trazer saldo e extrato do titular.
NO_STORE = {"Cache-Control": "no-store"}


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
    headers = dict(NO_STORE)
    if code == 429:
        headers["Retry-After"] = str(retry_after)
    return JSONResponse(body.model_dump(by_alias=True), status_code=code, headers=headers)


async def invalid_input(request: Request, exc: Exception) -> Response:
    if not isinstance(exc, RequestValidationError):
        raise exc
    if request.url.path in {
        "/v1/diagnoses",
        "/v1/diagnoses/stream",
        "/v1/attempts",
        "/v1/merchants/nearby",
        "/v1/reports",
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
    settings = request.app.state.settings
    budget = ReadBudget()

    def model_factory() -> ModelClient:
        client: ModelClient | None = request.app.state.model_client
        return client or build_model_client(settings)

    try:
        result = await run_diagnosis(
            body,
            token,
            java,
            budget,
            request.app.state.limiter,
            str(rid),
            datetime.now(UTC),
            repo=request.app.state.policy_repo,
            model_factory=model_factory if settings.ai_mode != "rules" else None,
            timeout_ms=settings.diagnosis_timeout_ms,
            live_explanation=settings.live_explanation,
            max_model_calls=settings.max_model_calls,
            balance_recognizer=settings.balance_recognizer,
            on_authorized=on_authorized,
        )
    except InvalidPolicyDate:
        return error(422, start, reads=budget.used, request_id=rid)
    except SensitiveInput as exc:
        return error(422, start, exc, budget.used, rid)
    except JavaFailure as exc:
        return error(
            java_status(exc.status),
            start,
            reads=budget.used,
            request_id=rid,
            retry_after=exc.retry_after,
        )
    except ReadLimitExceeded, TimeoutError, ConnectionError:
        return error(503, start, reads=budget.used, request_id=rid)
    except Exception as exc:
        # Falha inesperada também sai estruturada, sem detalhe interno.
        logging.getLogger(__name__).error("Falha no diagnóstico: %s", type(exc).__name__)
        return error(503, start, reads=budget.used, request_id=rid)

    mode = result.response.mode
    if settings.ai_mode == "live" and not result.balance:
        if mode == "RULES":
            # Não expor texto de exceções, dados de entrada nem motivos livres.
            reason = next(
                (
                    code
                    for code in result.fallbacks
                    if code in ("model_timeout", "model_unavailable")
                ),
                "model_fallback",
            )
            logging.getLogger(__name__).warning("Contingência live para RULES (%s)", reason)
            request.app.state.last_model_result = "fallback_rules"
        elif mode == "LIVE":
            request.app.state.last_model_result = "live"
    record(rid, start, result.response.outcome, budget.used, mode=mode)
    return JSONResponse(result.response.model_dump(mode="json", by_alias=True), headers=NO_STORE)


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
        headers={**NO_STORE, "X-Accel-Buffering": "no"},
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
        return error(
            java_status(exc.status),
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
