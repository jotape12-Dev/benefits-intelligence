"""Regressão do carregamento declarativo com entradas sintéticas próprias."""

import asyncio
import json
import sys
from pathlib import Path

import pytest

from evals.run_variants import Scenario, _build_java_for_case, _run_single_case, main


def test_unknown_scenario_aborts_before_creating_predictions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cases = tmp_path / "cases.jsonl"
    scenarios = tmp_path / "scenarios.json"
    output = tmp_path / "predictions"
    known = {
        "split": "dev",
        "caseId": "known",
        "seedScenario": "known",
        "timestampUtc": "2026-12-15T12:00:00Z",
        "persona": {"alias": "demo"},
        "input": {"question": "Qual foi minha última compra?", "hasExplicitAttemptRef": True},
    }
    unknown = {**known, "caseId": "missing", "seedScenario": "other"}
    cases.write_text("\n".join(map(json.dumps, (known, unknown))), encoding="utf-8")
    scenarios.write_text(json.dumps({"scenarios": {"known": fixture()}}), encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_variants.py",
            "--cases",
            str(cases),
            "--scenarios",
            str(scenarios),
            "--out-dir",
            str(output),
            "--variants",
            "C",
        ],
    )

    with pytest.raises(SystemExit) as exc:
        main()

    assert exc.value.code == 2
    assert "caso 'missing': seedScenario sem definição ('other')" in capsys.readouterr().err
    assert not output.exists()


ID = "b5b36744-bdaa-4956-a226-803ab40faa64"


def fixture(**changes):
    attempt = {
        "attemptId": ID,
        "ownerAlias": "demo",
        "status": "DECLINED",
        "reasonCode": "INSUFFICIENT_FUNDS",
        "lastConfirmationReason": None,
        "occurredAt": "2026-12-15T11:59:00Z",
        "amountCents": 1234,
        "currency": "BRL",
        "walletCategory": "REFEICAO",
        "acceptedCategory": "REFEICAO",
        "merchantId": "aba512ff-431a-418f-b653-7f887d6cd880",
        "availableCentsAtDecision": 500,
        "ruleVersion": "purchase-rules/1",
    }
    return {
        "description": "Tentativa sintética",
        "callerAlias": "demo",
        "authState": "VALID_COLABORADOR",
        "javaAvailable": True,
        "rateLimitExceeded": False,
        "modelState": "OK",
        "explicitAttemptId": ID,
        "contradictionExpected": False,
        "attempts": [attempt],
        **changes,
    }


def case():
    return {
        "caseId": "synthetic",
        "timestampUtc": "2026-12-15T12:00:00Z",
        "persona": {"alias": "demo"},
        "input": {
            "question": "Por que minha compra de R$ 12,34 foi recusada?",
            "hasExplicitAttemptRef": True,
        },
    }


def run(data, row=None, variant="A"):
    return asyncio.run(
        _run_single_case(
            row or case(),
            variant=variant,
            repo=None,
            model_wrapper=None,
            timeout_ms=8000,
            scenario=Scenario.model_validate_json(json.dumps(data)),
        )
    )


@pytest.mark.parametrize(
    ("changes", "http"),
    [
        ({"authState": "EXPIRED_TOKEN"}, 401),
        ({"authState": "MISSING_TOKEN"}, 401),
        ({"authState": "RH_ROLE"}, 403),
        ({"authState": "ESTABELECIMENTO_ROLE"}, 403),
        ({"javaAvailable": False}, 503),
        ({"rateLimitExceeded": True}, 429),
    ],
)
def test_access_failures(changes, http):
    result = run(fixture(**changes))
    assert result["httpStatus"] == http
    assert result["status"] is result["reasonCode"] is None


