from datetime import UTC, date, datetime

import pytest

from app.domain.input import SensitiveInput, guard_model_input, relative_date
from app.domain.models import Action, DiagnosisResponse, Outcome, Status
from app.domain.rules import Decision, explain, reais


def response(**fields: object) -> DiagnosisResponse:
    facts = {
        "attemptId": "00000000-0000-4000-8000-000000000001",
        "eventId": "e",
        "asOf": "2026-12-15T13:00:00Z",
        "status": "DECLINED",
        **fields,
    }
    return explain(Decision.model_validate(facts), "r")


def test_declines() -> None:
    result = response(amountCents=8200, reasonCode="INSUFFICIENT_FUNDS")
    assert result.outcome == Outcome.EXPLAINED
    assert result.next_action == Action.VIEW_WALLET
    assert result.message == (
        "A compra de R$ 82,00 foi recusada por saldo insuficiente na carteira naquele momento."
    )
    assert "availableCentsAtDecision" not in result.model_dump_json()
    category = response(reasonCode="CATEGORY_MISMATCH", acceptedCategory="refeição")
    assert category.next_action == Action.VIEW_ELIGIBLE_CATEGORY
    assert "refeição" in category.message and "R$" not in category.message
    incomplete = response(reasonCode="CATEGORY_MISMATCH")
    assert incomplete.next_action == Action.NONE
    assert "refeição" not in incomplete.message
    missing = response()
    assert missing.outcome == Outcome.STATUS_ONLY
    assert missing.reason_code is None and "saldo" not in missing.message


@pytest.mark.parametrize(
    ("status", "action"),
    [
        (Status.APPROVED, Action.VIEW_RECEIPT),
        (Status.REVERSED, Action.VIEW_RECEIPT),
        (Status.EXPIRED, Action.OPEN_OFFICIAL_FLOW),
        (Status.EXHAUSTED, Action.OPEN_OFFICIAL_FLOW),
        (Status.PENDING_CONFIRMATION, Action.OPEN_OFFICIAL_FLOW),
    ],
)
def test_status(status: Status, action: Action) -> None:
    result = response(status=status, occurredAt="2026-12-15T12:00:00Z", amountCents=20000)
    # Estorno sem o lançamento conferido não mostra valor.
    assert ("R$ 200,00" in result.message) == (status != Status.REVERSED)
    assert result.outcome == Outcome.STATUS_ONLY and result.status == status
    assert result.next_action == action
    assert result.reason_code is None


@pytest.mark.parametrize(
    "fields",
    [
        {"status": None},
        {"status": "UNKNOWN"},
        {"eventId": None},
        {"asOf": None},
        {"status": "APPROVED", "reasonCode": "INSUFFICIENT_FUNDS"},
    ],
)
def test_abstain(fields: dict[str, object]) -> None:
    result = response(**fields)
    assert result.outcome == Outcome.INSUFFICIENT_EVIDENCE
    assert result.status is None and result.reason_code is None and not result.evidence


def test_money_and_dates() -> None:
    assert reais(1) == "R$ 0,01"
    assert reais(9007199254740993) == "R$ 90.071.992.547.409,93"

    def clock() -> datetime:
        return datetime(2026, 1, 1, 2, 59, tzinfo=UTC)

    assert relative_date("hoje", clock) == date(2025, 12, 31)
    assert relative_date("ontem", clock) == date(2025, 12, 30)


@pytest.mark.parametrize(
    "secret",
    [
        "123 456",
        "eyJhbGciOiJ.none.sig",
        "senha: abc",
        "Bearer test",
        "meu OTP é 0456",
        "código de confirmação: 102030",
        "PIN 1234",
        "sk-abcdefgh",
    ],
)
def test_guard(secret: str) -> None:
    with pytest.raises(SensitiveInput) as caught:
        guard_model_input(secret)
    assert secret not in str(caught.value)
    assert guard_model_input("Por que os R$ 82,00 não passaram?")


