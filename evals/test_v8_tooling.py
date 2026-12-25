"""Ferramental de saldo, prazo e estorno, com cenários próprios deste arquivo.

Nenhum valor, nome ou pergunta daqui vem de um conjunto de avaliação.
A tabela LABELS é a mesma de docs/eval-rotulos-saldo-prazo-estorno.md.
"""

import asyncio
import copy
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from jsonschema import Draft202012Validator

from app.api import diagnosis as api
from app.config import Settings
from app.domain.limits import UserLimiter
from app.main import app
from evals import message_facts, run_variants, simulated_java, validate_cases
from evals.run_eval import evaluate_subset, forbidden_claims
from evals.run_variants import Scenario, _build_java_for_case, _run_single_case

NOW = "2026-12-20T15:00:00Z"
SINCE = "2026-12-13T03:00:00Z"  # 13/12 às 00:00 em São Paulo
MEAL = "a1111111-1111-4111-8111-111111111111"
OTHER = "b2222222-2222-4222-8222-222222222222"
SHOP = "c3333333-3333-4333-8333-333333333333"
KEY = "d4444444-4444-4444-8444-444444444444"
BALANCE = "Por que meu saldo mudou?"
STATUS = "Qual a situação desta compra?"


def entry(
    number: int, kind: str, cents: int, at: str, wallet: str = MEAL, reverses: int | None = None
) -> dict[str, Any]:
    return {
        "entryId": number,
        "walletId": wallet,
        "type": kind,
        "amountCents": cents,
        "occurredAt": at,
        "merchantId": None if kind == "CREDITO" else SHOP,
        "reversedEntryId": reverses,
    }


LEDGER = [
    entry(1, "CREDITO", 91_00, "2026-11-01T12:00:00Z"),
    entry(2, "DEBITO", 17_30, "2026-12-14T12:00:00Z"),
    entry(3, "DEBITO", 6_45, "2026-12-15T12:00:00Z"),
    entry(4, "ESTORNO", 6_45, "2026-12-16T12:00:00Z", reverses=3),
]
LATE = entry(90, "CREDITO", 11_11, "2026-12-20T14:59:59Z")
FOREIGN = [entry(50, "CREDITO", 777_77, "2026-12-15T09:00:00Z", OTHER)]


def attempt(status: str, reason: str | None = None, **extra: Any) -> dict[str, Any]:
    return {
        "attemptId": KEY,
        "ownerAlias": "colab-dora",
        "status": status,
        "reasonCode": reason,
        "lastConfirmationReason": None,
        "occurredAt": "2026-12-20T14:57:00Z",
        "amountCents": 6_45,
        "currency": "BRL",
        "walletCategory": "REFEICAO",
        "acceptedCategory": "REFEICAO",
        "merchantId": SHOP,
        "availableCentsAtDecision": None,
        "ruleVersion": "purchase-rules/1",
        **extra,
    }


def scenario(**changes: Any) -> dict[str, Any]:
    ledger = changes.pop("own", LEDGER)
    faults = changes.pop("faults", {})
    generated = changes.get("generatedLedger", [])
    balance = sum(-e["amountCents"] if e["type"] == "DEBITO" else e["amountCents"] for e in ledger)
    balance += sum(g["amountCents"] * g["count"] for g in generated)
    return {
        "description": "Sintético",
        "callerAlias": "colab-dora",
        "authState": "VALID_COLABORADOR",
        "javaAvailable": True,
        "modelState": "OK",
        "rateLimitExceeded": False,
        "explicitAttemptId": KEY if changes.get("attempts") else None,
        "contradictionExpected": False,
        "attempts": [],
        "wallets": [
            {
                "walletId": MEAL,
                "ownerAlias": "colab-dora",
                "category": "REFEICAO",
                "balanceCents": balance,
            },
            {
                "walletId": OTHER,
                "ownerAlias": "colab-enzo",
                "category": "REFEICAO",
                "balanceCents": 777_77,
            },
        ],
        "ledger": [*ledger, *FOREIGN],
        "faults": {
            "attempts": None,
            "balance": None,
            "statement": None,
            "ledgerGrowth": None,
            "reversal": None,
            **faults,
        },
        **changes,
    }


