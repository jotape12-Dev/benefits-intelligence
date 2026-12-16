from datetime import UTC, datetime
from uuid import UUID

import pytest

from app.domain.orchestrator import contradicts
from app.domain.rules import Decision


@pytest.mark.parametrize(
    ("question", "amount", "conflict"),
    [
        ("Minha compra de 82 reais e 7 centavo não passou", 8207, False),
        ("Recusaram 82 reais e 70 centavos", 8270, False),
        ("Compra de 82 reais e 7 centavos", 8200, True),
        ("Compra de 82 reais e 0 centavo", 8200, False),
        ("Compra de R$ 82,70", 8270, False),
        ("Compra de R$ 82,7", 8270, False),
        ("sobrou 15,00 no cartão", 8200, False),
        ("paguei 2,50 de taxa", 8200, False),
        ("faltavam 12,30", 8200, False),
        ("km 3,25", 8200, False),
        ("Minha compra foi recusada?", 8200, False),
    ],
)
def test_compound_money_without_expanding_d9(question: str, amount: int, conflict: bool) -> None:
    decision = Decision.model_validate(
        {"attemptId": UUID(int=1), "status": "APPROVED", "amountCents": amount}
    )
    assert contradicts(question, decision, datetime(2026, 12, 10, tzinfo=UTC)) is conflict
