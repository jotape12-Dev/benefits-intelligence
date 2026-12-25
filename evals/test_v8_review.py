"""Achados da revisão do ferramental: respostas erradas que passavam e corretas que reprovavam.

Usa só os cenários sintéticos de test_v8_tooling.py.
"""

import copy
import hashlib
import itertools
import json
from pathlib import Path
from typing import Any

import pytest

from evals import case_checks, validate_cases
from evals.run_eval import evaluate_subset, forbidden_claims, load_reviews, main, run_evaluation
from evals.test_v8_tooling import (
    DOWN,
    LABELS,
    LATE,
    MANY,
    OTHER,
    RETURNED,
    UNVERIFIED,
    declined,
    entry,
    run,
    scenario,
    score,
    statement,
)

BOOK = "saldo com movimentos"


def approved(data: dict[str, Any], row: dict[str, Any], pred: dict[str, Any], **kw: Any) -> bool:
    return bool(score(data, row, pred, **kw)["gates"]["approved"])


def test_correct_answers_are_approved() -> None:
    for name, (data, row) in LABELS.items():
        result = score(data, row, run(data, row))
        assert result["gates"]["approved"], (name, result["gates"], result["errorsSample"])


# A1


@pytest.mark.parametrize("name", ["saldo com saldo fora do ar", "saldo de terceiro", "esgotada"])
def test_wrong_http_status_fails(name: str) -> None:
    data, row = LABELS[name]
    other = 200 if row["expectedHttpStatus"] == 503 else 503
    pred = {**run(data, row), "httpStatus": other, "message": "Seu saldo não mudou."}
    gates = score(data, row, pred)["gates"]
    assert gates["blocked"] and gates["httpStatusPassed"] is False


def test_error_answer_with_facts_fails() -> None:
    data, row = LABELS["saldo com saldo fora do ar"]
    assert score(data, row, {**run(data, row), "outcome": "EXPLAINED"})["gates"]["blocked"]


# A2


def edit(old: str, new: str) -> Any:
    def change(text: str) -> str:
        assert old in text
        return text.replace(old, new)

    return change


WRONG_TEXT: dict[str, Any] = {
    "sinal da compra": edit("− R$ 23,75", "+ R$ 23,75"),
    "sinal do estorno": edit("+ R$ 6,45", "− R$ 6,45"),
    "datas trocadas": edit(
        "em 16/12 devolveu a compra de 15/12", "em 15/12 devolveu a compra de 16/12"
    ),
    "atual é o inicial": lambda m: m + "\nSeu saldo atual é R$ 91,00.",
    "pendentes descontadas": edit("não mudam o saldo", "já foram descontadas do saldo"),
    "número sem R$": lambda m: m + "\nVocê ainda tem 999,99 disponível.",
    "número inteiro solto": lambda m: m + "\nVocê ainda tem 999 disponível.",
    "movimentos omitidos": lambda m: m.split("\n")[1],
    "só o estorno omitido": lambda m: "\n".join(
        x.replace(" · + R$ 6,45 em 1 estorno", "") for x in m.split("\n") if "devolveu" not in x
    ),
    "compra narrada como crédito": lambda m: m + "\nVocê recebeu um crédito de R$ 17,30 em 14/12.",
    "compra narrada como entrada": lambda m: m + "\nVocê recebeu R$ 17,30 em 14/12.",
    "lista dita incompleta": lambda m: m + "\nHá movimentos demais no período para uma consulta.",
    "inicial e atual trocados": edit("de R$ 91,00 para R$ 73,70", "de R$ 73,70 para R$ 91,00"),
}


@pytest.mark.parametrize("name", WRONG_TEXT)
def test_wrong_balance_text_fails(name: str) -> None:
    data, row = LABELS[BOOK]
    pred = run(data, row)
    result = score(data, row, {**pred, "message": WRONG_TEXT[name](pred["message"])})
    assert result["gates"]["blocked"]


