from time import monotonic_ns
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.domain.input import SensitiveInput, guard_model_input
from app.domain.models import DiagnosisRequest, DiagnosisResponse, ErrorResponse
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


def error(code: int, started_ns: int, warning: SensitiveInput | None = None) -> JSONResponse:
    request_id = uuid4()
    body = ErrorResponse.model_validate(
        {
            "requestId": str(request_id),
            "code": code,
            "message": str(warning) if warning else MESSAGES[code],
        }
    )
    record(request_id, started_ns, code)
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
    body: DiagnosisRequest,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
    ],
) -> JSONResponse:
    start = monotonic_ns()
    if credentials is None:
        return error(401, start)
    try:
        guard_model_input(body.question)
    except SensitiveInput as exc:
        return error(422, start, exc)
    # Sem validação Java, nenhuma pergunta segue para inferência ou diagnóstico.
    return error(503, start)
