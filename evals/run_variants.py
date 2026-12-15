#!/usr/bin/env python3
"""Runner comparativo das variantes A (regras), B (+FTS Postgres) e C (+modelo +FTS) para o MVP.

Gera arquivos de predições JSONL compatíveis com `evals/run_eval.py` (SCHEMA.md),
executando EXATAMENTE as mesmas entradas nas três variantes.

Fixtures: `--scenarios` recebe um objeto JSON indexado por seedScenario.
Cada cenário declara java (ok, unauthorized, forbidden, unavailable) e attempts.
Opcionais: explicitAttempt (label da referência) e modelUnavailable.
Cada tentativa usa os campos camelCase de Decision, com label no lugar de attemptId.
owner aceita self (padrão) ou other. O relógio do caso serve de padrão para
occurredAt/asOf, com ajustes opcionais dayOffset, hourUtc e minuteUtc.
Uma referência explícita pode apontar para label ausente para simular 404.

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
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid5

import psycopg
from pydantic import BaseModel, ConfigDict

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
_DEV_SCENARIOS = Path(__file__).with_name("scenarios-dev.json")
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


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    java: Literal["ok", "unauthorized", "forbidden", "unavailable"]
    attempts: list[dict[str, Any]]
    explicitAttempt: str | None = None
    modelUnavailable: bool = False


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"chave JSON duplicada: {key!r}")
        result[key] = value
    return result


def _load_scenarios(path: Path) -> dict[str, Scenario]:
    payload = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
    if not isinstance(payload, dict):
        raise ValueError("esperado objeto JSON indexado por seedScenario")
    return {key: Scenario.model_validate(value) for key, value in payload.items()}


def _scenario_for_case(case: dict[str, Any], scenarios: dict[str, Scenario]) -> Scenario:
    name = case.get("seedScenario")
    if not isinstance(name, str) or name not in scenarios:
        raise ValueError(f"caso {case.get('caseId')!r}: seedScenario sem definição ({name!r})")
    return scenarios[name]


def _build_java_for_case(
    case: dict[str, Any], scenario: Scenario
) -> tuple[FakeJavaClient, str, UUID | None]:
    ts = _parse_utc(case["timestampUtc"])
    alias = str(case["persona"]["alias"])
    token = f"tok-{alias}"
    other = "other" if alias != "other" else "another"
    fixtures: dict[str, list[Decision]] = {alias: [], other: []}
    labels: set[str] = set()
    for item in scenario.attempts:
        fields = dict(item)
        label = fields.pop("label", None)
        if not isinstance(label, str) or not label or label in labels:
            raise ValueError("label de tentativa vazio, inválido ou repetido")
        labels.add(label)
        owner = fields.pop("owner", "self")
        if owner not in ("self", "other"):
            raise ValueError(f"owner inválido na tentativa {label!r}")
        day_offset = fields.pop("dayOffset", 0)
        hour = fields.pop("hourUtc", ts.hour)
        minute = fields.pop("minuteUtc", ts.minute)
        if any(type(value) is not int for value in (day_offset, hour, minute)):
            raise ValueError(f"deslocamento ou horário inválido na tentativa {label!r}")
        instant = (ts + timedelta(days=day_offset)).replace(hour=hour, minute=minute)
        if "attemptId" in fields:
            raise ValueError("use label para declarar a identidade da tentativa")
        fields.setdefault("eventId", f"evt-{label}")
        fields.setdefault("occurredAt", instant)
        fields.setdefault("asOf", instant)
        decision = Decision.model_validate({"attemptId": _uuid_for(label), **fields})
        fixtures[alias if owner == "self" else other].append(decision)

    attempt_id = None
    if case["input"].get("hasExplicitAttemptRef"):
        if not scenario.explicitAttempt:
            raise ValueError("hasExplicitAttemptRef exige explicitAttempt na fixture")
        attempt_id = _uuid_for(scenario.explicitAttempt)

    client = FakeJavaClient(
        {subject: tuple(attempts) for subject, attempts in fixtures.items()},
        sessions={} if scenario.java == "unauthorized" else {token: alias},
        forbidden=(token,) if scenario.java == "forbidden" else (),
        unavailable=scenario.java == "unavailable",
    )
    return client, token, attempt_id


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
    scenario: Scenario | None = None,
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
    if scenario is None:
        scenario = _scenario_for_case(case, _load_scenarios(_DEV_SCENARIOS))
    java, token, attempt_id = _build_java_for_case(case, scenario)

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
    if variant == "C" and scenario.modelUnavailable:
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
            RulesModelClient() if scenario.modelUnavailable else model_wrapper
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
    ap.add_argument("--scenarios", type=Path, help="JSON de fixtures por seedScenario")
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

    if args.split == "test" and args.scenarios is None:
        ap.error("--split test exige --scenarios com fixtures declaradas")

    cases: list[dict[str, Any]] = []
    with args.cases.open(encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("split") == args.split:
                cases.append(row)

    if not cases:
        ap.error(f"nenhum caso no split {args.split!r}")
    scenario_file = args.scenarios or _DEV_SCENARIOS
    try:
        definitions = _load_scenarios(scenario_file)
        prepared = []
        for case in cases:
            scenario = _scenario_for_case(case, definitions)
            try:
                _build_java_for_case(case, scenario)
            except (ValueError, OverflowError) as exc:
                raise ValueError(
                    f"caso {case['caseId']!r}, seedScenario {case['seedScenario']!r}: {exc}"
                ) from exc
            prepared.append((case, scenario))
    except (OSError, ValueError) as exc:
        ap.error(f"fixtures {scenario_file}: {exc}")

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
                    for case, scenario in prepared:
                        pred = asyncio.run(
                            _run_single_case(
                                case,
                                variant=variant,
                                repo=repo,
                                model_wrapper=model_wrapper if variant == "C" else None,
                                timeout_ms=args.timeout_ms,
                                scenario=scenario,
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
