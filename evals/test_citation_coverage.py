"""A recuperação sem emissão não satisfaz a exigência de citação."""

import pytest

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
