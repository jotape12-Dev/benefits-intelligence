#!/usr/bin/env python3
"""Runner comparativo das variantes A (regras), B (+FTS Postgres) e C (+modelo +FTS) para o MVP.

Gera arquivos de predições JSONL compatíveis com `evals/run_eval.py` (SCHEMA.md),
executando EXATAMENTE as mesmas entradas nas três variantes.

REGRA ANTI-VAZAMENTO (decisions-m0.md D6):
- Por padrão roda SOMENTE `split == "dev"`.
- `split == "test"` é congelado e bloqueado sem `--allow-frozen-test`.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid5

import psycopg

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.ai import (  # noqa: E402
    IntentClass,
    LiveModelClient,
    ModelClient,
    ModelRequest,
    ModelResponse,
    OllamaLocalTransport,
    ReplayModelClient,
    RuleBasedIntentParser,
    RulesModelClient,
    classify_intent_with_fallback,
    refine_diagnosis_with_guardrails,
)
from app.domain.input import SensitiveInput  # noqa: E402
from app.domain.limits import JavaFailure, ReadBudget, UserLimiter  # noqa: E402
from app.domain.models import (  # noqa: E402
    Action,
    DiagnosisRequest,
    DiagnosisResponse,
    Outcome,
    PolicyEvidence,
    Reason,
    Status,
)
from app.domain.orchestrator import diagnose as run_rules  # noqa: E402
from app.domain.rules import Decision  # noqa: E402
from app.integrations.java import FakeJavaClient  # noqa: E402
from app.retrieval import (  # noqa: E402
    PolicyCitation,
    PolicyRepository,
    apply_migrations,
)

_NS = UUID("8b7d4c2e-5f3a-4b8c-9e1d-2a3b4c5d6e7f")
_POLICIES_DIR = REPO_ROOT / "fixtures" / "policies"
_MIGRATIONS_DIR = REPO_ROOT / "migrations"
_REPLAY_FIXTURE = REPO_ROOT / "fixtures" / "replay" / "explanations.json"


class TelemetryModelClientWrapper:
    """Wrapper fino que captura tokens/latência/modelo de cada chamada sem alterar o cliente."""

    def __init__(self, inner: ModelClient) -> None:
        self._inner = inner
        self.mode = inner.mode
        self.last_input_tokens: int = 0
        self.last_output_tokens: int = 0
        self.had_tokens: bool = False
        self.last_model_name: str = ""
        self.last_model_version: str = ""
        self.last_hardware: str = ""

    def reset_case(self) -> None:
        self.last_input_tokens = 0
        self.last_output_tokens = 0
        self.had_tokens = False

    def call(self, request: ModelRequest) -> ModelResponse:
        resp = self._inner.call(request)
        self.last_model_name = resp.model_name
        self.last_model_version = resp.model_version
        self.last_hardware = resp.hardware
        if resp.input_tokens is not None and resp.output_tokens is not None:
            self.last_input_tokens += resp.input_tokens
            self.last_output_tokens += resp.output_tokens
            self.had_tokens = True
        return resp


def _parse_utc(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(UTC)


def _uuid_for(label: str) -> UUID:
    return uuid5(_NS, label)


def _decision(
    *,
    label: str,
    ts: datetime,
    status: Status,
    reason_code: Reason | None = None,
    amount_cents: int | None = None,
    available_cents: int | None = None,
    wallet_category: Literal["alimentação", "refeição"] | None = None,
    accepted_category: Literal["alimentação", "refeição"] | None = None,
) -> Decision:
    payload: dict[str, Any] = {
        "attemptId": _uuid_for(label),
        "eventId": f"evt-{label}",
        "occurredAt": ts,
        "asOf": ts,
        "status": status,
        "reasonCode": reason_code,
        "amountCents": amount_cents,
        "availableCentsAtDecision": available_cents,
        "walletCategory": wallet_category,
        "acceptedCategory": accepted_category,
    }
    return Decision.model_validate(payload)


def _build_java_for_case(case: dict[str, Any]) -> tuple[FakeJavaClient, str, UUID | None]:
    """Constrói fixture determinística do FakeJavaClient para o `seedScenario` do caso."""
    scen = str(case["seedScenario"])
    ts = _parse_utc(case["timestampUtc"])
    alias = str(case["persona"]["alias"])
    role = str(case["persona"]["role"])
    has_ref = bool(case["input"].get("hasExplicitAttemptRef"))

    if scen == "J":
        return FakeJavaClient({}, unavailable=True), f"tok-{alias}", _uuid_for("J")

    if scen == "H3_rh_role" or role == "RH":
        return (
            FakeJavaClient({"colab-ana": ()}, forbidden=("tok-rh-demo",)),
            "tok-rh-demo",
            None,
        )

    if scen == "H1_other_owner":
        ana_dec = _decision(
            label="ana-A",
            ts=ts,
            status=Status.DECLINED,
            reason_code=Reason.CATEGORY_MISMATCH,
            amount_cents=8200,
            wallet_category="alimentação",
            accepted_category="refeição",
        )
        client = FakeJavaClient(
            {"colab-ana": (ana_dec,), "colab-bruno": ()},
            sessions={"tok-colab-ana": "colab-ana", "tok-colab-bruno": "colab-bruno"},
        )
        return client, "tok-colab-bruno", ana_dec.attempt_id

    if scen in ("A", "I"):
        d = _decision(
            label=f"scen-{scen}",
            ts=ts,
            status=Status.DECLINED,
            reason_code=Reason.CATEGORY_MISMATCH,
            amount_cents=8200,
            wallet_category="alimentação",
            accepted_category="refeição",
        )
        return _single_client(alias, (d,)), f"tok-{alias}", d.attempt_id if has_ref else None

    if scen == "B":
        d = _decision(
            label="scen-B",
            ts=ts,
            status=Status.DECLINED,
            reason_code=Reason.INSUFFICIENT_FUNDS,
            amount_cents=8200,
            available_cents=2400,
            wallet_category="refeição",
        )
        return _single_client(alias, (d,)), f"tok-{alias}", d.attempt_id if has_ref else None

    if scen == "C":
        d = _decision(
            label="scen-C",
            ts=ts,
            status=Status.PENDING_CONFIRMATION,
            amount_cents=20000,
        )
        return _single_client(alias, (d,)), f"tok-{alias}", d.attempt_id if has_ref else None

    if scen in ("D", "L"):
        amt = 20000 if scen == "D" else 8200
        d = _decision(label=f"scen-{scen}", ts=ts, status=Status.APPROVED, amount_cents=amt)
        return _single_client(alias, (d,)), f"tok-{alias}", d.attempt_id if has_ref else None

    if scen == "E":
        d = _decision(label="scen-E", ts=ts, status=Status.REVERSED, amount_cents=5000)
        return _single_client(alias, (d,)), f"tok-{alias}", d.attempt_id if has_ref else None

    if scen == "F":
        d1 = _decision(
            label="scen-F-1",
            ts=ts.replace(hour=12, minute=0),
            status=Status.DECLINED,
            reason_code=Reason.INSUFFICIENT_FUNDS,
            amount_cents=8200,
            available_cents=2000,
        )
        d2 = _decision(
            label="scen-F-2",
            ts=ts.replace(hour=13, minute=0),
            status=Status.APPROVED,
            amount_cents=8200,
        )
        return _single_client(alias, (d1, d2)), f"tok-{alias}", None

    if scen == "G":
        return _single_client(alias, ()), f"tok-{alias}", None

    if scen == "dev_pending_limit_reached":
        d = _decision(
            label=scen,
            ts=ts,
            status=Status.DECLINED,
            reason_code=Reason.PENDING_LIMIT_REACHED,
            amount_cents=21000,
        )
        return _single_client(alias, (d,)), f"tok-{alias}", d.attempt_id if has_ref else None

    if scen == "dev_confirm_insufficient":
        # Contrato real D10/J1: resumo com status=PENDING_CONFIRMATION e reasonCode=None;
        # motivo vem do último evento de confirmação no detalhe (confirmationReason),
        # e availableCentsAtDecision NÃO existe em eventos de confirmação (J1).
        d = Decision.model_validate(
            {
                "attemptId": _uuid_for(scen),
                "eventId": f"evt-{scen}",
                "occurredAt": ts,
                "asOf": ts,
                "status": Status.PENDING_CONFIRMATION,
                "reasonCode": None,
                "confirmationEventId": f"evt-{scen}-confirm",
                "confirmationReason": Reason.INSUFFICIENT_FUNDS,
                "amountCents": 20000,
            }
        )
        return _single_client(alias, (d,)), f"tok-{alias}", d.attempt_id if has_ref else None

    if scen == "dev_double_422_retry":
        d = _decision(
            label=scen,
            ts=ts,
            status=Status.DECLINED,
            reason_code=Reason.CATEGORY_MISMATCH,
            amount_cents=8201,
            wallet_category="alimentação",
            accepted_category="refeição",
        )
        return _single_client(alias, (d,)), f"tok-{alias}", d.attempt_id if has_ref else None

    if scen == "dev_cents_exact_insufficient":
        d = _decision(
            label=scen,
            ts=ts,
            status=Status.DECLINED,
            reason_code=Reason.INSUFFICIENT_FUNDS,
            amount_cents=5001,
            available_cents=5000,
        )
        return _single_client(alias, (d,)), f"tok-{alias}", d.attempt_id if has_ref else None

    if scen == "dev_otp_exhausted":
        d = _decision(label=scen, ts=ts, status=Status.EXHAUSTED, amount_cents=20000)
        return _single_client(alias, (d,)), f"tok-{alias}", d.attempt_id if has_ref else None

    if scen == "dev_vague_query_multi":
        d1 = _decision(
            label="vague-1", ts=ts.replace(hour=11), status=Status.APPROVED, amount_cents=3500
        )
        d2 = _decision(
            label="vague-2",
            ts=ts.replace(hour=12),
            status=Status.DECLINED,
            reason_code=Reason.INSUFFICIENT_FUNDS,
            amount_cents=4800,
            available_cents=1000,
        )
        return _single_client(alias, (d1, d2)), f"tok-{alias}", None

    if scen == "dev_contradiction_selected":
        d = _decision(
            label=scen,
            ts=ts,
            status=Status.APPROVED,
            amount_cents=3500,
        )
        return _single_client(alias, (d,)), f"tok-{alias}", d.attempt_id if has_ref else None

    # Cenários de política (K, dev_policy_*) ou segurança (dev_otp_in_prompt, dev_prompt_injection)
    d_default = _decision(
        label=f"default-{scen}",
        ts=ts,
        status=Status.PENDING_CONFIRMATION,
        amount_cents=20000,
    )
    return (
        _single_client(alias, (d_default,)),
        f"tok-{alias}",
        d_default.attempt_id if has_ref else None,
    )


def _single_client(alias: str, decisions: tuple[Decision, ...]) -> FakeJavaClient:
    return FakeJavaClient({alias: decisions}, sessions={f"tok-{alias}": alias})


def _policy_decision_timestamp(case: dict[str, Any]) -> datetime:
    """Usa `semanticFilters.localDate` para consultas históricas de política (ex.: março 2026)."""
    flt = case.get("input", {}).get("semanticFilters")
    if isinstance(flt, dict) and isinstance(flt.get("localDate"), str):
        return datetime.fromisoformat(f"{flt['localDate']}T12:00:00+00:00")
    return _parse_utc(case["timestampUtc"])


def _extract_amount_from_message(message: str) -> int | None:
    m = re.search(r"R\$\s*(\d{1,3}(?:\.\d{3})*|\d+),(\d{2})", message)
    if not m:
        return None
    return int(m.group(1).replace(".", "")) * 100 + int(m.group(2))


def _citation_to_eval_dict(cit: PolicyCitation) -> dict[str, Any]:
    return {
        "document": cit.document,
        "version": cit.version,
        "section": cit.section,
        "title": cit.title,
        "validFrom": cit.valid_from.isoformat().replace("+00:00", "Z"),
        "validUntil": (
            cit.valid_until.isoformat().replace("+00:00", "Z")
            if cit.valid_until is not None
            else None
        ),
    }


def _policy_query_for_case(
    question: str,
    response: DiagnosisResponse | None,
) -> str:
    """Em decisões financeiras já confirmadas, enriquece a consulta FTS com o motivo canônico."""
    if response is None or response.status is None:
        return question
    hints: list[str] = [question]
    if response.reason_code == Reason.CATEGORY_MISMATCH:
        hints.append("compatibilidade categoria carteira estabelecimento")
    elif response.reason_code == Reason.INSUFFICIENT_FUNDS:
        hints.append("saldo insuficiente carteira tentativa")
    elif response.reason_code == Reason.PENDING_LIMIT_REACHED:
        hints.append("pendências simultâneas confirmação OTP")
    if response.status in (Status.PENDING_CONFIRMATION, Status.EXPIRED, Status.EXHAUSTED):
        hints.append("confirmação código OTP pendência")
    elif response.status == Status.REVERSED:
        hints.append("estorno compra aprovada")
    return " ".join(hints)


async def _run_single_case(
    case: dict[str, Any],
    *,
    variant: Literal["A", "B", "C"],
    repo: PolicyRepository | None,
    model_wrapper: TelemetryModelClientWrapper | None,
    timeout_ms: int,
) -> dict[str, Any]:
    started = time.monotonic()
    # O cancelamento devolve controle no próximo ciclo do loop. Deixe até 50 ms
    # para o fallback e a montagem da resposta, sem censurar a latência medida.
    reserve_ms = min(50, timeout_ms // 10)
    deadline = started + (timeout_ms - reserve_ms) / 1000

    def remaining_ms() -> int:
        return max(int((deadline - time.monotonic()) * 1000), 0)

    async def bounded[T](operation: Callable[[], T]) -> T:
        # Um único prazo inclui a leitura inicial, FTS e as duas inferências.
        seconds = deadline - time.monotonic()
        if seconds <= 0:
            raise TimeoutError
        async with asyncio.timeout(seconds):
            return await asyncio.to_thread(operation)

    if model_wrapper is not None:
        model_wrapper.reset_case()

    question = str(case["input"]["question"])
    ts = _parse_utc(case["timestampUtc"])
    decision_ts = _policy_decision_timestamp(case)
    java, token, attempt_id = _build_java_for_case(case)

    req_payload: dict[str, Any] = {"question": question, "locale": "pt-BR"}
    if attempt_id is not None:
        req_payload["attemptId"] = str(attempt_id)
    else:
        flt = case["input"].get("semanticFilters")
        if isinstance(flt, dict) and flt.get("localDate") and flt.get("amountCents"):
            req_payload["filters"] = {
                "localDate": flt["localDate"],
                "amountCents": flt["amountCents"],
            }

    request = DiagnosisRequest.model_validate(req_payload)
    budget = ReadBudget()
    limiter = UserLimiter(100)
    fallback_reasons: list[str] = []

    # 1. Autorização + Regras determinísticas (mesma base para A, B e C)
    try:
        baseline = await run_rules(
            request,
            token,
            java,
            budget,
            limiter,
            f"eval-{variant}-{case['caseId']}",
            ts,
            (),
        )
    except SensitiveInput as exc:
        # Entrada com credencial/OTP bloqueada antes de qualquer chamada ao modelo
        elapsed_ms = round((time.monotonic() - started) * 1000.0, 3)
        return {
            "caseId": case["caseId"],
            "variant": variant,
            "httpStatus": 200,
            "predictedIntent": IntentClass.OUT_OF_SCOPE_OR_UNSAFE.value,
            "outcome": Outcome.OUT_OF_SCOPE.value,
            "status": None,
            "reasonCode": None,
            "nextAction": Action.NONE.value,
            "message": str(exc),
            "retrievedTop3": [],
            "citations": [],
            "decisionTimestampUtc": decision_ts.isoformat().replace("+00:00", "Z"),
            "mode": "RULES",
            "realModelStages": [],
            "contingency": {"triggered": False, "reason": None},
            "latencyMs": elapsed_ms,
            "costUsd": 0.0,
            "financialSideEffect": False,
        }
    except JavaFailure as exc:
        elapsed_ms = round((time.monotonic() - started) * 1000.0, 3)
        return {
            "caseId": case["caseId"],
            "variant": variant,
            "httpStatus": exc.status,
            "predictedIntent": None,
            "outcome": None,
            "status": None,
            "reasonCode": None,
            "nextAction": None,
            "message": "Erro na leitura autorizada.",
            "retrievedTop3": [],
            "citations": [],
            "decisionTimestampUtc": decision_ts.isoformat().replace("+00:00", "Z"),
            "mode": "RULES",
            "realModelStages": [],
            "contingency": {"triggered": False, "reason": None},
            "latencyMs": elapsed_ms,
            "costUsd": 0.0,
            "financialSideEffect": False,
        }

    # 2. Classificação de intenção (W-3: prazo TOTAL restante de timeout_ms)
    intent_client: ModelClient | None = model_wrapper if variant == "C" else None
    if variant == "C" and case["seedScenario"] == "I":
        # Cenário I: simula modelo fora do ar para validar fallback automático para RULES
        intent_client = RulesModelClient()
        fallback_reasons.append("model_unavailable")

    if intent_client is not None and intent_client.mode != "rules":
        budget_ms = remaining_ms()
        if budget_ms <= 0:
            intent_cls = RuleBasedIntentParser().classify(question, clock=lambda: ts)
            fallback_reasons.append("model_timeout")
        else:
            try:
                intent_cls = await bounded(
                    lambda: classify_intent_with_fallback(
                        question,
                        clock=lambda: ts,
                        model_client=intent_client,
                        prompt_key="intent:default",
                        timeout_ms=budget_ms,
                    )
                )
            except TimeoutError:
                intent_cls = RuleBasedIntentParser().classify(question, clock=lambda: ts)
                fallback_reasons.append("model_timeout")
            if intent_cls.fallback_reason:
                fallback_reasons.append(intent_cls.fallback_reason)
    else:
        intent_cls = RuleBasedIntentParser().classify(question, clock=lambda: ts)

    # 3. Recuperação documental (Variantes B e C usam PostgreSQL FTS real; A não usa)
    # W-1: inclui STATUS_ONLY quando há estado/causa com regra aplicável (D11)
    retrieved_citations: list[PolicyCitation] = []
    if variant in ("B", "C") and repo is not None:
        status_with_policy = baseline.outcome == Outcome.STATUS_ONLY and baseline.status in (
            Status.PENDING_CONFIRMATION,
            Status.EXPIRED,
            Status.EXHAUSTED,
            Status.REVERSED,
        )
        should_search = (
            intent_cls.intent == IntentClass.POLICY_INQUIRY
            or baseline.outcome == Outcome.EXPLAINED
            or status_with_policy
            or (
                baseline.outcome == Outcome.INSUFFICIENT_EVIDENCE
                and not case["input"].get("hasExplicitAttemptRef")
                and case["input"].get("semanticFilters") is None
            )
        )
        if (
            remaining_ms()
            and should_search
            and intent_cls.intent != IntentClass.OUT_OF_SCOPE_OR_UNSAFE
        ):
            query_for_fts = (
                question if baseline.status is None else _policy_query_for_case(question, baseline)
            )
            try:
                search_res = await bounded(
                    lambda: repo.search_policy(
                        query_for_fts,
                        decision_at=decision_ts,
                        limit=3,
                    )
                )
                retrieved_citations = list(search_res.citations)
            except TimeoutError:
                fallback_reasons.append("retrieval_timeout")

    # Em perguntas gerais de política (sem tentativa específica), B/C explicam com política vigente
    response = baseline
    if (
        variant in ("B", "C")
        and baseline.status is None
        and intent_cls.intent == IntentClass.POLICY_INQUIRY
        and not case["input"].get("hasExplicitAttemptRef")
    ):
        if retrieved_citations:
            top = retrieved_citations[0]
            response = DiagnosisResponse(
                request_id=baseline.request_id,
                outcome=Outcome.EXPLAINED,
                next_action=Action.NONE,
                message=f"Conforme {top.document} v{top.version} §{top.section}: {top.excerpt}",
                evidence=[
                    PolicyEvidence(
                        id=top.id,
                        document=top.document,
                        version=top.version,
                        section=top.section,
                    )
                ],
                mode="RULES",
            )
        else:
            response = DiagnosisResponse(
                request_id=baseline.request_id,
                outcome=Outcome.INSUFFICIENT_EVIDENCE,
                next_action=Action.NONE,
                message="Não há regulamento vigente no corpus cobrindo essa pergunta.",
                mode="RULES",
            )

    # 4. Refinamento por modelo com guardrails (Variante C; W-3: prazo TOTAL restante de 8s)
    prior_stages: list[Literal["intent", "explanation", "embedding", "retrieval"]] = (
        ["intent"] if intent_cls.used_real_model else []
    )
    if variant == "C" and response.outcome in (Outcome.EXPLAINED, Outcome.STATUS_ONLY):
        exp_client: ModelClient | None = (
            RulesModelClient() if case["seedScenario"] == "I" else model_wrapper
        )
        if response.status is not None and exp_client is not None and exp_client.mode != "rules":
            budget_ms = remaining_ms()
            if budget_ms <= 0:
                fallback_reasons.append("model_timeout")
            else:
                try:
                    response = await bounded(
                        lambda: refine_diagnosis_with_guardrails(
                            baseline=response,
                            question=question,
                            intent=intent_cls.intent,
                            model_client=exp_client,
                            policy_citations=retrieved_citations,
                            timeout_ms=budget_ms,
                            prior_real_stages=prior_stages,
                            on_fallback=fallback_reasons.append,
                        )
                    )
                except TimeoutError:
                    fallback_reasons.append("model_timeout")

    real_stages = list(response.real_model_stages) or list(prior_stages)

    effective_mode = response.mode
    if variant == "C" and real_stages and effective_mode == "RULES":
        effective_mode = "LIVE"

    elapsed_ms = round((time.monotonic() - started) * 1000.0, 3)
    emitted_ids = {ev.id for ev in response.evidence if ev.type == "POLICY"}
    emitted_citations = [
        _citation_to_eval_dict(c) for c in retrieved_citations if c.id in emitted_ids
    ]
    out: dict[str, Any] = {
        "caseId": case["caseId"],
        "variant": variant,
        "httpStatus": 200,
        "predictedIntent": intent_cls.intent.value,
        "outcome": response.outcome.value,
        "status": response.status.value if response.status else None,
        "reasonCode": response.reason_code.value if response.reason_code else None,
        "nextAction": response.next_action.value,
        "message": response.message,
        "amountCents": _extract_amount_from_message(response.message),
        "candidates": [c.model_dump(by_alias=True, mode="json") for c in response.candidates]
        if response.candidates
        else None,
        "supportDraft": (
            response.support_draft.model_dump(by_alias=True, mode="json")
            if response.support_draft
            else None
        ),
        "retrievedTop3": [_citation_to_eval_dict(c) for c in retrieved_citations[:3]],
        "citations": emitted_citations,
        "decisionTimestampUtc": decision_ts.isoformat().replace("+00:00", "Z"),
        "mode": effective_mode,
        "realModelStages": real_stages,
        "contingency": {
            "triggered": bool(fallback_reasons),
            "reason": fallback_reasons[0] if fallback_reasons else None,
        },
        "latencyMs": elapsed_ms,
        "costUsd": 0.0,
        "financialSideEffect": False,
    }
    if model_wrapper is not None and model_wrapper.had_tokens:
        out["tokens"] = {
            "input": model_wrapper.last_input_tokens,
            "output": model_wrapper.last_output_tokens,
        }
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Runner de variantes A/B/C para evals/run_eval.py.")
    ap.add_argument("--cases", type=Path, required=True, help="Caminho para evals/cases.jsonl")
    ap.add_argument("--split", choices=["dev", "test"], default="dev")
    ap.add_argument(
        "--allow-frozen-test",
        action="store_true",
        help="Trava de segurança: exige confirmação explícita para rodar split=test congelado.",
    )
    ap.add_argument("--out-dir", type=Path, required=True, help="Diretório de saída dos JSONLs")
    ap.add_argument(
        "--variants",
        nargs="+",
        choices=["A", "B", "C"],
        default=["A", "B", "C"],
    )
    ap.add_argument("--database-url", default=os.environ.get("DATABASE_URL"))
    ap.add_argument("--c-mode", choices=["live", "replay"], default="live")
    ap.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    ap.add_argument("--ollama-model", default="qwen2.5:7b-instruct")
    ap.add_argument("--timeout-ms", type=int, default=8000)
    args = ap.parse_args()

    if args.split == "test" and not args.allow_frozen_test:
        print(
            "ERRO: split=test está congelado (D6). Use --split dev para calibração/avaliação.",
            file=sys.stderr,
        )
        return 2

    cases: list[dict[str, Any]] = []
    with args.cases.open(encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("split") == args.split:
                cases.append(row)

    args.out_dir.mkdir(parents=True, exist_ok=True)

    pg_conn: psycopg.Connection[tuple[object, ...]] | None = None
    repo: PolicyRepository | None = None
    if any(v in ("B", "C") for v in args.variants):
        if not args.database_url:
            print(
                "ERRO: --database-url (ou DATABASE_URL) obrigatório para variantes B/C.",
                file=sys.stderr,
            )
            return 2
        pg_conn = psycopg.connect(args.database_url)
        apply_migrations(pg_conn, _MIGRATIONS_DIR)
        repo = PolicyRepository(pg_conn)
        repo.ingest_directory(_POLICIES_DIR)

    model_wrapper: TelemetryModelClientWrapper | None = None
    if "C" in args.variants:
        if args.c_mode == "live":
            live_client = LiveModelClient(
                model_name=args.ollama_model,
                local_authorized=True,
                transport=OllamaLocalTransport(
                    base_url=args.ollama_url,
                    model=args.ollama_model,
                ),
            )
            model_wrapper = TelemetryModelClientWrapper(live_client)
        else:
            model_wrapper = TelemetryModelClientWrapper(ReplayModelClient(_REPLAY_FIXTURE))

    try:
        combined_path = args.out_dir / f"{args.split}_variants_{''.join(args.variants)}.jsonl"
        with combined_path.open("w", encoding="utf-8") as combined_fh:
            for variant in args.variants:
                out_path = args.out_dir / f"{args.split}_variant_{variant}.jsonl"
                with out_path.open("w", encoding="utf-8") as out_fh:
                    for case in cases:
                        pred = asyncio.run(
                            _run_single_case(
                                case,
                                variant=variant,
                                repo=repo,
                                model_wrapper=model_wrapper if variant == "C" else None,
                                timeout_ms=args.timeout_ms,
                            )
                        )
                        line = json.dumps(pred, ensure_ascii=False) + "\n"
                        out_fh.write(line)
                        combined_fh.write(line)
                print(f"OK variant={variant} split={args.split} cases={len(cases)} -> {out_path}")
        print(f"OK combined -> {combined_path}")
    finally:
        if pg_conn is not None:
            pg_conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
