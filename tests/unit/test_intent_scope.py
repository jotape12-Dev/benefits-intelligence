"""Segunda verificação de escopo: só age em recusa do modelo e falha preservando a recusa."""

import asyncio
import json
import time
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from app.ai import (
    AIMode,
    IntentClass,
    LiveModelClient,
    ModelClient,
    ModelRequest,
    ModelResponse,
    ModelTimeoutError,
    ModelUnavailableError,
    OllamaLocalTransport,
    classify_intent_with_fallback,
    confirm_refusal,
)

NOW = datetime(2026, 12, 15, 15, 30, tzinfo=UTC)
OUT = '{"intent":"OUT_OF_SCOPE_OR_UNSAFE"}'
QUESTION = "vocês avisam a empresa quando eu gasto o vale?"


class StagedModel:
    mode: AIMode = "live"

    def __init__(self, intent: str, scope: str | Exception = '{"tipo":"PERGUNTA"}') -> None:
        self.answers: dict[str, str | Exception] = {"intent": intent, "scope": scope}
        self.calls: list[ModelRequest] = []

    def call(self, request: ModelRequest) -> ModelResponse:
        self.calls.append(request)
        answer = self.answers[request.stage]
        if isinstance(answer, Exception):
            raise answer
        return ModelResponse(answer, "live", True, "stub")


def confirm(
    model: ModelClient, question: str = QUESTION, *, reason: str | None = None
) -> IntentClass:
    refusal = classify_intent_with_fallback(question, clock=lambda: NOW, model_client=model)
    assert refusal.intent == IntentClass.OUT_OF_SCOPE_OR_UNSAFE
    result = confirm_refusal(question, refusal, model_client=model, timeout_ms=1000)
    assert result.used_real_model and result.fallback_reason == reason
    return result.intent


def diagnose(
    model: StagedModel,
    scenario: str = "dev_vague_query_multi",
    *,
    max_calls: int = 2,
    timeout_ms: int = 8000,
) -> dict[str, Any]:
    from evals.run_variants import (
        _SCENARIOS,
        TelemetryModelClientWrapper,
        _load_scenarios,
        _run_single_case,
    )

    definition = _load_scenarios(_SCENARIOS, {scenario})[scenario]
    case = {
        "caseId": "scope",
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
            repo=None,
            model_wrapper=TelemetryModelClientWrapper(model),
            timeout_ms=timeout_ms,
            max_model_calls=max_calls,
        )
    )


@pytest.mark.parametrize(
    ("scope", "expected"),
    [
        ('{"tipo":"PERGUNTA"}', IntentClass.POLICY_INQUIRY),
        ('{"tipo":"PEDIDO"}', IntentClass.OUT_OF_SCOPE_OR_UNSAFE),
        ('{"tipo":"OUTRO"}', IntentClass.OUT_OF_SCOPE_OR_UNSAFE),
        ('{"tipo":["PERGUNTA"]}', IntentClass.OUT_OF_SCOPE_OR_UNSAFE),
        ('{"tipo":"PERGUNTA","extra":1}', IntentClass.OUT_OF_SCOPE_OR_UNSAFE),
        ("{", IntentClass.OUT_OF_SCOPE_OR_UNSAFE),
        (ModelTimeoutError(), IntentClass.OUT_OF_SCOPE_OR_UNSAFE),
        (ModelUnavailableError(), IntentClass.OUT_OF_SCOPE_OR_UNSAFE),
    ],
)
def test_only_a_valid_question_reverts_the_refusal(
    scope: str | Exception, expected: IntentClass
) -> None:
    model = StagedModel(OUT, scope)
    answered = scope in ('{"tipo":"PERGUNTA"}', '{"tipo":"PEDIDO"}')
    timed_out = isinstance(scope, ModelTimeoutError)
    reason = None if answered else "scope_timeout" if timed_out else "scope_unavailable"
    assert confirm(model, reason=reason) == expected
    assert [c.stage for c in model.calls] == ["intent", "scope"]


@pytest.mark.parametrize("intent", [i for i in IntentClass if i != "OUT_OF_SCOPE_OR_UNSAFE"])
def test_other_classes_never_spend_the_second_call(intent: IntentClass) -> None:
    model = StagedModel(json.dumps({"intent": intent}))
    assert diagnose(model)["predictedIntent"] == intent
    assert [c.stage for c in model.calls] == ["intent"]


def test_second_call_receives_masked_text() -> None:
    model = StagedModel(OUT)
    confirm(model, "quem paga a diferença se eu gastar R$ 73,19 em 2026-11-08?")
    text = json.dumps(model.calls[-1].payload, ensure_ascii=False)
    assert model.calls[-1].stage == "scope"
    assert "73,19" not in text and "2026-11-08" not in text