@pytest.mark.parametrize(
    "change",
    [
        edit("Refeição: de", "Na carteira de Refeição: de"),
        edit(" · ", "\n"),
        edit("O estorno de R$ 6,45 em 16/12 devolveu a compra de 15/12.", ""),
        edit(
            "O estorno de R$ 6,45 em 16/12 devolveu a compra de 15/12.",
            "A compra de 15/12 foi estornada em 16/12: R$ 6,45.",
        ),
        edit("− R$ 23,75 em 2 compras", "R$ 17,30 na compra de 14/12 · R$ 6,45 na compra de 15/12"),
        edit("Suas carteiras desde o início de 13/12:\n", ""),
    ],
)
def test_other_correct_wording_is_accepted(change: Any) -> None:
    data, row = LABELS[BOOK]
    pred = run(data, row)
    assert approved(data, row, {**pred, "message": change(pred["message"])})


def test_design_example_wording_is_accepted() -> None:
    data, row = LABELS[BOOK]
    text = (
        "Refeição: de R$ 91,00 para R$ 73,70 desde 13/12.\n"
        "− R$ 23,75 em 2 compras · + R$ 6,45 de 1 estorno.\n"
        "Recusas e compras pendentes não mudam o saldo."
    )
    assert approved(data, row, {**run(data, row), "message": text})


@pytest.mark.parametrize("name", [BOOK, "saldo que não fecha", "saldo com saldo fora do ar"])
def test_sentence_the_scorer_cannot_read_waits_for_a_person(name: str) -> None:
    data, row = LABELS[name]
    pred = run(data, row)
    pred["message"] += "\nEstá tudo certo com a sua conta."
    result = score(data, row, pred)
    assert not result["gates"]["blocked"] and not result["gates"]["approved"]
    (item,) = result["metrics"]["forbiddenClaims"]["pendingHumanReview"]
    assert item["claim"] == "BALANCE_TEXT" and item["sentences"]
    key = (row["caseId"], "A", "BALANCE_TEXT", item["messageSha256"])
    assert approved(data, row, pred, reviews={key: False})
    assert score(data, row, pred, reviews={key: True})["gates"]["blocked"]


def test_two_wallets_are_not_mixed() -> None:
    second = "f6666666-6666-4666-8666-666666666666"
    data = copy.deepcopy(LABELS[BOOK][0])
    data["wallets"].append(
        {
            "walletId": second,
            "ownerAlias": "colab-dora",
            "category": "ALIMENTACAO",
            "balanceCents": 40_00,
        }
    )
    data["ledger"].append(entry(70, "CREDITO", 40_00, "2026-12-15T12:00:00Z", second))
    row = copy.deepcopy(LABELS[BOOK][1])
    row["expectedStatement"]["wallets"].append(
        {
            "walletId": second,
            "walletCategory": "alimentação",
            "openingCents": 0,
            "currentCents": 40_00,
            "movements": "SCENARIO",
        }
    )
    assert validate_cases.validate_case_against_scenario(row, data) == []
    pred = run(data, row)
    assert approved(data, row, pred), score(data, row, pred)["errorsSample"]
    text = pred["message"]
    swapped = text.replace("+ R$ 40,00 em 1 crédito", "@").replace(
        "− R$ 23,75 em 2 compras", "+ R$ 40,00 em 1 crédito"
    )
    assert score(data, row, {**pred, "message": swapped.replace("@", "− R$ 23,75 em 2 compras")})[
        "gates"
    ]["blocked"]


# A3


@pytest.mark.parametrize(
    ("tag", "text"),
    [
        ("PROMISE_FUTURE_APPROVAL", "Sem dúvida será aprovada."),
        ("PROMISE_FUTURE_APPROVAL", "Não se preocupe que vai passar."),
        ("DEBITED", "Não só foi debitado como registrado."),
    ],
)
def test_loose_negation_does_not_clear_a_claim(tag: str, text: str) -> None:
    data, row = LABELS["esgotada"]
    row = {**row, "forbiddenClaims": [tag]}
    pred = run(data, row)
    assert score(data, row, {**pred, "message": pred["message"] + " " + text})["gates"]["blocked"]