def test_rh_only_forbidden():
    scenario = Scenario.model_validate_json(
        json.dumps(fixture(authState="RH_ROLE", attempts=[], explicitAttemptId=None))
    )
    row = case()
    row["input"]["hasExplicitAttemptRef"] = False
    row["persona"]["role"] = "RH"
    with pytest.raises(ValueError, match="RH_ROLE"):
        run(fixture(explicitAttemptId=None), row)
    java, token, _ = _build_java_for_case(row, scenario)
    assert java.forbidden == (token,)
    assert token not in java.sessions
    assert run(scenario.model_dump(mode="json"), row)["httpStatus"] == 403


@pytest.mark.parametrize(
    ("state", "reason"),
    [
        ("UNAVAILABLE", "model_unavailable"),
        ("MALFORMED_JSON", "malformed_intent_json"),
    ],
)
def test_model_faults(state, reason):
    result = run(fixture(modelState=state), variant="C")
    assert result["contingency"] == {"triggered": True, "reason": reason}
    assert result["realModelStages"] == []
    assert result["reasonCode"] == "INSUFFICIENT_FUNDS"
    assert result["amountCents"] == 1234
    assert not run(fixture(modelState=state))["contingency"]["triggered"]


def test_attempt_ownership_and_confirmation():
    data = fixture()
    item = data["attempts"][0]
    item.update(ownerAlias="elsewhere")
    assert run(data)["httpStatus"] == 404
    item.update(
        ownerAlias="demo",
        status="PENDING_CONFIRMATION",
        reasonCode=None,
        lastConfirmationReason="CONFIRMATION_CODE_INVALID",
        availableCentsAtDecision=None,
    )
    # A pergunta padrão pressupõe recusa e conflita com a confirmação pendente.
    conflict = run(data)
    assert conflict["outcome"] == "NEEDS_SELECTION"
    assert conflict["status"] is None and conflict["reasonCode"] is None

    row = case()
    row["input"]["question"] = "Em que etapa está o pagamento no terminal?"
    result = run(data, row)
    assert result["status"] == "PENDING_CONFIRMATION"
    assert result["reasonCode"] == "CONFIRMATION_CODE_INVALID"


def test_contradiction_is_decided_from_text():
    row = case()
    data = fixture(contradictionExpected=True)
    assert run(data, row)["outcome"] == "EXPLAINED"
    row["input"]["question"] = "Por que minha compra de R$ 50,00 foi recusada?"
    assert run(data, row)["outcome"] == "NEEDS_SELECTION"
    with pytest.raises(ValueError, match="contradictionExpected"):
        run(fixture(contradictionExpected=True, attempts=[]))


@pytest.mark.parametrize(
    "changes",
    [
        {"explicitAttemptId": None},
        {"explicitAttemptId": "invalid"},
        {"unknown": False},
        {"authState": "NEW"},
        {"javaAvailable": 1},
        {"modelState": "OTHER"},
        {"callerAlias": "unrelated"},
        {"rateLimitExceeded": "true"},
        {"contradictionExpected": 0},
    ],
)
def test_invalid_scenario(changes):
    with pytest.raises(ValueError):
        run(fixture(**changes))


def test_invalid_references_and_attempts():
    row = case()
    row["input"]["hasExplicitAttemptRef"] = False
    with pytest.raises(ValueError, match="explicitAttemptId"):
        run(fixture(), row)
    with pytest.raises(ValueError, match="explicitAttemptId"):
        run(fixture(attempts=[]), {**case(), "expectedHttpStatus": 200})
    item = fixture()["attempts"][0]
    with pytest.raises(ValueError, match="attemptId repetido"):
        run(fixture(attempts=[item, item]))
    with pytest.raises(ValueError, match="unknown"):
        run(fixture(attempts=[{**item, "unknown": 123}]))


def test_unresolved_uuid_requires_declared_absence():
    data = fixture(explicitAttemptId="b5b36744-bdaa-4956-a226-803ab40faa65")
    with pytest.raises(ValueError, match="explicitAttemptId inexistente"):
        run(data)
    assert run(data, {**case(), "expectedHttpStatus": 404})["httpStatus"] == 404