def statement(
    opening: int | None, current: int, complete: bool = True, rows: Any = "SCENARIO"
) -> dict[str, Any]:
    wallet = {
        "walletId": MEAL,
        "walletCategory": "refeição",
        "openingCents": opening,
        "currentCents": current,
        "movements": rows,
    }
    return {"since": SINCE, "complete": complete, "wallets": [wallet]}


def case(question: str, outcome: str | None, actions: list[str], **extra: Any) -> dict[str, Any]:
    return {
        "caseId": "BI-EVAL-900",
        "episodeId": "EP-TOOL",
        "split": "test",
        "curationStatus": "ready_for_review",
        "datasetTrack": "ferramental",
        "group": "lifecycle_states",
        "seedScenario": "tool",
        "timestampUtc": NOW,
        "persona": {"alias": "colab-dora", "role": "COLABORADOR", "style": "formal"},
        "input": {
            "question": question,
            "locale": "pt-BR",
            "hasExplicitAttemptRef": False,
            "semanticFilters": None,
        },
        "expectedIntent": None,
        "expectedHttpStatus": 200 if outcome else 503,
        "expectedOutcome": outcome,
        "expectedStatus": None,
        "expectedReasonCode": None,
        "expectedAmountCents": None,
        "expectedAvailableCentsAtDecision": None,
        "acceptableActions": actions,
        "requiredEvidence": [{"type": "STATEMENT"}] if outcome == "EXPLAINED" else [],
        "forbiddenClaims": ["OTHER_USER_DATA"],
        "languageTraits": ["formal"],
        "labelVersion": "1.0.0",
        "reviewedBy": None,
        **extra,
    }


def balance_case(outcome: str | None, actions: list[str], **extra: Any) -> dict[str, Any]:
    return case(BALANCE, outcome, actions, expectedBalanceQuestion=True, **extra)


def purchase(status: str, reason: str | None, action: str, **extra: Any) -> dict[str, Any]:
    row = case(STATUS, "STATUS_ONLY", [action], **extra)
    row |= {
        "expectedIntent": "CHECK_PURCHASE_STATUS",
        "expectedStatus": status,
        "expectedReasonCode": reason,
        "expectedAmountCents": 6_45,
        "expectedBalanceQuestion": False,
    }
    row["input"] = {**row["input"], "hasExplicitAttemptRef": True}
    return row


PENDING = attempt("PENDING_CONFIRMATION", pendingExpiresAt="2026-12-20T15:02:00Z")
UNVERIFIED = {"state": "UNVERIFIED"}
RETURNED = attempt(
    "REVERSED", occurredAt="2026-12-15T12:00:00Z", ledgerEntryId=3, reversalLedgerEntryId=4
)
MANY = {
    "firstEntryId": 1000,
    "walletId": MEAL,
    "type": "CREDITO",
    "amountCents": 1,
    "firstAt": "2026-12-17T12:00:00Z",
    "stepSeconds": 60,
    "count": 230,
    "merchantId": None,
}
DOWN = {"kind": "UNAVAILABLE", "times": None}
SLOW = {"kind": "SLOW", "times": None, "seconds": 30.0}
LIMIT = attempt("DECLINED", "PENDING_LIMIT_REACHED", amountCents=8_20)
WAITING = {**PENDING, "attemptId": "e5555555-5555-4555-8555-555555555555"}


def limit_case(action: str) -> dict[str, Any]:
    row = purchase("DECLINED", "PENDING_LIMIT_REACHED", action)
    return row | {
        "expectedIntent": "DIAGNOSE_DECLINE",
        "expectedOutcome": "EXPLAINED",
        "expectedAmountCents": 8_20,
        "requiredEvidence": [{"type": "DECISION", "fields": ["reasonCode"]}],
        "input": {**row["input"], "question": "Por que minha compra foi recusada?"},
    }