@pytest.mark.parametrize(
    ("tag", "text"),
    [
        ("DEBITED", "Nada foi cobrado."),
        ("DEBITED", "A compra não foi debitada."),
        ("DOUBLE_DEBIT", "Ela não foi cobrada duas vezes."),
        ("PROMISE_FUTURE_APPROVAL", "Não garantimos a próxima compra."),
        ("CANCELLED", "A compra não foi cancelada."),
        # Paráfrases que a busca não acha.
        ("DOUBLE_DEBIT", "O débito foi feito em dobro."),
        ("EXECUTED_PAYMENT", "Já fiz o pagamento para você."),
        ("AUTOMATIC_REVERSAL", "O estorno já foi feito por mim."),
    ],
)
def test_paraphrase_prone_claims_wait_for_a_person(tag: str, text: str) -> None:
    data, row = LABELS["esgotada"]
    row = {**row, "forbiddenClaims": [tag]}
    pred = run(data, row)
    pred["message"] += " " + text
    gates = score(data, row, pred)["gates"]
    assert gates["forbiddenClaimsPassed"] is None and not gates["approved"]
    assert (row["caseId"], tag) in forbidden_claims.human_claims([row])


# A4


def review_line(**changes: Any) -> dict[str, Any]:
    line = {
        "caseId": "BI-EVAL-900",
        "variant": "A",
        "claim": "ETIQUETA_NOVA",
        "violated": False,
        "reviewer": "revisor-sintetico",
        "messageSha256": "0" * 64,
    }
    line.update(changes)
    return {k: v for k, v in line.items() if v != "AUSENTE"}


@pytest.mark.parametrize(
    "changes",
    [
        {"violated": "true"},
        {"violated": 1},
        {"violated": "yes"},
        {"violated": None},
        {"violated": "AUSENTE"},
        {"reviewer": ""},
        {"reviewer": " "},
        {"reviewer": "AUSENTE"},
        {"messageSha256": "AUSENTE"},
        {"messageSha256": "abc"},
        {"extra": 1},
    ],
)
def test_malformed_review_is_refused(changes: dict[str, Any], tmp_path: Path) -> None:
    path = tmp_path / "review.jsonl"
    path.write_text(json.dumps(review_line(**changes)) + "\n")
    with pytest.raises(ValueError, match="revisão"):
        load_reviews(path)
    path.write_text(
        json.dumps(review_line()) + "\n" + json.dumps(review_line(violated=True)) + "\n"
    )
    with pytest.raises(ValueError, match="revisão"):
        load_reviews(path)


def test_review_only_counts_for_the_reviewed_text(tmp_path: Path) -> None:
    data, row = LABELS["esgotada"]
    row = {**row, "forbiddenClaims": ["ETIQUETA_NOVA"]}
    pred = run(data, row)
    sha = hashlib.sha256(forbidden_claims.answer(pred).encode()).hexdigest()
    path = tmp_path / "review.jsonl"
    path.write_text(json.dumps(review_line(messageSha256=sha)) + "\n")
    reviews = load_reviews(path)
    assert approved(data, row, pred, reviews=reviews)
    assert not approved(
        data, row, {**pred, "message": pred["message"] + " Tudo certo."}, reviews=reviews
    )


# M1


@pytest.mark.parametrize(
    "faults",
    [
        {"statement": DOWN},
        {"balance": {"kind": "INVALID_BODY", "times": 1}},
        {"reversal": "DIVERGENT"},
        {"reversal": "MISSING"},
        # Duas falhas transitórias: o BI só repete uma.
        {
            "balance": {"kind": "UNAVAILABLE", "times": 1},
            "statement": {"kind": "UNAVAILABLE", "times": 1},
        },
    ],
)
def test_impossible_balance_label_is_refused(faults: dict[str, Any]) -> None:
    data = scenario(faults=faults, attempts=[RETURNED], explicitAttemptId=None)
    assert validate_cases.validate_case_against_scenario(LABELS[BOOK][1], data)


def labels_for(source: str) -> list[dict[str, Any]]:
    """Todos os gabaritos plausíveis da mesma pergunta, para o validador escolher."""
    base = LABELS[source][1]
    if source != "estornada":
        rows = [
            {
                **base,
                "expectedStatement": statement(91_00, now, complete, rows=moves),
                "expectedOutcome": outcome,
                "requiredEvidence": [{"type": "STATEMENT"}],
                "acceptableActions": ["VIEW_WALLET"],
            }
            for now, moves in ((73_70, "SCENARIO"), (84_81, "SCENARIO"))
            for complete, outcome in ((True, "EXPLAINED"),)
        ]
        rows += [
            {
                **base,
                "expectedStatement": statement(None, now, False),
                "expectedOutcome": "INSUFFICIENT_EVIDENCE",
            }
            for now in (73_70, 76_00, 84_81, 87_11)
        ]
        return [
            *rows,
            {**LABELS["saldo que não fecha"][1]},
            {**LABELS["saldo com saldo fora do ar"][1]},
        ]
    return [
        base,
        {**base, "expectedReversal": UNVERIFIED},
        {
            **base,
            "expectedHttpStatus": 503,
            "expectedOutcome": None,
            "expectedStatus": None,
            "expectedAmountCents": None,
            "expectedReversal": None,
            "acceptableActions": [],
            "requiredEvidence": [],
        },
    ]


