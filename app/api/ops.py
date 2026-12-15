import logging
import secrets
import sqlite3
from collections.abc import Callable, Coroutine
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.routing import APIRoute
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import Field, StringConstraints

from app.domain.models import Contract
from app.operations.contract import UNITS, Alert, read_alerts
from app.operations.queue import TRANSITIONS, InvalidTransition, ReviewStore, VersionConflict
from app.operations.report_reviews import (
    Report,
    ReportDecision,
    ReportPage,
    load_reports,
    review_report,
)

STATIC = Path(__file__).resolve().parents[1] / "operations/static"
OPERATOR = "operador-demo"
MESSAGES = {
    401: "Credencial operacional inválida.",
    404: "Alerta indisponível.",
    409: "O alerta mudou. Recarregue antes de revisar.",
    422: "Entrada ou transição inválida.",
    503: "Painel operacional indisponível.",
}


class OpsError(Contract):
    code: Literal[401, 404, 409, 422, 503]
    message: str


class ReviewRequest(Contract):
    state: Literal["OPEN", "IN_REVIEW", "CONFIRMED", "DISMISSED", "RESOLVED"]
    version: int = Field(ge=1, strict=True)
    justification: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=10, max_length=500)
    ]


ERRORS: dict[int | str, dict[str, Any]] = {
    code: {"model": OpsError, "description": message} for code, message in MESSAGES.items()
}
bearer = HTTPBearer(auto_error=False, scheme_name="OperatorBearer")
Operator = Annotated[
    HTTPAuthorizationCredentials | None,
    Depends(bearer),
]


class Refused(Exception):
    def __init__(self, code: int) -> None:
        self.code = code


def refusal(code: int, message: str | None = None) -> JSONResponse:
    body = OpsError.model_validate({"code": code, "message": message or MESSAGES[code]})
    return JSONResponse(body.model_dump(), status_code=code)


def authorize(request: Request, credentials: HTTPAuthorizationCredentials | None) -> None:
    """Conta sintética própria. JWT de colaborador ou RH não é aceito aqui."""
    settings = request.app.state.settings
    if not settings.enable_merchants:
        raise Refused(503)
    try:
        expected = settings.ops_token_file.read_text(encoding="utf-8").strip()
    except OSError:
        raise Refused(503) from None
    if len(expected) < 32:
        raise Refused(503)
    if not credentials or not secrets.compare_digest(
        credentials.credentials.encode(), expected.encode()
    ):
        raise Refused(401)


def queue(request: Request) -> tuple[ReviewStore, list[Alert]]:
    settings = request.app.state.settings
    try:
        store = ReviewStore(settings.ops_db_file)
        return store, store.apply(read_alerts(settings.ops_alerts_file))
    except (OSError, ValueError, sqlite3.Error) as exc:
        logging.getLogger(__name__).error("Fila indisponível: %s", type(exc).__name__)
        raise Refused(503) from None


def summary(alert: Alert) -> dict[str, Any]:
    unit = UNITS[alert["merchantId"]]
    return {
        **alert,
        "unitName": unit["name"],
        "neighborhood": unit["neighborhood"],
        "allowedStates": list(TRANSITIONS[alert["state"]])
        if alert["displayStatus"] == "UNDER_VERIFICATION"
        else [],
    }


def detail(store: ReviewStore, alerts: list[Alert], alert_id: str) -> dict[str, Any]:
    for alert in alerts:
        if alert["id"] == alert_id:
            return {**summary(alert), "reviews": store.history(alert_id)}
    raise Refused(404)


def priority(alert: Alert) -> tuple[int, bool]:
    order = ("OPEN", "IN_REVIEW", "CONFIRMED", "RESOLVED", "DISMISSED")
    return order.index(alert["state"]), alert["displayStatus"] != "UNDER_VERIFICATION"


