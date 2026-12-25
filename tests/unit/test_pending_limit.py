"""Recusa por limite de pendências: só manda confirmar quando o Java mostra algo a confirmar."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast
from uuid import UUID

import httpx
import pytest

from app.ai import ModelClient
from app.ai.client import ModelRequest, ModelResponse
from app.config import Settings
from app.diagnosis import DiagnosisRun, diagnose
from app.domain import pending as pending_module
from app.domain.limits import JavaFailure, ReadBudget, UserLimiter
from app.domain.models import Action, DiagnosisRequest
from app.domain.rules import PENDING_LIMIT, Decision
from app.integrations.java import PATH, Authorized, FakeJavaClient
from app.integrations.java_http import HttpJavaClient

NOW = datetime(2026, 12, 25, 18, 0, tzinfo=UTC)
KEY = UUID(int=1)
TOKEN = "fake.eyJ1aWQiOiJhbmEifQ.signature"
REFUSED = "A compra de R$ 200,00 foi recusada porque o limite de pendências foi atingido."
NOTHING_OPEN = (
    REFUSED + "\nAgora nenhuma compra desta carteira aguarda confirmação." + PENDING_LIMIT
)
UNCHECKED = (
    REFUSED + "\nNão foi possível conferir se há compra aguardando confirmação." + PENDING_LIMIT
)


def attempt(number: int, status: str, **fields: object) -> Decision:
    return Decision.model_validate(
        {
            "attemptId": UUID(int=number),
            "eventId": f"evt{number}",
            "status": status,
            "asOf": NOW,
            "occurredAt": NOW - timedelta(minutes=1),
            "amountCents": 20000,
            "walletCategory": "refeição",
        }
        | fields
    )


LIMIT = attempt(1, "DECLINED", reasonCode="PENDING_LIMIT_REACHED")
EXHAUSTED = attempt(2, "EXHAUSTED", reasonCode="CONFIRMATION_ATTEMPTS_EXHAUSTED")


class Java(FakeJavaClient):
    fault: Exception | None = None
    delay = 0.0
    subject: str | None = None

    async def has_open_confirmation(
        self,
        *,
        token: str,
        category: Literal["alimentação", "refeição"],
        start: datetime,
        end: datetime,
    ) -> Authorized[bool | None]:
        read = await super().has_open_confirmation(
            token=token, category=category, start=start, end=end
        )
        await asyncio.sleep(self.delay)
        if self.fault:
            raise self.fault
        return Authorized(self.subject or read.subject, read.value)


class Model:
    """Devolveria a frase e a ação antigas, se fosse chamado para explicar."""

    mode = "replay"

    def call(self, request: ModelRequest) -> ModelResponse:
        raw = '{"intent":"DIAGNOSE_DECLINE"}'
        if request.stage == "explanation":
            raw = json.dumps(
                {
                    "messageTemplate": "A tentativa de {{AMOUNT}} foi recusada porque o limite "
                    "de pendências abertas foi atingido.",
                    "nextAction": "OPEN_OFFICIAL_FLOW",
                    "evidenceIds": ["evt1"],
                }
            )
        return ModelResponse(raw, "replay", False, "teste")


def ask(java: FakeJavaClient, model: bool = False) -> DiagnosisRun:
    return asyncio.run(
        diagnose(
            DiagnosisRequest.model_validate(
                {"question": "Por que não passou?", "attemptId": str(KEY)}
            ),
            "ana",
            java,
            ReadBudget(),
            UserLimiter(10),
            "r",
            NOW,
            repo=None,
            model_factory=(lambda: cast(ModelClient, Model())) if model else None,
            timeout_ms=8000,
            live_explanation=True,
        )
    )


def test_open_confirmation_keeps_the_step() -> None:
    java = Java({"ana": (LIMIT, attempt(3, "PENDING_CONFIRMATION"))})
    body = ask(java).response
    assert body.next_action == Action.OPEN_OFFICIAL_FLOW and body.message == REFUSED


@pytest.mark.parametrize(
    "others",
    [
        (),
        (EXHAUSTED, attempt(3, "EXPIRED", reasonCode="CONFIRMATION_EXPIRED")),
        # Confirmar em outra carteira não abre espaço nesta.
        (attempt(3, "PENDING_CONFIRMATION", walletCategory="alimentação"),),
    ],
)
@pytest.mark.parametrize("model", [False, True])
def test_nothing_to_confirm(others: tuple[Decision, ...], model: bool) -> None:
    body = ask(Java({"ana": (LIMIT, *others)}), model).response
    assert body.next_action == Action.NONE and body.message == NOTHING_OPEN
    assert body.outcome == "EXPLAINED" and body.reason_code == "PENDING_LIMIT_REACHED"


@pytest.mark.parametrize("fault", [JavaFailure(500), JavaFailure(503), TimeoutError()])
def test_failure_keeps_the_refusal(fault: Exception) -> None:
    java = Java({"ana": (LIMIT, attempt(3, "PENDING_CONFIRMATION"))})
    java.fault = fault
    body = ask(java).response
    assert body.next_action == Action.NONE and body.message == UNCHECKED


def test_slow_or_foreign_reading_is_not_used(monkeypatch: pytest.MonkeyPatch) -> None:
    java = Java({"ana": (LIMIT,)})
    java.subject = "bruno"
    assert ask(java).response.message == UNCHECKED
    java.subject, java.delay = None, 1
    monkeypatch.setattr(pending_module, "TIMEOUT_S", 0.01)
    assert ask(java).response.message == UNCHECKED


@pytest.mark.parametrize("status", [401, 403])
def test_refused_session_is_still_an_error(status: int) -> None:
    java = Java({"ana": (LIMIT,)})
    java.fault = JavaFailure(status)
    with pytest.raises(JavaFailure):
        ask(java)


def test_other_refusals_do_not_read_the_list() -> None:
    java = Java({"ana": (attempt(1, "DECLINED", reasonCode="INSUFFICIENT_FUNDS"),)})
    ask(java)
    assert java.calls == [("GET", f"{PATH}/{KEY}")]


def row(status: str, category: str = "REFEICAO") -> dict[str, Any]:
    return {
        "attemptId": str(KEY),
        "status": status,
        "reasonCode": None,
        "occurredAt": NOW.isoformat(),
        "amountCents": 20000,
        "currency": "BRL",
        "walletCategory": category,
        "acceptedCategory": "REFEICAO",
        "merchantId": str(KEY),
        "version": 1,
    }


@pytest.mark.parametrize(
    ("items", "cursor", "expected"),
    [
        ([row("PENDING_CONFIRMATION")], None, True),
        ([row("PENDING_CONFIRMATION")], "mais", True),
        ([row("APPROVED")], None, False),
        ([], None, False),
        # Lista cortada não prova ausência.
        ([row("APPROVED")], "mais", None),
        ([row("PENDING_CONFIRMATION", "ALIMENTACAO")], None, False),
        ([row("PENDING_CONFIRMATION", "CATEGORIA_NOVA")], None, None),
    ],
)
def test_java_listing(items: list[dict[str, Any]], cursor: str | None, expected: object) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == PATH and request.url.params["limit"] == "50"
        return httpx.Response(
            200, json={"items": items, "asOf": NOW.isoformat(), "nextCursor": cursor}
        )

    java = HttpJavaClient(Settings(), transport=httpx.MockTransport(handle))
    read = asyncio.run(
        java.has_open_confirmation(
            token=TOKEN, category="refeição", start=NOW - timedelta(days=30), end=NOW
        )
    )
    assert read.value is expected and read.subject == "ana"