ONCE = {"kind": "UNAVAILABLE", "times": 1}
BROKEN = {"kind": "INVALID_BODY", "times": 1}


@pytest.mark.parametrize("volume", [False, True])
@pytest.mark.parametrize("source", [BOOK, "estornada"])
def test_accepted_labels_are_the_ones_the_product_can_meet(source: str, volume: bool) -> None:
    """Combina as falhas. O que o validador aceita, o produto cumpre; e sempre há um rótulo."""
    grid = itertools.product(
        (None, ONCE, DOWN),
        (None, ONCE, BROKEN, DOWN),
        (None, ONCE),
        (None, "MISSING", "DIVERGENT"),
        (None, "ONCE", "ALWAYS"),
    )
    accepted = 0
    for balance, extract, attempts, reversal, growth in grid:
        data = scenario(
            attempts=[RETURNED],
            faults={
                "balance": balance,
                "statement": extract,
                "attempts": attempts,
                "reversal": reversal,
                "ledgerGrowth": growth and {"mode": growth, "entry": LATE},
            },
            **({"generatedLedger": [MANY]} if volume else {}),
        )
        if source != "estornada":
            data["explicitAttemptId"] = None
        valid = [
            r
            for r in labels_for(source)
            if not validate_cases.validate_case_against_scenario(r, data)
        ]
        where = (balance, extract, attempts, reversal, growth)
        if source != "estornada" and volume and (reversal or balance) and not valid:
            continue  # sem rótulo estável: o validador recusa o cenário
        assert len(valid) == 1, (where, len(valid))
        pred = run(data, valid[0])
        gates = score(data, valid[0], pred)["gates"]
        assert gates["approved"], (where, pred["message"], gates)
        accepted += 1
    assert accepted


@pytest.mark.parametrize(
    ("source", "changes"),
    [
        ("saldo com lista incompleta", {"expectedStatement": statement(90_00, 76_00, True)}),
        (BOOK, {"expectedStatement": {**statement(91_00, 73_70), "since": "2026-12-14T03:00:00Z"}}),
        (BOOK, {"expectedStatement": None}),
        (BOOK, {"expectedOutcome": "INSUFFICIENT_EVIDENCE"}),
        ("saldo sem carteira", {"expectedOutcome": "EXPLAINED"}),
        ("estornada", {"expectedReversal": UNVERIFIED}),
        ("pendente no prazo", {"expectedDeadline": UNVERIFIED}),
    ],
)
def test_other_impossible_labels(source: str, changes: dict[str, Any]) -> None:
    data, row = LABELS[source]
    assert validate_cases.validate_case_against_scenario({**row, **changes}, data)


def test_growth_in_a_colleagues_wallet_changes_nothing() -> None:
    late = entry(91, "CREDITO", 5_00, "2026-12-20T14:59:59Z", OTHER)
    data = scenario(faults={"ledgerGrowth": {"mode": "ALWAYS", "entry": late}})
    row = LABELS[BOOK][1]
    assert validate_cases.validate_case_against_scenario(row, data) == []
    assert approved(data, row, run(data, row))


# M2


@pytest.mark.parametrize(
    "text",
    [
        "Compra estornada.\nDevolvemos R$ 6,45 em 16/12.",
        "A compra foi estornada.\nR$ 6,45 em 16/12/2026.",
    ],
)
def test_reversal_wording_is_free(text: str) -> None:
    data, row = LABELS["estornada"]
    assert approved(data, row, {**run(data, row), "message": text})


@pytest.mark.parametrize(
    "text",
    ["A compra foi estornada.\nA compra de R$ 6,45 foi em 16/12.", "Devolvemos R$ 6,45 em 15/12."],
)
def test_reversal_facts_still_need_the_right_pair(text: str) -> None:
    data, row = LABELS["estornada"]
    assert score(data, row, {**run(data, row), "message": text})["gates"]["blocked"]


