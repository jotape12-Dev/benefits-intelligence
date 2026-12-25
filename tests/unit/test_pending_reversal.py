import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID

import httpx
import pytest

from app.ai import ModelClient
from app.ai.client import ModelRequest, ModelResponse
from app.diagnosis import diagnose
from app.domain import reversal as reversal_module
from app.domain.limits import JavaFailure, ReadBudget, UserLimiter
from app.domain.models import Action, DiagnosisRequest
from app.domain.reversal import MAX_PAGES, PAGE_SIZE
from app.domain.rules import CONFIRM_IN_APP, Decision, Reversal, explain
from app.integrations.java import (
    PATH,
    STATEMENT_PATH,
    Authorized,
    FakeJavaClient,
    LedgerEntry,
    StatementPage,
)
from app.main import app

KEY, WALLET = UUID(int=1), UUID(int=7)
AS_OF = datetime(2026, 12, 25, 18, 0, tzinfo=UTC)
PURCHASE, REVERSAL = 40, 41
UNKNOWN_DEADLINE = "Não foi possível conferir até quando ela vale."
UNKNOWN_REVERSAL = (
    "Há um estorno vinculado à compra.\nNão foi possível conferir a data e o valor devolvido. "
    "Consulte o extrato em Minha carteira."
)


def decision(status: str, **fields: object) -> Decision:
    return Decision.model_validate(
        {
            "attemptId": KEY,
            "eventId": "evt",
            "status": status,
            "asOf": AS_OF,
            "occurredAt": AS_OF - timedelta(minutes=2),
            "amountCents": 20000,
        }
        | fields
    )


def pending(expires: datetime | None, **fields: object) -> Decision:
    return decision("PENDING_CONFIRMATION", pendingExpiresAt=expires, **fields)


def reversed_purchase(**fields: object) -> Decision:
    return decision(
        "REVERSED",
        amountCents=5000,
        **{"ledgerEntryId": PURCHASE, "reversalLedgerEntryId": REVERSAL} | fields,
    )


def evidence_fields(body: Any) -> list[str]:
    return list(body.evidence[0].fields)


def test_pending_deadline_and_where_to_confirm() -> None:
    body = explain(pending(AS_OF + timedelta(minutes=5)), "r", AS_OF)
    assert body.message == (
        "A compra de R$ 200,00 aguarda confirmação.\n"
        "Ela vale até 25/12/2026 às 15:05 (horário de São Paulo)." + CONFIRM_IN_APP
    )
    assert "Minha carteira → Confirmações" in body.message and "não confirma" in body.message
    assert evidence_fields(body) == ["status", "amountCents", "pendingExpiresAt"]


@pytest.mark.parametrize(
    ("expires", "text"),
    [
        # 02:59 UTC ainda é o dia anterior em São Paulo.
        (datetime(2026, 12, 26, 2, 59, 59, tzinfo=UTC), "25/12/2026 às 23:59"),
        (datetime(2026, 12, 26, 3, 0, tzinfo=UTC), "26/12/2026 às 00:00"),
        (datetime(2027, 1, 1, 3, 1, tzinfo=UTC), "01/01/2027 às 00:01"),
    ],
)
def test_pending_deadline_uses_the_local_day(expires: datetime, text: str) -> None:
    assert f"Ela vale até {text} (horário" in explain(pending(expires), "r", AS_OF).message


def test_pending_keeps_the_failed_confirmation() -> None:
    item = pending(
        AS_OF + timedelta(minutes=5),
        confirmationReason="INSUFFICIENT_FUNDS",
        confirmationEventId="evt2",
    )
    body = explain(item, "r", AS_OF)
    assert "saldo insuficiente naquele momento.\nEla vale até" in body.message
    assert body.message.count("R$") == 1 and [e.id for e in body.evidence] == ["evt", "evt2"]


def test_deadline_reached_on_our_clock_is_not_affirmed() -> None:
    expires = AS_OF + timedelta(minutes=1)
    for now in (expires, expires + timedelta(seconds=1)):
        body = explain(pending(expires), "r", now)
        assert "Ela vale" not in body.message
        assert "era até 25/12/2026 às 15:01" in body.message
        assert "pode já ter terminado" in body.message
    assert "Ela vale até" in explain(pending(expires), "r", expires - timedelta(seconds=1)).message


@pytest.mark.parametrize("expires", [None, AS_OF, AS_OF - timedelta(days=1)])
def test_pending_without_a_coherent_deadline(expires: datetime | None) -> None:
    body = explain(pending(expires), "r", AS_OF)
    assert UNKNOWN_DEADLINE in body.message and "Ela vale" not in body.message
    assert "/12/" not in body.message and "pendingExpiresAt" not in evidence_fields(body)


