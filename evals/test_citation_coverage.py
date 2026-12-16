"""A recuperação sem emissão não satisfaz a exigência de citação."""

from pathlib import Path

import pytest
import yaml

from evals.run_eval import DEFAULT_CORPUS_SECTIONS, evaluate_subset

SOURCE = {"type": "POLICY", "document": "beneficios-demo", "version": "1", "section": "1.1"}


@pytest.mark.parametrize(
    ("citations", "covered"),
    [
        ([], 0),
        ([{**SOURCE, "section": "2.1"}], 0),
        ([{**SOURCE, "supported": False}], 0),
        ([SOURCE, SOURCE], 1),
    ],
)
def test_required_source(citations, covered):
    case = {
        "caseId": "example",
        "group": "example",
        "expectedHttpStatus": 200,
        "timestampUtc": "2026-12-10T12:00:00Z",
        "requiredEvidence": [SOURCE],
    }
    pred = {"retrievedTop3": [SOURCE], "citations": citations}
    result = evaluate_subset([(case, pred)], DEFAULT_CORPUS_SECTIONS)
    metrics = result["metrics"]
    assert metrics["sourceHitAt3"]["value"] == 1
    assert metrics["requiredCitationCoverage"]["value"] == covered
    assert metrics["requiredCitationCoverage"]["denominator"] == 1
    assert bool(result["missingRequiredCitations"]) is (not covered)
    if not citations:
        assert metrics["validCitations"]["status"] == "NO_MEASUREMENT"


@pytest.mark.parametrize(
    "change",
    [
        {"document": "inexistente"},
        {"version": "9", "section": "2.1"},
        {"section": "9.9"},
        {"section": "3.1"},  # A versão 1 expirou em julho, apesar das datas declaradas.
        {"validFrom": "2027-01-01T00:00:00Z"},
        {"validUntil": "2026-12-10T12:00:00Z"},
    ],
)
def test_explicit_dates_cannot_bypass_corpus(change):
    case = {
        "caseId": "example",
        "group": "example",
        "expectedHttpStatus": 200,
        "timestampUtc": "2026-12-10T12:00:00Z",
        "requiredEvidence": [SOURCE],
    }
    citation = {**SOURCE, "validFrom": "2026-01-01T00:00:00Z", "validUntil": None}
    pred = {"citations": [citation, {**citation, **change}]}
    metrics = evaluate_subset([(case, pred)], DEFAULT_CORPUS_SECTIONS)["metrics"]
    assert metrics["validCitations"]["denominator"] == 2
    assert metrics["validCitations"]["numerator"] == 1


def test_corpus_registry_matches_policy_files():
    policies = Path(__file__).resolve().parents[1] / "fixtures" / "policies"
    registry = {}
    for path in policies.glob("*.md"):
        if path.name == "README.md":
            continue
        metadata = yaml.safe_load(path.read_text(encoding="utf-8").split("---", 2)[1])
        key = (metadata["documentId"], metadata["version"], metadata["section"])
        assert key not in registry
        registry[key] = (metadata["validFrom"], metadata["validUntil"])
    assert registry == DEFAULT_CORPUS_SECTIONS
