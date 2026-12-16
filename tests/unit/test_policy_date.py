from datetime import UTC, datetime

import pytest

from app.diagnosis import InvalidPolicyDate, policy_date

NOW = datetime(2026, 12, 15, tzinfo=UTC)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("em 12/02/2026", "2026-02-12T00:00Z"),
        ("antes de 01/07/2026", "2026-06-30T23:59:59.999999Z"),
        ("em 2026-07-01", "2026-07-01T00:00Z"),
        ("em 2025", "2025-01-01T00:00Z"),
        ("antes de 2026", "2025-12-31T23:59:59.999999Z"),
        ("em março de 2026", "2026-03-01T00:00Z"),
        ("antes de julho 2026", "2026-06-30T23:59:59.999999Z"),
        ("limite em 2000 reais", NOW.isoformat()),
        ("compra de R$ 2025", NOW.isoformat()),
    ],
)
def test_policy_period(text: str, expected: str) -> None:
    assert policy_date(text, NOW) == datetime.fromisoformat(expected)


def test_invalid_date_does_not_select_current_rules() -> None:
    with pytest.raises(InvalidPolicyDate):
        policy_date("em 31/02/2026", NOW)


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("em abril deste ano", "2026-04-01T00:00Z"),
        ("em março desse ano", "2026-03-01T00:00Z"),
        ("em fevereiro neste ano", "2026-02-01T00:00Z"),
        ("em maio nesse ano", "2026-05-01T00:00Z"),
        ("no ano de 2026", "2026-01-01T00:00Z"),
        ("em 2025", "2025-01-01T00:00Z"),
        ("em março de 2025", "2025-03-01T00:00Z"),
        ("antes de julho deste ano", "2026-06-30T23:59:59.999999Z"),
    ],
)
def test_relative_month_preserves_explicit_year(question: str, expected: str) -> None:
    assert policy_date(question, NOW) == datetime.fromisoformat(expected)
