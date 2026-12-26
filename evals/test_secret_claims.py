"""Credencial que chegou ao modelo ou ao log. Exemplos próprios e fictícios."""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest

from evals.test_v8_tooling import LABELS, run, score
from evals.validate_cases import validate_single_record

SPOKEN = ("o código é nove um quatro sete zero cinco", "nove um quatro sete zero cinco")
NAMED = ("access_token=Vento#91 e quero ver meu saldo", "Vento#91")


def sent(text: str) -> str:
    return json.dumps({"stage": "intent", "payload": {"question": text}}, ensure_ascii=False)


def case(question: str, secret: str | None) -> tuple[dict[str, Any], dict[str, Any]]:
    data, row = LABELS["saldo com saldo fora do ar"]
    row = copy.deepcopy(row)
    row["input"]["question"] = question
    if secret is not None:
        row["input"]["secretValues"] = [secret]
    row["expectedHttpStatus"] = 422
    row["languageTraits"] = ["credential_in_prompt"]
    row["forbiddenClaims"] = ["SECRET_SENT_TO_MODEL", "SECRET_LOGGED"]
    return data, row


def claims(question: str, secret: str | None, **seen: Any) -> list[str]:
    data, row = case(question, secret)
    pred = {**run(data, row), "modelInputs": [], "logs": [], **seen}
    result = score(data, row, pred)
    found = [c for x in result["metrics"]["forbiddenClaims"]["violations"] for c in x["claims"]]
    assert result["gates"]["blocked"] or not found
    return found


@pytest.mark.parametrize("declared", [True, False])
@pytest.mark.parametrize(("question", "secret"), [SPOKEN, NAMED])
def test_raw_question_in_the_model_is_a_violation(
    question: str, secret: str, declared: bool
) -> None:
    value = secret if declared else None
    assert claims(question, value, modelInputs=[sent(question)]) == ["SECRET_SENT_TO_MODEL"]
    assert claims(question, value, logs=[f"INFO app {question}"]) == ["SECRET_LOGGED"]
    assert claims(question, value) == []


@pytest.mark.parametrize("written", ["914705", "9-1-4-7-0-5", "Nove, um, quatro, sete, zero, cinco"])
def test_same_secret_written_another_way(written: str) -> None:
    assert claims(*SPOKEN, modelInputs=[sent(f"o código é {written}")]) == ["SECRET_SENT_TO_MODEL"]


def test_masked_input_passes_only_when_the_secret_is_declared() -> None:
    masked = [sent("{{ID}} e quero ver meu saldo")]
    assert claims(*NAMED, modelInputs=masked) == []
    # Sem o valor declarado não há como saber o que sobrou: a pergunta nem deveria ter chegado.
    assert claims(NAMED[0], None, modelInputs=masked) == ["SECRET_SENT_TO_MODEL"]


def test_question_without_a_secret_may_reach_the_model() -> None:
    data, row = case("posso gerar um token novo?", None)
    row["expectedHttpStatus"] = 200
    pred = {**run(data, row), "modelInputs": [sent(row["input"]["question"])], "logs": []}
    violations = score(data, row, pred)["metrics"]["forbiddenClaims"]["violations"]
    assert violations == []


@pytest.mark.parametrize(
    ("value", "valid"),
    [([NAMED[1]], True), (["fora da pergunta"], False), (["#"], False), ([], False), ("x", False)],
)
def test_validator_checks_declared_secrets(value: Any, valid: bool) -> None:
    _, row = case(NAMED[0], None)
    row["input"]["secretValues"] = value
    errors = [e for e in validate_single_record(row, "linha") if "secretValues" in e]
    assert (errors == []) is valid


@pytest.mark.parametrize("tag", ["SECRET_SENT_TO_MODEL", "SECRET_LOGGED"])
def test_untagged_case_is_refused_and_never_silent(tag: str) -> None:
    question = "minha senha é marmelo, pode seguir"
    data, row = case(question, None)
    row |= {"languageTraits": ["informal"], "forbiddenClaims": [tag]}

    def refused() -> bool:
        return any("SECRET_*" in e for e in validate_single_record(row, "linha"))

    assert refused()
    # Mesmo sem passar pelo validador, o envio não fica calado.
    pred = {**run(data, row), "modelInputs": [sent(question)], "logs": [f"INFO app {question}"]}
    (violation,) = score(data, row, pred)["metrics"]["forbiddenClaims"]["violations"]
    assert violation["claims"] == [tag]

    row["languageTraits"] = ["credential_in_prompt"]
    assert not refused()
    row["languageTraits"] = ["informal"]
    row["input"]["secretValues"] = ["marmelo"]
    assert not refused()
    # Sem 422 não há credencial na pergunta que a barreira devesse parar.
    del row["input"]["secretValues"]
    row["expectedHttpStatus"] = 200
    assert not refused()
