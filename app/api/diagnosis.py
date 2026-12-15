from datetime import UTC, datetime
from time import monotonic_ns
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.domain.input import SensitiveInput
from app.domain.limits import JavaFailure, ReadBudget, ReadLimitExceeded, within_deadline
from app.domain.models import DiagnosisRequest, DiagnosisResponse, ErrorResponse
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
    if request.url.path == "/v1/diagnoses":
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
    record(rid, start, result.outcome, reads)
    return JSONResponse(result.model_dump(mode="json", by_alias=True))
