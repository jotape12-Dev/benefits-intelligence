import asyncio
import sqlite3
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.api.diagnosis import RETRY_AFTER
from app.domain.limits import JavaFailure, ReadBudget, ReadLimitExceeded
from app.domain.models import Contract
from app.integrations.java import JavaClient
from app.operations.contract import ZONE, read_alerts
from app.operations.nearby import nearby
from app.operations.queue import ReviewStore

router = APIRouter()
NOTICE = (
    "Não há informação de preço nem de horário confirmado. "
    "A lista não garante aceitação futura. Distâncias são aproximadas."
)
MESSAGES = {
    401: "Sessão inválida.",
    403: "Perfil sem permissão.",
    422: "Entrada inválida.",
    429: "Limite de solicitações atingido.",
    503: "Serviço temporariamente indisponível.",
}


class MerchantsError(Contract):
    request_id: str
    code: Literal[401, 403, 422, 429, 503]
    message: str


class Merchant(Contract):
    merchant_id: str
    name: str
    category: Literal["ALIMENTACAO", "REFEICAO"]
    neighborhood: str
    approximate_distance_m: int | None
    status: Literal["RECENT_ACTIVITY", "UNDER_VERIFICATION", "INSUFFICIENT_DATA"]
    status_label: str
    data_as_of: date | None


class Merchants(Contract):
    items: list[Merchant]
    notice: str


def refusal(code: int, retry_after: int = 60) -> JSONResponse:
    body = MerchantsError.model_validate(
        {"requestId": str(uuid4()), "code": code, "message": MESSAGES[code]}
    )
    headers = {"Retry-After": str(retry_after)} if code == 429 else None
    return JSONResponse(body.model_dump(by_alias=True), status_code=code, headers=headers)


ERRORS: dict[int | str, dict[str, Any]] = {
    code: {"model": MerchantsError, "description": message}
    | ({"headers": RETRY_AFTER} if code == 429 else {})
    for code, message in MESSAGES.items()
}


@router.get("/v1/merchants/nearby", response_model=Merchants, responses=ERRORS)
async def merchants_nearby(
    request: Request,
    category: Literal["ALIMENTACAO", "REFEICAO"],
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
    ],
    lat: Annotated[float | None, Query(ge=-90, le=90, allow_inf_nan=False)] = None,
    lon: Annotated[float | None, Query(ge=-180, le=180, allow_inf_nan=False)] = None,
    radius: Annotated[int, Query(alias="radiusM", ge=500, le=5000)] = 2000,
    neighborhood: Annotated[str | None, Query(min_length=1, max_length=80)] = None,
) -> JSONResponse:
    if not credentials:
        return refusal(401)
    settings = request.app.state.settings
    java: JavaClient | None = request.app.state.java
    if java is None or not settings.enable_merchants:
        return refusal(503)
    now = datetime.now(UTC)
    budget = ReadBudget()
    token = credentials.credentials
    try:
        # O Java valida a sessão antes de qualquer resposta, como nas demais rotas (D5).
        async with asyncio.timeout(min(settings.diagnosis_timeout_ms, 8000) / 1000):
            session = await budget.read(
                lambda: java.list_my_attempts(
                    token=token, start=now - timedelta(days=1), end=now, limit=1, cursor=None
                )
            )
    except JavaFailure as exc:
        return refusal(exc.status if exc.status in MESSAGES else 503, exc.retry_after)
    except ReadLimitExceeded, TimeoutError, ConnectionError:
        return refusal(503)
    if not request.app.state.limiter.allow(session.subject):
        return refusal(429, request.app.state.limiter.retry_after(session.subject))
    point = (lat, lon) if lat is not None and lon is not None else None
    if (lat is None) != (lon is None) or (point is None) == (neighborhood is None):
        return refusal(422)
    try:
        alerts = ReviewStore(settings.ops_db_file).apply(read_alerts(settings.ops_alerts_file))
    except OSError, ValueError, sqlite3.Error:
        return refusal(503)
    items = nearby(
        category,
        alerts,
        now.astimezone(ZONE).date(),
        point=point,
        radius_m=radius,
        neighborhood=neighborhood,
    )
    body = Merchants.model_validate({"items": items, "notice": NOTICE})
    return JSONResponse(body.model_dump(mode="json", by_alias=True))