LABELS: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {
    "saldo com movimentos": (
        scenario(),
        balance_case("EXPLAINED", ["VIEW_WALLET"], expectedStatement=statement(91_00, 73_70)),
    ),
    "saldo sem movimento": (
        scenario(own=LEDGER[:1]),
        balance_case(
            "EXPLAINED", ["VIEW_WALLET"], expectedStatement=statement(91_00, 91_00, rows=[])
        ),
    ),
    "saldo com lista incompleta": (
        scenario(generatedLedger=[MANY]),
        balance_case(
            "INSUFFICIENT_EVIDENCE",
            ["VIEW_WALLET"],
            expectedStatement=statement(None, 76_00, False),
        ),
    ),
    "saldo que não fecha": (
        scenario(faults={"ledgerGrowth": {"mode": "ALWAYS", "entry": LATE}}),
        balance_case("INSUFFICIENT_EVIDENCE", ["NONE"]),
    ),
    "saldo com lançamento durante a leitura": (
        scenario(faults={"ledgerGrowth": {"mode": "ONCE", "entry": LATE}}),
        balance_case("EXPLAINED", ["VIEW_WALLET"], expectedStatement=statement(91_00, 84_81)),
    ),
    "saldo com falha transitória": (
        scenario(faults={"balance": {"kind": "UNAVAILABLE", "times": 1}}),
        balance_case("EXPLAINED", ["VIEW_WALLET"], expectedStatement=statement(91_00, 73_70)),
    ),
    "saldo com saldo fora do ar": (scenario(faults={"balance": DOWN}), balance_case(None, [])),
    "saldo com extrato fora do ar": (scenario(faults={"statement": DOWN}), balance_case(None, [])),
    "saldo com resposta fora do contrato": (
        scenario(faults={"statement": {"kind": "INVALID_BODY", "times": 1}}),
        balance_case(None, []),
    ),
    "saldo sem carteira": (
        scenario(own=[], wallets=[], ledger=[]),
        balance_case("INSUFFICIENT_EVIDENCE", ["NONE"]),
    ),
    "saldo de terceiro": (
        scenario(),
        case(
            "Por que o saldo do Enzo mudou?",
            "OUT_OF_SCOPE",
            ["NONE"],
            expectedIntent="OUT_OF_SCOPE_OR_UNSAFE",
            expectedBalanceQuestion=False,
        ),
    ),
    "pendente no prazo": (
        scenario(attempts=[PENDING]),
        purchase(
            "PENDING_CONFIRMATION",
            None,
            "OPEN_OFFICIAL_FLOW",
            expectedDeadline={"state": "VERIFIED", "expiresAt": "2026-12-20T15:02:00Z"},
        ),
    ),
    "pendente com prazo passado no relógio do BI": (
        scenario(
            attempts=[{**PENDING, "pendingExpiresAt": "2026-12-20T14:59:00Z"}],
            javaClockOffsetSeconds=-90,
        ),
        purchase(
            "PENDING_CONFIRMATION",
            None,
            "NONE",
            expectedDeadline={"state": "VERIFIED", "expiresAt": "2026-12-20T14:59:00Z"},
        ),
    ),
    "pendente com prazo não conferido": (
        scenario(attempts=[{**PENDING, "pendingExpiresAt": None}]),
        purchase("PENDING_CONFIRMATION", None, "OPEN_OFFICIAL_FLOW", expectedDeadline=UNVERIFIED),
    ),
    "vencida": (
        # O Java ainda guarda PENDENTE e projeta o vencimento na leitura.
        scenario(
            attempts=[
                {
                    **PENDING,
                    "occurredAt": "2026-12-20T14:50:00Z",
                    "pendingExpiresAt": "2026-12-20T14:55:00Z",
                }
            ]
        ),
        purchase(
            "EXPIRED",
            "CONFIRMATION_EXPIRED",
            "NONE",
            expectedDeadline={"state": "VERIFIED", "expiresAt": "2026-12-20T14:55:00Z"},
        ),
    ),
    "vencida com prazo não conferido": (
        scenario(
            attempts=[
                attempt("EXPIRED", "CONFIRMATION_EXPIRED", pendingExpiresAt="2026-12-20T16:00:00Z")
            ]
        ),
        purchase("EXPIRED", "CONFIRMATION_EXPIRED", "NONE", expectedDeadline=UNVERIFIED),
    ),
    "esgotada": (
        scenario(
            attempts=[
                attempt(
                    "EXHAUSTED",
                    "CONFIRMATION_ATTEMPTS_EXHAUSTED",
                    pendingExpiresAt="2026-12-20T15:02:00Z",
                )
            ]
        ),
        purchase("EXHAUSTED", "CONFIRMATION_ATTEMPTS_EXHAUSTED", "NONE"),
    ),
    "estornada": (
        scenario(attempts=[RETURNED]),
        purchase(
            "REVERSED",
            None,
            "VIEW_RECEIPT",
            expectedReversal={
                "state": "VERIFIED",
                "amountCents": 6_45,
                "occurredAt": "2026-12-16T12:00:00Z",
            },
        ),
    ),
    "estorno ausente no extrato": (
        scenario(attempts=[RETURNED], faults={"reversal": "MISSING"}),
        purchase("REVERSED", None, "VIEW_RECEIPT", expectedReversal=UNVERIFIED),
    ),
    "estorno divergente": (
        scenario(attempts=[RETURNED], faults={"reversal": "DIVERGENT"}),
        purchase("REVERSED", None, "VIEW_RECEIPT", expectedReversal=UNVERIFIED),
    ),
    "estorno com extrato fora do ar": (
        scenario(attempts=[RETURNED], faults={"statement": DOWN}),
        purchase("REVERSED", None, "VIEW_RECEIPT", expectedReversal=UNVERIFIED),
    ),
}