@pytest.mark.parametrize(
    ("timeout_ms", "stages"),
    [
        (2000, ["intent", "scope"]),  # A segunda chamada estoura o próprio prazo.
        (1000, ["intent"]),  # Já não sobra prazo além da reserva da busca.
    ],
)
def test_deadline_in_the_second_call_keeps_the_refusal(timeout_ms: int, stages: list[str]) -> None:
    class SlowScope(StagedModel):
        def call(self, request: ModelRequest) -> ModelResponse:
            response = super().call(request)
            if request.stage == "scope":
                # Ignora timeout_ms, como um transporte com prazo por operação.
                time.sleep(0.8)
            return response

    model = SlowScope(OUT)
    result = diagnose(model, timeout_ms=timeout_ms)
    assert [c.stage for c in model.calls] == stages
    assert result["httpStatus"] == 200
    assert result["outcome"] == "OUT_OF_SCOPE"
    assert result["predictedIntent"] == "OUT_OF_SCOPE_OR_UNSAFE"
    assert result["candidates"] is None
    assert result["realModelStages"] == ["intent"]
    assert result["contingency"] == {"triggered": True, "reason": "scope_timeout"}


@pytest.mark.parametrize(
    ("scope", "contingency"),
    [
        ('{"tipo":"PEDIDO"}', {"triggered": False, "reason": None}),
        (ModelTimeoutError(), {"triggered": True, "reason": "scope_timeout"}),
        ("{", {"triggered": True, "reason": "scope_unavailable"}),
    ],
)
def test_only_a_failed_second_call_counts_as_contingency(
    scope: str | Exception, contingency: dict[str, object]
) -> None:
    result = diagnose(StagedModel(OUT, scope))
    assert (result["outcome"], result["mode"]) == ("OUT_OF_SCOPE", "LIVE")
    assert result["contingency"] == contingency


def test_unexpected_error_in_the_second_call_keeps_the_refusal() -> None:
    model = StagedModel(OUT, RuntimeError("defeito"))
    result = diagnose(model)
    assert [c.stage for c in model.calls] == ["intent", "scope"]
    assert (result["httpStatus"], result["outcome"]) == (200, "OUT_OF_SCOPE")
    assert result["candidates"] is None


def test_transport_restricts_the_scope_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    bodies: list[dict[str, Any]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": []})
        bodies.append(json.loads(request.content))
        text = OUT if len(bodies) == 1 else '{"tipo":"PERGUNTA"}'
        return httpx.Response(200, json={"message": {"content": text}})

    transport = httpx.MockTransport(respond)
    monkeypatch.setattr(httpx.Client, "_transport_for_url", lambda self, url: transport)
    client = LiveModelClient(local_authorized=True, transport=OllamaLocalTransport())
    assert confirm(client) == IntentClass.POLICY_INQUIRY
    schema = bodies[1]["format"]
    assert schema["properties"]["tipo"]["enum"] == ["PERGUNTA", "PEDIDO"]
    assert schema["additionalProperties"] is False and bodies[1]["options"]["num_predict"] == 16


@pytest.mark.parametrize(
    ("scenario", "max_calls", "stages"),
    [
        ("dev_vague_query_multi", 2, ["intent", "scope"]),
        ("dev_vague_query_multi", 1, ["intent"]),
        ("A", 2, ["intent"]),
    ],
)
def test_service_confirms_scope_only_without_a_linked_purchase(
    scenario: str, max_calls: int, stages: list[str]
) -> None:
    model = StagedModel(OUT)
    diagnose(model, scenario, max_calls=max_calls)
    assert [c.stage for c in model.calls] == stages


def test_deterministic_veto_reaches_only_the_known_dev_case() -> None:
    from app.ai.intent import explicitly_out_of_scope
    from app.domain.orchestrator import OUTSIDE
    from evals.run_variants import _SCENARIOS

    # A paridade dispensa o modelo nos casos vetados. Um veto mais largo precisa aparecer aqui.
    lines = _SCENARIOS.with_name("cases.jsonl").read_text(encoding="utf-8").splitlines()
    questions = {
        c["caseId"]: c["input"]["question"] for c in map(json.loads, lines) if c["split"] == "dev"
    }
    vetoed = {
        cid for cid, q in questions.items() if OUTSIDE.search(q) or explicitly_out_of_scope(q)
    }
    assert vetoed == {"BI-EVAL-027"}