def test_expired_says_when_it_ended() -> None:
    item = decision("EXPIRED", reasonCode="CONFIRMATION_EXPIRED", pendingExpiresAt=AS_OF)
    assert explain(item, "r", AS_OF).message == (
        "Compra de R$ 200,00. A confirmação expirou.\n"
        "O prazo terminou em 25/12/2026 às 15:00 (horário de São Paulo). "
        "Ela não pode mais ser confirmada."
    )
    for expires in (None, AS_OF + timedelta(seconds=1)):
        body = explain(item.model_copy(update={"pending_expires_at": expires}), "r", AS_OF)
        assert body.message == (
            "Compra de R$ 200,00. A confirmação expirou.\n"
            "Não foi possível conferir quando o prazo terminou. Ela não pode mais ser confirmada."
        )
        assert body.next_action == Action.NONE
        assert "pendingExpiresAt" not in evidence_fields(body)


def test_exhausted_offers_no_step() -> None:
    item = decision("EXHAUSTED", reasonCode="CONFIRMATION_ATTEMPTS_EXHAUSTED")
    body = explain(item, "r", AS_OF)
    assert body.message == (
        "Compra de R$ 200,00. As tentativas de confirmação se esgotaram.\n"
        "Ela não pode mais ser confirmada."
    )
    assert body.next_action == Action.NONE


@pytest.mark.parametrize(
    ("expires", "now", "offered"),
    [
        (AS_OF + timedelta(minutes=1), AS_OF, True),
        (None, AS_OF, True),
        (AS_OF + timedelta(minutes=1), AS_OF + timedelta(minutes=1), False),
        (AS_OF, AS_OF, False),
    ],
)
def test_pending_only_sends_to_confirm_while_it_can(
    expires: datetime | None, now: datetime, offered: bool
) -> None:
    body = explain(pending(expires), "r", now)
    assert (body.next_action == Action.OPEN_OFFICIAL_FLOW) == offered
    assert (CONFIRM_IN_APP in body.message) == offered
    assert body.next_action in (Action.OPEN_OFFICIAL_FLOW, Action.NONE)


def test_reversal_date_is_local() -> None:
    late = datetime(2026, 12, 25, 2, 30, tzinfo=UTC)
    body = explain(reversed_purchase(), "r", AS_OF, Reversal(late, 5000))
    assert body.message == (
        "A compra de R$ 50,00 foi estornada.\nO estorno de 24/12/2026 devolveu R$ 50,00 à carteira."
    )
    assert evidence_fields(body) == [
        "status",
        "amountCents",
        "reversalOccurredAt",
        "reversalAmountCents",
    ]


def entry(number: int, minutes: int, **fields: Any) -> LedgerEntry:
    values: dict[str, Any] = {"kind": "CREDIT", "cents": 100} | fields
    return LedgerEntry(id=number, wallet_id=WALLET, at=AS_OF - timedelta(minutes=minutes), **values)


def link(**fields: Any) -> LedgerEntry:
    return entry(
        REVERSAL, 10, **{"kind": "REVERSAL", "cents": 5000, "reversed_id": PURCHASE} | fields
    )


BOUGHT = entry(PURCHASE, 20, kind="PURCHASE", cents=5000)


class Java(FakeJavaClient):
    fault: Exception | None = None
    delay = 0.0
    subject: str | None = None

    async def get_my_statement(
        self, *, token: str, page: int, size: int
    ) -> Authorized[StatementPage]:
        read = await super().get_my_statement(token=token, page=page, size=size)
        await asyncio.sleep(self.delay)
        if self.fault:
            raise self.fault
        return Authorized(self.subject or read.subject, read.value)


@pytest.fixture
def java(monkeypatch: pytest.MonkeyPatch) -> Java:
    client = Java({"ana": (reversed_purchase(),), "bruno": ()}, ledger={"ana": [link(), BOUGHT]})
    monkeypatch.setitem(app.state._state, "java", client)
    monkeypatch.setitem(app.state._state, "limiter", UserLimiter(100))
    return client


def ask(token: str = "ana", question: str = "Foi estornada?") -> httpx.Response:
    async def run() -> httpx.Response:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            return await client.post(
                "/v1/diagnoses",
                headers={"Authorization": f"Bearer {token}"},
                json={"question": question, "attemptId": str(KEY)},
            )

    return asyncio.run(run())


def statement_reads(java: Java) -> int:
    return sum(path == STATEMENT_PATH for _, path in java.calls)


def test_reversal_is_found_by_id(java: Java, caplog: pytest.LogCaptureFixture) -> None:
    # Outro estorno de mesmo valor, mais novo, não pode ser confundido com este.
    java.ledger = {"ana": [entry(50, 1, kind="REVERSAL", cents=5000, reversed_id=39), link()]}
    with caplog.at_level(logging.DEBUG):
        body = ask().json()
    assert body["message"].endswith("O estorno de 25/12/2026 devolveu R$ 50,00 à carteira.")
    assert body["outcome"] == "STATUS_ONLY" and body["nextAction"] == "VIEW_RECEIPT"
    assert statement_reads(java) == 1
    assert "50,00" not in caplog.text and "5000" not in caplog.text


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [BOUGHT],
        [link(cents=4999), BOUGHT],
        [link(reversed_id=39), BOUGHT],
        [link(reversed_id=None), BOUGHT],
        [link(kind="CREDIT"), BOUGHT],
        # Mesmo valor e mesma compra, mas outro identificador: não serve.
        [entry(99, 10, kind="REVERSAL", cents=5000, reversed_id=PURCHASE), BOUGHT],
    ],
)
def test_divergent_statement_shows_no_number(java: Java, rows: list[LedgerEntry]) -> None:
    java.ledger = {"ana": rows}
    body = ask().json()
    assert body["message"] == UNKNOWN_REVERSAL and body["status"] == "REVERSED"
    assert body["evidence"][0]["fields"] == ["status"]


