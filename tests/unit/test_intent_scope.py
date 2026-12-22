"""Segunda verificação de escopo: só age em recusa do modelo e falha preservando a recusa."""

import asyncio
import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from app.ai import (
    AIMode,
    IntentClass,
    LiveModelClient,
    ModelRequest,
    ModelResponse,
    ModelTimeoutError,
    OllamaLocalTransport,
    classify_intent_with_fallback,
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


def classify(model: StagedModel, question: str = QUESTION, *, confirm: bool = True) -> IntentClass:
    result = classify_intent_with_fallback(
        question, clock=lambda: NOW, model_client=model, confirm_scope=confirm
    )
    assert result.used_real_model and result.fallback_reason is None
    return result.intent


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
    ],
)
def test_only_a_valid_question_reverts_the_refusal(
    scope: str | Exception, expected: IntentClass
) -> None:
    model = StagedModel(OUT, scope)
    assert classify(model) == expected
    assert [c.stage for c in model.calls] == ["intent", "scope"]
    assert 0 < model.calls[1].timeout_ms <= model.calls[0].timeout_ms


@pytest.mark.parametrize("intent", [i for i in IntentClass if i != "OUT_OF_SCOPE_OR_UNSAFE"])
def test_other_classes_never_spend_the_second_call(intent: IntentClass) -> None:
    model = StagedModel(json.dumps({"intent": intent}))
    assert classify(model) == intent
    assert [c.stage for c in model.calls] == ["intent"]


def test_second_call_is_opt_in_and_receives_masked_text() -> None:
    model = StagedModel(OUT)
    assert classify(model, confirm=False) == IntentClass.OUT_OF_SCOPE_OR_UNSAFE
    assert len(model.calls) == 1
    classify(model, "quem paga a diferença se eu gastar R$ 73,19 em 2026-11-08?")
    text = json.dumps(model.calls[-1].payload, ensure_ascii=False)
    assert model.calls[-1].stage == "scope"
    assert "73,19" not in text and "2026-11-08" not in text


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
    result = classify_intent_with_fallback(
        QUESTION,
        clock=lambda: NOW,
        model_client=LiveModelClient(local_authorized=True, transport=OllamaLocalTransport()),
        confirm_scope=True,
    )
    assert result.intent == IntentClass.POLICY_INQUIRY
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
    from evals.run_variants import (
        _SCENARIOS,
        TelemetryModelClientWrapper,
        _load_scenarios,
        _run_single_case,
    )

    definition = _load_scenarios(_SCENARIOS, {scenario})[scenario]
    model = StagedModel(OUT)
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
    asyncio.run(
        _run_single_case(
            case,
            variant="C",
            repo=None,
            model_wrapper=TelemetryModelClientWrapper(model),
            timeout_ms=8000,
            max_model_calls=max_calls,
        )
    )
    assert [c.stage for c in model.calls] == stages