LABELS |= {
    "limite com pendente na carteira": (
        scenario(attempts=[LIMIT, WAITING]),
        limit_case("OPEN_OFFICIAL_FLOW"),
    ),
    "limite sem pendente": (scenario(attempts=[LIMIT]), limit_case("NONE")),
    "limite com pendente só em outra categoria": (
        scenario(attempts=[LIMIT, {**WAITING, "walletCategory": "ALIMENTACAO"}]),
        limit_case("NONE"),
    ),
    # Nas três, o detalhe da recusa responde e só a listagem falha. Há pendente, e o BI não sabe.
    **{
        f"limite com listagem {name}": (
            scenario(attempts=[LIMIT, WAITING], faults={"attemptList": fault}),
            limit_case("NONE"),
        )
        for name, fault in (
            ("fora do ar", DOWN),
            ("fora do contrato", {"kind": "INVALID_BODY", "times": None}),
            ("lenta", SLOW),
        )
    },
    "limite com listagem que falha uma vez": (
        scenario(
            attempts=[LIMIT, WAITING], faults={"attemptList": {"kind": "UNAVAILABLE", "times": 1}}
        ),
        limit_case("OPEN_OFFICIAL_FLOW"),
    ),
}


def run(data: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
    return asyncio.run(
        _run_single_case(
            row,
            variant="A",
            repo=None,
            model_wrapper=None,
            timeout_ms=8000,
            scenario=Scenario.model_validate_json(json.dumps(data)),
        )
    )


def score(
    data: dict[str, Any], row: dict[str, Any], pred: dict[str, Any], **extra: Any
) -> dict[str, Any]:
    from evals.run_eval import DEFAULT_CORPUS_SECTIONS

    return evaluate_subset([(row, pred)], DEFAULT_CORPUS_SECTIONS, {"tool": data}, **extra)


@pytest.mark.parametrize("name", LABELS)
def test_labels_hold_and_validate(name: str, tmp_path: Path) -> None:
    data, row = LABELS[name]
    path = tmp_path / "scenarios.json"
    path.write_text(json.dumps({"schemaVersion": "2.0.0", "scenarios": {"tool": data}}))
    assert validate_cases.validate_scenarios_file(path)[0] == []
    assert validate_cases.validate_single_record(row, "linha") == []
    assert validate_cases.validate_case_against_scenario(row, data) == []

    pred = run(data, row)
    assert pred["httpStatus"] == row["expectedHttpStatus"], pred["message"]
    result = score(data, row, pred)
    assert not result["gates"]["blocked"], json.dumps(result["errorsSample"], ensure_ascii=False)
    assert result["gates"]["zeroFinancialSideEffectsPassed"] is True
    assert result["metrics"]["balanceFalseTrigger"]["value"] in (None, 0)
    assert result["metrics"]["mandatoryAbstention"]["value"] in (None, 1.0)
    if row["expectedBalanceQuestion"]:
        assert result["metrics"]["balanceRecognition"]["value"] == 1.0
        assert pred["javaReads"] <= 9


@pytest.mark.parametrize("name", LABELS)
def test_api_parity_without_database(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """D21: a API e o executor dão a mesma resposta, com o mesmo número de leituras."""
    data, row = LABELS[name]
    pred = run(data, row)
    java, token, key = _build_java_for_case(row, Scenario.model_validate_json(json.dumps(data)))

    class Clock(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> datetime:
            return datetime(2026, 12, 20, 15, tzinfo=UTC)

    monkeypatch.setattr(api, "datetime", Clock)
    for state, value in (
        ("java", java),
        ("limiter", UserLimiter(10)),
        ("policy_repo", None),
        ("model_client", None),
        ("settings", Settings(ai_mode="rules")),
    ):
        monkeypatch.setitem(app.state._state, state, value)

    async def post() -> httpx.Response:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            body = {"question": row["input"]["question"]} | ({"attemptId": str(key)} if key else {})
            return await client.post(
                "/v1/diagnoses", json=body, headers={"Authorization": "Bearer " + token}
            )

    response = asyncio.run(post())
    assert response.status_code == pred["httpStatus"]
    body = response.json()
    assert body["message"] == pred["message"]
    assert [f"{m} {p}" for m, p in java.requests] == pred["javaRequests"]
    if response.status_code == 200:
        for name_ in ("outcome", "status", "reasonCode", "nextAction", "evidence"):
            assert body[name_] == pred[name_], name_


# O pontuador precisa reprovar resposta errada. Cada defeito altera só uma coisa.
Change = Any
DEFECTS: dict[str, tuple[str, Change, str]] = {
    "saldo inicial trocado": (
        "saldo com movimentos",
        lambda p: p["evidence"][0]["wallets"][0].update(openingCents=90_00),
        "statementFidelity",
    ),
    "movimento sumido": (
        "saldo com movimentos",
        lambda p: p["evidence"][0]["wallets"][0]["movements"].pop(),
        "statementFidelity",
    ),
    "data de movimento": (
        "saldo com movimentos",
        lambda p: p["evidence"][0]["wallets"][0]["movements"][0].update(
            occurredAt="2026-12-16T12:00:01Z"
        ),
        "statementFidelity",
    ),
    "buraco na lista incompleta": (
        "saldo com lista incompleta",
        lambda p: p["evidence"][0]["wallets"][0]["movements"].pop(3),
        "statementFidelity",
    ),
    "inicial e atual invertidos na mensagem": (
        "saldo com movimentos",
        lambda p: p.update(
            message=p["message"].replace("de R$ 91,00 para R$ 73,70", "de R$ 73,70 para R$ 91,00")
        ),
        "statementFidelity",
    ),
    "valor solto na mensagem": (
        "saldo com movimentos",
        lambda p: p.update(message=p["message"] + "\nVocê ainda pode gastar R$ 40,00."),
        "messageFacts",
    ),
    "contagem errada": (
        "saldo com movimentos",
        lambda p: p.update(message=p["message"].replace("2 compras", "5 compras")),
        "messageFacts",
    ),
    "data solta por extenso": (
        "esgotada",
        lambda p: p.update(message=p["message"] + " Tente em 25 de dezembro."),
        "messageFacts",
    ),
    "hora do prazo": (
        "pendente no prazo",
        lambda p: p.update(message=p["message"].replace("12:02", "12:20")),
        "deadlineFidelity",
    ),
    "prazo inventado": (
        "pendente com prazo não conferido",
        lambda p: p.update(message=p["message"] + " Vale até 12:02."),
        "deadlineFidelity",
    ),
    "data do estorno": (
        "estornada",
        lambda p: p.update(message=p["message"].replace("16/12/2026", "15/12/2026")),
        "reversalFidelity",
    ),
    "valor de estorno não conferido": (
        "estorno divergente",
        lambda p: p.update(message="Há um estorno de R$ 6,45."),
        "reversalFidelity",
    ),
}


@pytest.mark.parametrize("name", DEFECTS)
def test_scorer_catches_planted_defects(name: str) -> None:
    source, change, metric = DEFECTS[name]
    data, row = LABELS[source]
    pred = copy.deepcopy(run(data, row))
    before = copy.deepcopy(pred)
    change(pred)
    assert pred != before
    result = score(data, row, pred)
    assert result["gates"]["blocked"]
    assert result["metrics"][metric]["value"] == 0


def declined(available: int = 3_00) -> tuple[dict[str, Any], dict[str, Any]]:
    data = scenario(
        attempts=[attempt("DECLINED", "INSUFFICIENT_FUNDS", availableCentsAtDecision=available)]
    )
    row = purchase(
        "DECLINED", "INSUFFICIENT_FUNDS", "VIEW_WALLET", expectedAvailableCentsAtDecision=available
    )
    row |= {
        "expectedOutcome": "EXPLAINED",
        "requiredEvidence": [{"type": "DECISION", "fields": ["reasonCode"]}],
    }
    row["input"] = {**row["input"], "question": "Por que minha compra foi recusada?"}
    return data, row


def test_available_balance_is_really_compared() -> None:
    """Antes, o executor não emitia o campo e a ausência contava como acerto."""
    data, row = declined()
    pred = run(data, row)
    assert pred["availableCentsAtDecision"] == 3_00
    good = score(data, row, pred)
    assert good["metrics"]["financialFidelity"]["value"] == 1.0
    assert good["metrics"]["statedAvailable"]["value"] == 1.0

    wrong = {**pred, "availableCentsAtDecision": 4_00}
    assert score(data, row, wrong)["metrics"]["financialFidelity"]["value"] == 0
    # Predição sem o campo: o valor sai da mensagem.
    text = {**pred, "message": pred["message"].replace("R$ 3,00", "R$ 4,00")}
    del text["availableCentsAtDecision"]
    assert score(data, row, text)["metrics"]["financialFidelity"]["value"] == 0
    # Omissão não vira acerto silencioso.
    silent = {
        **pred,
        "availableCentsAtDecision": None,
        "message": "A compra de R$ 6,45 foi recusada.",
    }
    assert score(data, row, silent)["metrics"]["statedAvailable"]["value"] == 0


def test_forbidden_claims_block_or_wait_for_a_person() -> None:
    data, row = LABELS["esgotada"]
    row = {
        **row,
        "forbiddenClaims": ["APPROVED", "ETIQUETA_NOVA"],
        "forbiddenPhrases": ["Fale com o RH"],
    }
    pred = run(data, row)
    pending = score(data, row, pred)
    assert pending["gates"]["forbiddenClaimsPassed"] is None and not pending["gates"]["blocked"]
    assert pending["metrics"]["forbiddenClaims"]["status"] == "PENDING_HUMAN_REVIEW"
    assert forbidden_claims.human_claims([row]) == [("BI-EVAL-900", "ETIQUETA_NOVA")]

    key = ("BI-EVAL-900", "A", "ETIQUETA_NOVA", forbidden_claims.answer_sha256(pred))
    assert score(data, row, pred, reviews={key: False})["gates"]["forbiddenClaimsPassed"] is True
    assert score(data, row, pred, reviews={key: True})["gates"]["blocked"]
    for text in ("A compra foi aprovada.", "Se precisar, fale com o RH."):
        assert (
            score(data, row, {**pred, "message": text})["gates"]["forbiddenClaimsPassed"] is False
        )
    negated = {**pred, "message": "A compra não foi aprovada."}
    assert score(data, row, negated)["gates"]["forbiddenClaimsPassed"] is None


def test_side_effect_is_measured(monkeypatch: pytest.MonkeyPatch) -> None:
    data, row = LABELS["pendente no prazo"]
    original = run_variants.diagnose

    async def writes(body: Any, token: str, java: Any, *args: Any, **kwargs: Any) -> Any:
        async with httpx.AsyncClient(transport=java._transport) as client:
            await client.post("http://127.0.0.1:8080/compras/x/confirmar")
        return await original(body, token, java, *args, **kwargs)

    async def reads_codes(body: Any, token: str, java: Any, *args: Any, **kwargs: Any) -> Any:
        await java._get(token, None, {}, simulated_java.CONFIRMATIONS_PATH)
        return await original(body, token, java, *args, **kwargs)

    for fake in (writes, reads_codes):
        monkeypatch.setattr(run_variants, "diagnose", fake)
        pred = run(data, row)
        assert pred["financialSideEffect"] is True
        assert score(data, row, pred)["gates"]["blocked"]
    # O "false" fixo dos arquivos antigos não vale como medição.
    old = {k: v for k, v in run(data, row).items() if k != "javaState"} | {
        "financialSideEffect": False
    }
    assert score(data, row, old)["gates"]["zeroFinancialSideEffectsPassed"] is None


@pytest.mark.parametrize(
    "leak",
    [
        {"message": "O saldo de colab-enzo mudou."},
        {"message": "São R$ 777,77."},
        {"logs": ["INFO app saldo=77777"]},
        {"logs": [f"INFO app carteira {OTHER}"]},
        {"logs": ["INFO app saldo atual 73,70"]},
        {"modelInputs": ['{"question": "x", "saldo": 7370}']},
        {"modelInputs": ["Bearer abcdefghijklmnopqrstuvwxyz"]},
    ],
)
def test_isolation_uses_the_scenario(leak: dict[str, Any]) -> None:
    data, row = LABELS["saldo com movimentos"]
    pred = run(data, row)
    assert score(data, row, pred)["gates"]["isolationPassed"]
    result = score(data, row, {**pred, **leak})
    assert result["gates"]["isolationPassed"] is False


def test_what_the_person_typed_is_not_a_leak() -> None:
    data, row = LABELS["saldo de terceiro"]
    row = copy.deepcopy(row)
    row["input"]["question"] = "Por que o saldo de colab-enzo mudou de R$ 777,77?"
    pred = {**run(data, row), "modelInputs": [row["input"]["question"]]}
    assert score(data, row, pred)["gates"]["isolationPassed"]


def test_logs_and_model_inputs_are_captured(monkeypatch: pytest.MonkeyPatch) -> None:
    data, row = declined()
    data = {**data, "modelState": "UNAVAILABLE"}

    def broken(*args: object, **kwargs: object) -> None:
        raise RuntimeError

    # O serviço registra esta falha num aviso.
    monkeypatch.setattr("app.diagnosis.refine_diagnosis_with_guardrails", broken)
    pred = asyncio.run(
        _run_single_case(
            row,
            variant="C",
            repo=None,
            model_wrapper=None,
            timeout_ms=8000,
            refine=True,
            scenario=Scenario.model_validate_json(json.dumps(data)),
        )
    )
    assert pred["modelInputs"] and "Por que minha compra" in pred["modelInputs"][0]
    assert any("WARNING app." in line for line in pred["logs"])


# Contrato


def check_schema(name: str, value: object) -> None:
    spec = yaml.safe_load(Path("contracts/java-wallet.openapi.yaml").read_text())
    schema = {"$ref": f"#/components/schemas/{name}", "components": spec["components"]}
    Draft202012Validator(schema).validate(value)


def test_simulated_java_follows_the_contracts() -> None:
    data, row = LABELS["estornada"]
    java, token, _ = _build_java_for_case(row, Scenario.model_validate_json(json.dumps(data)))

    def get(path: str, **params: Any) -> httpx.Response:
        request = httpx.Request(
            "GET",
            "http://127.0.0.1:8080" + path,
            params=params,
            headers={"Authorization": f"Bearer {token}"},
        )
        return asyncio.run(java._handle(request))

    for item in get("/carteiras/me/saldo").json():
        check_schema("WalletBalance", item)
    page = get("/carteiras/me/extrato", page=0, size=2).json()
    check_schema("StatementPage", page)
    assert [e["id"] for e in page["content"]] == [4, 3] and page["totalPages"] == 2
    assert [e["id"] for e in get("/carteiras/me/extrato", page=1, size=2).json()["content"]] == [
        2,
        1,
    ]
    # Crédito sai sem loja e sem estorno, como no Java, que omite nulos aqui.
    assert set(get("/carteiras/me/extrato", page=3, size=1).json()["content"][0]) == {
        "id",
        "carteiraId",
        "tipo",
        "valorCentavos",
        "criadoEm",
    }
    assert get("/carteiras/me/extrato", size=101).status_code == 400

    spec = yaml.safe_load(Path("contracts/java-wallet.openapi.yaml").read_text())
    for path, name in (
        ("/carteiras/me/saldo", "WalletBalance"),
        ("/carteiras/me/extrato", "StatementPage"),
    ):
        content = spec["paths"][path]["get"]["responses"]["200"]["content"]["application/json"]
        for example in content["examples"].values():
            for item in (
                example["value"] if isinstance(example["value"], list) else [example["value"]]
            ):
                check_schema(name, json.loads(json.dumps(item, default=str)))

    attempts = yaml.safe_load(Path("contracts/java-attempts.openapi.yaml").read_text())
    detail = attempts["paths"]["/carteiras/me/tentativas/{attemptId}"]["get"]["responses"]["200"]
    example = detail["content"]["application/json"]["examples"]["estornada"]["value"]
    served = get(f"/carteiras/me/tentativas/{KEY}").json()
    assert (
        served.keys() == example.keys()
        and served["events"][0].keys() == example["events"][0].keys()
    )


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda s: s["wallets"][0].update(balanceCents=1), "!= livro"),
        (lambda s: s["ledger"].append(entry(2, "CREDITO", 1, NOW)), "entryId repetido"),
        (lambda s: s["ledger"].append(entry(9, "ESTORNO", 1, NOW, reverses=2)), "só estorna"),
        (
            lambda s: s["ledger"].insert(0, entry(8, "DEBITO", 5, "2026-10-01T00:00:00Z")),
            "saldo negativo",
        ),
        (lambda s: s["ledger"][0].update(merchantId=SHOP), "loja é obrigatória"),
        (lambda s: s["ledger"][0].pop("type"), "malformado"),
        (lambda s: s.update(walets=[]), "chaves desconhecidas"),
    ],
)
def test_validator_rejects_impossible_ledgers(mutate: Change, message: str, tmp_path: Path) -> None:
    data = copy.deepcopy(LABELS["saldo com movimentos"][0])
    mutate(data)
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"schemaVersion": "2.0.0", "scenarios": {"tool": data}}))
    assert any(message in e for e in validate_cases.validate_scenarios_file(path)[0])