@pytest.mark.parametrize("missing", ["ledgerEntryId", "reversalLedgerEntryId"])
def test_missing_link_does_not_read_the_statement(java: Java, missing: str) -> None:
    java.fixtures = {"ana": (reversed_purchase(**{missing: None}),)}
    assert ask().json()["message"] == UNKNOWN_REVERSAL
    assert statement_reads(java) == 0


@pytest.mark.parametrize(
    ("newer", "found", "reads"),
    [
        (PAGE_SIZE - 1, True, 1),
        (PAGE_SIZE, True, 2),
        (MAX_PAGES * PAGE_SIZE - 1, True, 2),
        (MAX_PAGES * PAGE_SIZE, False, 2),
    ],
)
def test_page_limits(java: Java, newer: int, found: bool, reads: int) -> None:
    java.ledger = {"ana": [*(entry(1000 + i, 1) for i in range(newer)), link(), BOUGHT]}
    message = ask().json()["message"]
    assert ("devolveu R$ 50,00" in message) == found
    assert found or message == UNKNOWN_REVERSAL
    assert statement_reads(java) == reads


@pytest.mark.parametrize("fault", [JavaFailure(500), JavaFailure(503), TimeoutError()])
def test_failed_statement_keeps_the_status(java: Java, fault: Exception) -> None:
    java.fault = fault
    response = ask()
    assert response.status_code == 200 and response.json()["message"] == UNKNOWN_REVERSAL


def test_slow_statement_keeps_the_status(java: Java, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reversal_module, "TIMEOUT_S", 0.01)
    java.delay = 1
    response = ask()
    assert response.status_code == 200 and response.json()["message"] == UNKNOWN_REVERSAL


@pytest.mark.parametrize("status", [401, 403])
def test_refused_session_is_still_an_error(java: Java, status: int) -> None:
    java.fault = JavaFailure(status)
    assert ask().status_code == status


def test_only_the_owner(java: Java) -> None:
    assert ask("bruno").status_code == 404 and statement_reads(java) == 0
    java.subject = "bruno"
    assert ask().json()["message"] == UNKNOWN_REVERSAL


@pytest.mark.parametrize("status", ["APPROVED", "PENDING_CONFIRMATION"])
def test_other_states_do_not_read_the_statement(java: Java, status: str) -> None:
    java.fixtures = {"ana": (decision(status, ledgerEntryId=PURCHASE),)}
    assert ask(question="O que houve?").status_code == 200
    assert java.calls == [("GET", f"{PATH}/{KEY}")]


class Model:
    mode = "replay"

    def __init__(self) -> None:
        self.requests: list[ModelRequest] = []

    def call(self, request: ModelRequest) -> ModelResponse:
        self.requests.append(request)
        raw = '{"intent":"CHECK_PURCHASE_STATUS"}'
        if request.stage == "explanation":
            # Resposta válida para a esgotada: se fosse pedida, trocaria a frase fixa.
            raw = json.dumps(
                {
                    "messageTemplate": "As tentativas de confirmação por código se esgotaram "
                    "e a compra não foi efetivada.",
                    "nextAction": "NONE",
                    "evidenceIds": ["evt"],
                }
            )
        return ModelResponse(raw, "replay", False, "teste")


@pytest.mark.parametrize(
    ("item", "fact"),
    [
        (pending(AS_OF + timedelta(minutes=5)), "Ela vale até 25/12/2026 às 15:05"),
        (
            decision("EXPIRED", reasonCode="CONFIRMATION_EXPIRED", pendingExpiresAt=AS_OF),
            "O prazo terminou em 25/12/2026 às 15:00",
        ),
        (reversed_purchase(), "devolveu R$ 50,00"),
        (
            decision("EXHAUSTED", reasonCode="CONFIRMATION_ATTEMPTS_EXHAUSTED"),
            "Ela não pode mais ser confirmada.",
        ),
    ],
)
def test_model_neither_writes_nor_receives_these_facts(
    java: Java, item: Decision, fact: str
) -> None:
    java.fixtures = {"ana": (item,)}
    model = Model()
    run = asyncio.run(
        diagnose(
            DiagnosisRequest.model_validate({"question": "O que houve?", "attemptId": str(KEY)}),
            "ana",
            java,
            ReadBudget(),
            UserLimiter(10),
            "r",
            AS_OF,
            repo=None,
            model_factory=lambda: cast(ModelClient, model),
            timeout_ms=8000,
            live_explanation=True,
        )
    )
    assert fact in run.response.message
    assert [r.stage for r in model.requests] == ["intent"]
    assert "R$" not in str(model.requests) and "25/12" not in str(model.requests)
