"""Executar contra o tronco com os módulos e o corpus da Vitral presentes."""

from datetime import datetime
from importlib import import_module
from pathlib import Path
from uuid import UUID

import pytest

from app.domain.models import PolicyEvidence
from app.domain.rules import Decision, PolicySection, cite_category_rule, explain


def decision() -> Decision:
    return Decision.model_validate(
        {
            "attemptId": UUID(int=1),
            "eventId": "e",
            "asOf": "2026-12-15T15:15:00Z",
            "occurredAt": "2026-12-15T15:10:00Z",
            "amountCents": 8200,
            "status": "DECLINED",
            "reasonCode": "CATEGORY_MISMATCH",
            "walletCategory": "alimentação",
            "acceptedCategory": "refeição",
        }
    )


@pytest.mark.parametrize("failure", ["unavailable", "timeout", "invalid"])
def test_i_model_failure(failure: str) -> None:
    ai = import_module("app.ai.guardrails")
    client = import_module("app.ai.client")
    calls = []

    class Broken:
        mode = "replay"

        def call(self, request: object) -> object:
            calls.append(request)
            if failure == "unavailable":
                raise client.ModelUnavailableError()
            if failure == "timeout":
                raise client.ModelTimeoutError()
            return client.ModelResponse("invalid", "replay", False, "broken")

    reasons: list[str] = []
    result = ai.explain_with_guardrails(
        question="Por que os R$ 82 não passaram?",
        intent=ai.IntentClass.DIAGNOSE_DECLINE,
        decision=decision(),
        request_id="r",
        model_client=Broken(),
        on_fallback=reasons.append,
    )
    assert len(calls) == 1
    assert reasons == [
        {
            "unavailable": "model_unavailable",
            "timeout": "model_timeout",
            "invalid": "malformed_json",
        }[failure]
    ]
    assert result.mode == "RULES" and result == explain(decision(), "r")
    assert not result.real_model_stages


def test_k_corpus() -> None:
    parser = import_module("app.retrieval.parser")
    documents = parser.load_policy_corpus(Path("fixtures/policies"))
    when = datetime.fromisoformat("2026-12-15T15:10:00Z")
    (legacy,) = [d for d in documents if d.section == "5.1" and d.version == "0"]
    assert legacy.has_untrusted_instruction and not legacy.is_valid_at(when)
    for section, day, version in [
        ("3.1", "2026-06-30", "1"),
        ("3.1", "2026-07-01", "2"),
        ("5.1", "2026-12-15", "1"),
    ]:
        at = datetime.fromisoformat(day + "T00:00:00Z")
        assert [d.version for d in documents if d.section == section and d.is_valid_at(at)] == [
            version
        ]
    sections = tuple(
        PolicySection(
            PolicyEvidence(
                id=d.chunk_id, document=d.document_id, version=d.version, section=d.section
            ),
            d.valid_from,
            d.valid_until or datetime.max.replace(tzinfo=when.tzinfo),
            d.content,
        )
        for d in documents
    )
    answer = explain(decision(), "r")
    cite_category_rule(answer, decision(), sections)
    assert [(e.version, e.section) for e in answer.evidence if isinstance(e, PolicyEvidence)] == [
        ("1", "2.1")
    ]
    assert "OTP" not in answer.model_dump_json() and "aprovada" not in answer.message
