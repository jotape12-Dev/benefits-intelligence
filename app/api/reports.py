"""Relato do colaborador sobre uma recusa própria. Vai para a fila local e nunca a um modelo."""

import asyncio
import hashlib
import logging
import sqlite3
from datetime import UTC, date, datetime
from time import monotonic_ns
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import AwareDatetime, Field

from app.api.diagnosis import RETRY_AFTER
from app.api.ops import ERRORS as OPS_ERRORS
from app.api.ops import ReportJSON, ReviewRoute, bearer, refusal
from app.config import Settings
from app.domain.input import SensitiveInput
from app.domain.limits import JavaFailure, ReadBudget, ReadLimitExceeded
from app.domain.models import Contract, Reason, Status
from app.integrations.java_http import HttpJavaClient
from app.operations.app_reports import (
    MAX_TEXT,
    MIN_TEXT,
    AlreadyReported,
    AppReportStore,
    clean_text,
    person_code,
)
from app.operations.contract import UNITS, ZONE
from app.operations.shops import catalog_shop
from app.telemetry.events import record

# Mesma janela em que o detector soma relatos: hoje e os dois dias anteriores.
MAX_AGE_DAYS = 2
MESSAGES = {
    401: "Sessão inválida.",
    403: "Perfil sem permissão.",
    404: "Tentativa não encontrada.",
    409: "Você já enviou um relato sobre esta loja hoje.",
    422: "Relato inválido. Escreva de 10 a 500 caracteres.",
    429: "Limite de solicitações atingido.",
    503: "Serviço temporariamente indisponível.",
}
OFF = "Este ambiente não recebe relatos."
NOT_REPORTABLE = "Só é possível relatar recusa por categoria dos últimos 3 dias."


class ReportRequest(Contract):
    attempt_id: UUID
    # A pessoa escreve. O app não preenche: textos idênticos contam uma vez só.
    text: str = Field(min_length=MIN_TEXT, max_length=MAX_TEXT, repr=False)


class ReportReceipt(Contract):
    request_id: UUID
    delete_after: date = Field(description="Depois deste dia, o relato é apagado no próximo uso.")


class ReportError(Contract):
    request_id: UUID
    code: Literal[401, 403, 404, 409, 422, 429, 503]
    message: str


class AppReportItem(Contract):
    report_id: UUID
    merchant_id: str
    unit_name: str
    reported_at: AwareDatetime
    text: str
    person: int = Field(description="Ordem da pessoa nesta resposta e loja. Não é identificador.")


class AppReportPage(Contract):
    items: list[AppReportItem]


ERRORS: dict[int | str, dict[str, Any]] = {
    code: {"model": ReportError, "description": message}
    | ({"headers": RETRY_AFTER} if code == 429 else {})
    for code, message in MESSAGES.items()
}
router = APIRouter()
operator = APIRouter(route_class=ReviewRoute)


def report_key(settings: Settings) -> bytes | None:
    """Sem chave configurada, a rota fica desligada."""
    if settings.report_key_file is None:
        return None
    key = settings.report_key_file.read_bytes().strip()
    if len(key) < 32:
        raise OSError("Chave curta")
    return key