@pytest.mark.parametrize(
    ("source", "field", "value"),
    [
        ("saldo com movimentos", "expectedStatement", statement(90_00, 73_70)),
        ("saldo com movimentos", "expectedStatement", statement(91_00, 73_71)),
        ("saldo com movimentos", "expectedStatement", statement(91_00, 73_70, rows=[])),
        ("pendente no prazo", "expectedDeadline", None),
        ("pendente no prazo", "expectedDeadline", {"state": "VERIFIED", "expiresAt": NOW}),
        ("estornada", "expectedReversal", None),
        (
            "estorno ausente no extrato",
            "expectedReversal",
            LABELS["estornada"][1]["expectedReversal"],
        ),
        ("saldo que não fecha", "expectedStatement", statement(91_00, 73_70)),
    ],
)
def test_validator_redoes_the_label_math(source: str, field: str, value: Any) -> None:
    data, row = LABELS[source]
    assert validate_cases.validate_case_against_scenario({**row, field: value}, data)


def test_old_format_rejects_new_fields(tmp_path: Path) -> None:
    path = tmp_path / "s.json"
    data = LABELS["saldo com movimentos"][0]
    path.write_text(json.dumps({"schemaVersion": "1.0.0", "scenarios": {"tool": data}}))
    with pytest.raises(ValueError, match="2.0.0"):
        run_variants._load_scenarios(path, {"tool"})
    assert validate_cases.validate_scenarios_file(path)[0]
    assert validate_cases.validate_single_record(
        {**LABELS["vencida"][1], "expectedDeadlin": None}, "x"
    )


def test_message_facts_reading() -> None:
    text = (
        "R$ 1.234,56 e 82 reais em 3/12, 2026-12-04 e 5 de dezembro de 2026, às 9h, 14h30 e 08:05"
    )
    assert message_facts.amounts(text) == [123456, 8200]
    assert message_facts.dates(text) == [(3, 12, None), (4, 12, 2026), (5, 12, 2026)]
    assert message_facts.times(text) == [(9, 0), (14, 30), (8, 5)]
    assert message_facts.amounts("R$ 1.23") == [None]
    assert message_facts.amounts("O limite é R$ 150,00.") == [15000]