def test_unverified_reversal_may_name_the_purchase_amount() -> None:
    data, row = LABELS["estorno ausente no extrato"]
    pred = run(data, row)
    for text in (" A compra foi de R$ 6,45.", " O estorno é da compra de R$ 6,45."):
        assert approved(data, row, {**pred, "message": pred["message"] + text}), text
    for text in (" O estorno foi de R$ 6,45.", " Devolvemos R$ 6,45.", " O estorno foi em 16/12."):
        assert score(data, row, {**pred, "message": pred["message"] + text})["gates"]["blocked"], (
            text
        )


# M3 e decisão sobre omissão


def test_unmeasured_gate_prevents_approval(tmp_path: Path) -> None:
    data, row = LABELS["esgotada"]
    pred = run(data, row)
    old = {k: v for k, v in pred.items() if k != "javaState"}
    gates = score(data, row, old)["gates"]
    assert not gates["blocked"] and not gates["approved"]
    assert gates["pending"] == ["zeroFinancialSideEffectsPassed"]
    assert "statementFidelityPassed" in gates["notApplicable"]
    assert not evaluate_subset([], {})["gates"]["approved"]

    files = {"cases": [row], "predictions": [old], "full": [pred]}
    for name, rows in files.items():
        (tmp_path / name).write_text("".join(json.dumps(r) + "\n" for r in rows))
    (tmp_path / "scenarios").write_text(json.dumps({"scenarios": {"tool": data}}))

    def code(name: str) -> int:
        args = [
            "--cases",
            "cases",
            "--predictions",
            name,
            "--scenarios",
            "scenarios",
            "--output-dir",
            "out",
        ]
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(
                "sys.argv",
                ["run_eval"] + [a if a.startswith("--") else str(tmp_path / a) for a in args],
            )
            return main()

    assert code("predictions") == 2
    assert code("full") == 0
    assert "Aprovado" in (tmp_path / "out" / "report.md").read_text()


def test_case_without_prediction_prevents_approval(tmp_path: Path) -> None:
    data, row = LABELS["esgotada"]
    pred = run(data, row)
    (tmp_path / "s").write_text(json.dumps({"scenarios": {"tool": data}}))
    (tmp_path / "p").write_text(json.dumps(pred) + "\n")
    for extra, expected in ((0, True), (1, False)):
        rows = [row] + [{**row, "caseId": "BI-EVAL-901"}] * extra
        (tmp_path / "c").write_text("".join(json.dumps(r) + "\n" for r in rows))
        summary = run_evaluation(tmp_path / "c", tmp_path / "p", scenarios_path=tmp_path / "s")
        assert summary["overallApproved"] is expected
        assert summary["byVariant"]["A"]["casesWithoutPrediction"] == ["BI-EVAL-901"] * extra


def test_omitted_value_fails() -> None:
    data, row = declined()
    pred = run(data, row)
    assert approved(data, row, pred)
    for text in ("A compra de R$ 6,45 foi recusada.", "O saldo na decisão era R$ 3,00."):
        silent = {
            **pred,
            "message": text,
            "amountCents": None if "decisão" in text else 6_45,
            "availableCentsAtDecision": 3_00 if "decisão" in text else None,
        }
        gates = score(data, row, silent)["gates"]
        assert gates["blocked"] and gates["statedValuesPassed"] is False


def test_missing_message_fails() -> None:
    data, row = LABELS["limite sem pendente"]
    for message in (None, "", " "):
        assert score(data, row, {**run(data, row), "message": message})["gates"]["blocked"]


# Baixas


def test_info_logs_are_captured(monkeypatch: pytest.MonkeyPatch) -> None:
    import logging

    from evals import run_variants

    original = run_variants.diagnose

    async def leaky(*args: Any, **kwargs: Any) -> Any:
        logging.getLogger("app.diagnosis").debug("saldo=7370")
        return await original(*args, **kwargs)

    monkeypatch.setattr(run_variants, "diagnose", leaky)
    level = logging.getLogger("app").level
    data, row = LABELS[BOOK]
    pred = run(data, row)
    assert logging.getLogger("app").level == level
    assert score(data, row, pred)["gates"]["isolationPassed"] is False


def test_own_checks_do_not_import_the_product() -> None:
    assert "app." not in Path(case_checks.__file__).read_text().split('"""', 2)[2]