class ReviewRoute(APIRoute):
    """Autentica antes de o FastAPI decodificar até mesmo JSON malformado."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def authenticated(request: Request) -> Response:
            try:
                await run_in_threadpool(authorize, request, await bearer(request))
            except Refused as exc:
                return refusal(exc.code)
            return await handler(request)

        return authenticated


router = APIRouter()
reviews = APIRouter(route_class=ReviewRoute)


@router.get("/v1/ops/alerts", responses=ERRORS)
def list_alerts(request: Request, credentials: Operator) -> Response:
    """RECENT_ACTIVITY e INSUFFICIENT_DATA são informativos com allowedStates vazio."""
    try:
        authorize(request, credentials)
        _, alerts = queue(request)
    except Refused as exc:
        return refusal(exc.code)
    newest = sorted(alerts, key=lambda a: a["updatedAt"], reverse=True)
    return JSONResponse({"items": [summary(a) for a in sorted(newest, key=priority)]})


@router.get("/v1/ops/alerts/{alert_id}", responses=ERRORS)
def get_alert(request: Request, alert_id: str, credentials: Operator) -> Response:
    try:
        authorize(request, credentials)
        store, alerts = queue(request)
        return JSONResponse(detail(store, alerts, alert_id))
    except Refused as exc:
        return refusal(exc.code)


@reviews.post("/v1/ops/alerts/{alert_id}/reviews", responses=ERRORS, dependencies=[Depends(bearer)])
def review_alert(request: Request, alert_id: str, body: ReviewRequest) -> Response:
    """Somente UNDER_VERIFICATION admite revisão. Informativos retornam 422 (somente leitura)."""
    try:
        store, alerts = queue(request)
        current = detail(store, alerts, alert_id)
        if not current["allowedStates"]:
            return refusal(422, "Registro informativo somente para leitura. Não admite revisão.")
        store.review(current, body.version, body.state, body.justification, OPERATOR)
        store, alerts = queue(request)
        return JSONResponse(detail(store, alerts, alert_id))
    except Refused as exc:
        return refusal(exc.code)
    except VersionConflict:
        return refusal(409)
    except InvalidTransition:
        return refusal(422)
    except sqlite3.Error:
        return refusal(503)


class ReportJSON(JSONResponse):
    def render(self, content: Any) -> bytes:
        return (
            super()
            .render(content)
            .replace(b"<", rb"\u003c")
            .replace(b">", rb"\u003e")
            .replace(b"&", rb"\u0026")
        )


REPORT_ERRORS: dict[int | str, dict[str, Any]] = {
    **ERRORS,
    404: {"model": OpsError, "description": "Relato indisponível."},
    409: {"model": OpsError, "description": "A versão do relato mudou."},
}


@reviews.get(
    "/v1/ops/reports",
    dependencies=[Depends(bearer)],
    response_model=ReportPage,
    responses=REPORT_ERRORS,
)
def reports(request: Request) -> Response:
    """Sugestões automáticas, candidatos e histórico. Trechos somente da demo sintética."""
    settings = request.app.state.settings
    try:
        items = load_reports(ReviewStore(settings.ops_db_file), settings.ops_reports_file)
        page = ReportPage(items=list(items.values()))
        return ReportJSON(
            page.model_dump(mode="json", by_alias=True), headers={"Cache-Control": "no-store"}
        )
    except OSError, ValueError, sqlite3.Error:
        return refusal(503)


@reviews.post(
    "/v1/ops/reports/{report_id}/reviews",
    dependencies=[Depends(bearer)],
    response_model=Report,
    responses=REPORT_ERRORS,
)
def review_class(request: Request, report_id: str, body: ReportDecision) -> Response:
    """Registra confirmação ou correção sem alterar sugestão, agrupamento ou elegibilidade."""
    settings = request.app.state.settings
    try:
        store = ReviewStore(settings.ops_db_file)
        current = load_reports(store, settings.ops_reports_file).get(report_id)
        if not current:
            return refusal(404, "Relato indisponível.")
        if current.excerpt and current.excerpt.casefold() in body.justification.casefold():
            return refusal(422, "Não copie o trecho na justificativa.")
        updated = review_report(store, current, body, OPERATOR)
        return ReportJSON(
            updated.model_dump(mode="json", by_alias=True), headers={"Cache-Control": "no-store"}
        )
    except VersionConflict:
        return refusal(409, "O relato mudou. Confira a revisão mais recente.")
    except InvalidTransition:
        return refusal(422, "Unidade incompatível com o relato.")
    except OSError, ValueError, sqlite3.Error:
        return refusal(503)


router.include_router(reviews)

# A página não contém dados; tudo chega pela API autenticada.
HEADERS = {
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'",
    "Cache-Control": "no-store",
}


@router.get("/ops", include_in_schema=False)
def panel() -> FileResponse:
    return FileResponse(STATIC / "index.html", headers=HEADERS)


@router.get("/ops/panel.js", include_in_schema=False)
def panel_script() -> FileResponse:
    return FileResponse(STATIC / "panel.js", headers=HEADERS)


@router.get("/ops/panel.css", include_in_schema=False)
def panel_style() -> FileResponse:
    return FileResponse(STATIC / "panel.css", headers=HEADERS)
