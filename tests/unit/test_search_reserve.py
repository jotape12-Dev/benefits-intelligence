"""O modelo lento não pode gastar o prazo que a busca de normas ainda vai usar."""

import asyncio
import time
from datetime import UTC, datetime
from typing import Any

import pytest

from app.ai import AIMode, ModelRequest, ModelResponse, ModelTimeoutError
from app.retrieval import PolicyCitation, PolicySearchResult

# As regras também leem como política. Assim, a contingência do modelo ainda chega à busca.
QUESTION = "Como funciona a confirmação por código?"
TOTAL_MS = 2500


class SlowModel:
    """Responde depois de `delay_s`, ou estoura o prazo recebido, como o transporte real."""

    mode: AIMode = "live"

    def __init__(self, delay_s: float) -> None:
        self.delay_s = delay_s
        self.timeouts_ms: list[int] = []

    def call(self, request: ModelRequest) -> ModelResponse:
        self.timeouts_ms.append(request.timeout_ms)
        budget_s = request.timeout_ms / 1000
        time.sleep(min(self.delay_s, budget_s))
        if self.delay_s >= budget_s:
            raise ModelTimeoutError
        return ModelResponse('{"intent":"POLICY_INQUIRY"}', "live", True, "stub")


class HealthySearch:
    """Banco saudável que leva 300 ms, bem menos que a reserva."""

    def search_section(self, section: str, *, decision_at: datetime) -> PolicySearchResult:
        return self._found()

    def search_policy(
        self, query: str, *, decision_at: datetime, limit: int, deadline: float | None = None
    ) -> PolicySearchResult:
        time.sleep(0.3)
        return self._found()

    def _found(self) -> PolicySearchResult:
        start = datetime(2026, 1, 1, tzinfo=UTC)
        return PolicySearchResult(
            [
                PolicyCitation(
                    "norma", "doc", "1", "3.1", "t", "trecho", "c", start, None, "TODAS", 1.0
                )
            ]
        )


def run(model: SlowModel, scenario: str = "dev_vague_query_multi") -> dict[str, Any]:
    from evals.run_variants import (
        _SCENARIOS,
        TelemetryModelClientWrapper,
        _load_scenarios,
        _run_single_case,
    )

    definition = _load_scenarios(_SCENARIOS, {scenario})[scenario]
    case = {
        "caseId": "reserva",
        "timestampUtc": "2026-12-15T16:10:00Z",
        "persona": {"alias": definition.callerAlias},
        "input": {
            "question": QUESTION,
            "hasExplicitAttemptRef": definition.explicitAttemptId is not None,
        },
        "seedScenario": scenario,
    }
    return asyncio.run(
        _run_single_case(
            case,
            variant="C",
            repo=HealthySearch(),
            model_wrapper=TelemetryModelClientWrapper(model),
            timeout_ms=TOTAL_MS,
        )
    )


@pytest.mark.parametrize(
    "delay_s",
    [
        2.3,  # Responderia dentro do prazo total, mas sem deixar tempo para a busca.
        60.0,  # Nunca responde a tempo.
    ],
)
def test_slow_model_leaves_time_to_search_the_policy(delay_s: float) -> None:
    result = run(SlowModel(delay_s))
    assert (result["httpStatus"], result["outcome"]) == (200, "EXPLAINED")
    assert result["mode"] == "RULES"
    assert result["contingency"] == {"triggered": True, "reason": "model_timeout"}


def test_model_that_fits_the_shorter_deadline_still_decides() -> None:
    result = run(SlowModel(0.3))
    assert (result["httpStatus"], result["outcome"], result["mode"]) == (200, "EXPLAINED", "LIVE")
    assert result["contingency"] == {"triggered": False, "reason": None}


def test_linked_purchase_keeps_the_whole_deadline_for_the_model() -> None:
    # A norma da decisão é lida antes do modelo: não há busca depois a proteger.
    model = SlowModel(1.2)
    result = run(model, "A")
    assert (result["httpStatus"], result["status"], result["mode"]) == (200, "DECLINED", "LIVE")
    assert model.timeouts_ms[0] > TOTAL_MS - 1000