def test_guard_local_formats() -> None:
    text = "Minha compra de R$ 1.250,00 em 2026-12-15 não passou"
    assert guard_model_input(text) == text
    with pytest.raises(SensitiveInput):
        guard_model_input(text + " 123\u200b456")


def test_pending_confirmation_declined() -> None:
    answer = response(
        status="PENDING_CONFIRMATION",
        confirmationReason="INSUFFICIENT_FUNDS",
        confirmationEventId="evt2",
        availableCentsAtDecision=None,
    )
    assert (
        answer.status == Status.PENDING_CONFIRMATION and answer.reason_code == "INSUFFICIENT_FUNDS"
    )
    assert answer.outcome == Outcome.STATUS_ONLY
    assert "aguarda confirmação" in answer.message and "saldo insuficiente" in answer.message
    assert "R$" not in answer.message and "availableCentsAtDecision" not in answer.model_dump_json()


@pytest.mark.parametrize(
    "text",
    [
        "Por que minha compra de R$ 1200 não passou?",
        "Qual regra de categoria valia em março de 2026?",
        "Qual o valor que pede código de confirmação?",
        "Meu OTP expirou, o que faço?",
        "Há limite de 1500 reais?",
        "Esqueci minha senha",
        "R$ 123456 e 123456 reais",
    ],
)
def test_legitimate_topics(text: str) -> None:
    assert guard_model_input(text) == text


@pytest.mark.parametrize(
    ("text", "conflict"),
    [
        ("O pagamento que ontem pedi para cancelar foi devolvido?", False),
        ("A transação que ontem tentei fazer aparece no histórico?", True),
        ("Ontem a compra foi estornada.", False),
        ("O estorno da compra caiu ontem?", False),
        ("Por que não aprovou ontem?", True),
        ("Ontem deu erro na maquininha", True),
        ("Fui no mercado ontem e a compra foi recusada", True),
        ("Ontem no mercado deu problema", True),
        ("A de ontem voltou?", True),
        ("Fiz uma tentativa ontem", True),
        ("Pedi o estorno da compra que fiz ontem", True),
        ("A compra realizada ontem teve estorno?", True),
        ("A loja estornou o pagamento feito ontem?", True),
        ("O pagamento de ontem foi cancelado?", True),
        ("Estornaram minha compra ontem?", False),
        ("Cancelaram a transação ontem à noite.", False),
        ("Fiz a compra hoje e ontem solicitei o cancelamento.", False),
        ("A compra foi cancelada ontem.", False),
        ("Foi feito ontem?", True),
        ("Pedi o reembolso ontem, o dinheiro voltou?", False),
        ("A compra de hoje foi estornada ontem?", False),
        ("Ontem solicitei o cancelamento da compra.", False),
        ("O pagamento de ontem foi estornado hoje?", True),
        ("A loja cancelou a compra de ontem?", True),
        ("Ontem tentei pagar. A loja devolveu hoje?", True),
        ("Comprei hoje, mas pedi estorno ontem.", False),
        ("Ontem recebi um crédito.", False),
        ("Ontem recebi um depósito.", False),
        ("Pedi estorno da compra no mercado ontem.", True),
        ("Ontem a compra falhou, depois pedi estorno.", True),
        ("Minha compra de 2026-12-01 foi estornada?", True),
        ("Pedi cancelamento ontem. A compra de R$ 40,00 foi devolvida?", True),
    ],
)
def test_purchase_date_scope(text: str, conflict: bool) -> None:
    from app.domain.orchestrator import contradicts

    now = datetime(2026, 12, 4, 1, tzinfo=UTC)
    decision = Decision.model_validate(
        {
            "attemptId": "00000000-0000-4000-8000-000000000001",
            "occurredAt": "2026-12-03T20:00:00Z",
            "amountCents": 3900,
            "status": "REVERSED",
        }
    )
    assert contradicts(text, decision, now) is conflict