@router.post("/v1/reports", status_code=201, response_model=ReportReceipt, responses=ERRORS)
async def send_report(
    request: Request,
    body: ReportRequest,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
    ],
) -> JSONResponse:
    """A loja, o motivo e o titular vêm do Java. O corpo só traz a tentativa e o texto."""
    start, rid, budget = monotonic_ns(), uuid4(), ReadBudget()

    def refuse(code: int, message: str | None = None, retry_after: int = 60) -> JSONResponse:
        record(rid, start, code, budget.used)
        error = ReportError.model_validate(
            {"requestId": rid, "code": code, "message": message or MESSAGES[code]}
        )
        headers = {"Retry-After": str(retry_after)} if code == 429 else None
        return JSONResponse(
            error.model_dump(mode="json", by_alias=True), status_code=code, headers=headers
        )

    if not credentials:
        return refuse(401)
    settings = request.app.state.settings
    java: HttpJavaClient | None = request.app.state.java
    try:
        key = report_key(settings)
    except OSError:
        return refuse(503)
    if key is None:
        return refuse(404, OFF)
    if java is None:
        return refuse(503)
    token = credentials.credentials
    limiter = request.app.state.report_limiter
    # Antes do Java, conta pelo token. O titular ainda não foi confirmado: contar pelo uid lido
    # do token deixaria um token forjado gastar a cota de outra pessoa.
    sender = "token:" + hashlib.sha256(token.encode()).hexdigest()
    if not limiter.allow(sender):
        return refuse(429, None, limiter.retry_after(sender))
    try:
        async with asyncio.timeout(min(settings.diagnosis_timeout_ms, 8000) / 1000):
            attempt = await budget.read(
                lambda: java.get_reported_attempt(token=token, attempt_id=body.attempt_id)
            )
    except JavaFailure as exc:
        if exc.subject and not limiter.allow(exc.subject):
            return refuse(429, None, limiter.retry_after(exc.subject))
        return refuse(exc.status if exc.status in MESSAGES else 503, None, exc.retry_after)
    except ReadLimitExceeded, TimeoutError, ConnectionError:
        return refuse(503)
    if not limiter.allow(attempt.subject):
        return refuse(429, None, limiter.retry_after(attempt.subject))
    now = datetime.now(UTC)
    age = (now.astimezone(ZONE).date() - attempt.value.occurred_at.astimezone(ZONE).date()).days
    shop = catalog_shop(attempt.value.java_shop)
    if (
        shop is None
        or attempt.value.status != Status.DECLINED
        or attempt.value.reason != Reason.CATEGORY_MISMATCH
        or not 0 <= age <= MAX_AGE_DAYS
    ):
        return refuse(422, NOT_REPORTABLE)
    try:
        text = clean_text(body.text)
    except SensitiveInput as exc:
        return refuse(422, str(exc))
    except ValueError:
        return refuse(422)
    try:
        delete_after = await run_in_threadpool(
            AppReportStore(settings.ops_db_file).add,
            shop,
            person_code(key, shop, attempt.subject),
            text,
            now,
        )
    except AlreadyReported:
        return refuse(409)
    except (OSError, sqlite3.Error) as exc:
        logging.getLogger(__name__).error("Relato não gravado: %s", type(exc).__name__)
        return refuse(503)
    record(rid, start, 201, budget.used)
    receipt = ReportReceipt.model_validate({"requestId": rid, "deleteAfter": delete_after})
    return JSONResponse(receipt.model_dump(mode="json", by_alias=True), status_code=201)


@operator.get(
    "/v1/ops/app-reports",
    dependencies=[Depends(bearer)],
    response_model=AppReportPage,
    responses=OPS_ERRORS,
)
def app_reports(request: Request) -> Response:
    """Relatos guardados. O código da pessoa não sai: só a ordem dela dentro da loja."""
    settings = request.app.state.settings
    try:
        store = AppReportStore(settings.ops_db_file)
        store.purge(datetime.now(UTC))
        rows = store.recent(datetime.now(UTC)) if report_key(settings) else []
    except OSError, sqlite3.Error:
        return refusal(503)
    people: dict[str, dict[str, int]] = {}
    items = []
    for row in rows:
        shop = people.setdefault(row.merchant_id, {})
        items.append(
            {
                "reportId": row.report_id,
                "merchantId": row.merchant_id,
                "unitName": UNITS[row.merchant_id]["name"],
                "reportedAt": row.reported_at,
                "text": row.text,
                "person": shop.setdefault(row.person, len(shop) + 1),
            }
        )
    page = AppReportPage.model_validate({"items": items})
    return ReportJSON(
        page.model_dump(mode="json", by_alias=True), headers={"Cache-Control": "no-store"}
    )


router.include_router(operator)
