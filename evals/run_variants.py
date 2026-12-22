#!/usr/bin/env python3
"""Runner comparativo das variantes A (regras), B (+FTS Postgres) e C (+modelo +FTS) para o MVP.

Gera arquivos de predições JSONL compatíveis com `evals/run_eval.py` (SCHEMA.md),
executando EXATAMENTE as mesmas entradas nas três variantes.

Fixtures: evals/scenarios.json (SCHEMA.md §7). Validação antes de qualquer execução.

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
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

import psycopg
from pydantic import AnyHttpUrl, AwareDatetime, BaseModel, ConfigDict, Field

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.ai import (  # noqa: E402
    ModelClient,
    ModelRequest,
    ModelResponse,
    ModelUnavailableError,
    build_model_client,
)
from app.config import Settings  # noqa: E402
from app.diagnosis import (  # noqa: E402
    MESSAGES,
    InvalidPolicyDate,
    PolicySearch,
    diagnose,
    java_status,
)
from app.domain.input import SensitiveInput  # noqa: E402
from app.domain.limits import JavaFailure, ReadBudget, ReadLimitExceeded, UserLimiter  # noqa: E402
from app.domain.models import (  # noqa: E402
    DiagnosisRequest,
    Reason,
)
from app.domain.rules import Decision  # noqa: E402
from app.integrations.java import FakeJavaClient  # noqa: E402
from app.retrieval import PolicyCitation  # noqa: E402
from app.retrieval.database import (  # noqa: E402
    ConnectedPolicies,
    build_semantic_index,
    initialize_policies,
)

_POLICIES_DIR = REPO_ROOT / "fixtures" / "policies"
_MIGRATIONS_DIR = REPO_ROOT / "migrations"
_SCENARIOS = Path(__file__).with_name("scenarios.json")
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


class Fixture(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_min_length=1)


type Category = Literal["ALIMENTACAO", "REFEICAO"]
_CATEGORIES = {"ALIMENTACAO": "alimentação", "REFEICAO": "refeição"}


class Attempt(Fixture):
    attemptId: UUID
    ownerAlias: str
    status: Literal[
        "DECLINED", "APPROVED", "REVERSED", "PENDING_CONFIRMATION", "EXPIRED", "EXHAUSTED"
    ]
    reasonCode: Reason | None
    lastConfirmationReason: Literal["INSUFFICIENT_FUNDS", "CONFIRMATION_CODE_INVALID"] | None
    occurredAt: AwareDatetime
    amountCents: int = Field(gt=0)
    currency: Literal["BRL"]
    walletCategory: Category
    acceptedCategory: Category
    merchantId: UUID
    availableCentsAtDecision: int | None = Field(ge=0)
    ruleVersion: str

    def decision(self, as_of: datetime) -> Decision:
        return Decision.model_validate(
            {
                "attemptId": self.attemptId,
                "eventId": f"evt-{self.attemptId}",
                "occurredAt": self.occurredAt,
                "asOf": as_of,
                "status": self.status,
                "reasonCode": self.reasonCode,
                "confirmationReason": self.lastConfirmationReason,
                "confirmationEventId": f"confirmation-{self.attemptId}"
                if self.lastConfirmationReason
                else None,
                "amountCents": self.amountCents,
                "availableCentsAtDecision": self.availableCentsAtDecision,
                "walletCategory": _CATEGORIES[self.walletCategory],
                "acceptedCategory": _CATEGORIES[self.acceptedCategory],
            }
        )


class Scenario(Fixture):
    description: str
    callerAlias: str
    authState: Literal[
        "VALID_COLABORADOR", "EXPIRED_TOKEN", "MISSING_TOKEN", "RH_ROLE", "ESTABELECIMENTO_ROLE"
    ]
    javaAvailable: bool
    modelState: Literal["OK", "UNAVAILABLE", "MALFORMED_JSON"]
    rateLimitExceeded: bool
    explicitAttemptId: UUID | None
    contradictionExpected: bool
    attempts: list[Attempt]


class ScenarioFile(Fixture):
    schemaVersion: Literal["1.0.0"] = "1.0.0"
    description: str | None = None
    scenarios: dict[str, Scenario]


class FaultModelClient:
    """Exercita o fallback real em ambas as etapas sem consultar o modelo."""

    mode: Literal["live"] = "live"

    def __init__(self, state: Literal["UNAVAILABLE", "MALFORMED_JSON"]) -> None:
        self.state = state

    def call(self, request: ModelRequest) -> ModelResponse:
        if self.state == "UNAVAILABLE":
            raise ModelUnavailableError()
        return ModelResponse(
            raw_text="{", mode=self.mode, used_real_model=False, model_name="fixture"
        )


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"chave JSON duplicada: {key!r}")
        result[key] = value
    return result


def _load_scenarios(path: Path, names: set[str]) -> dict[str, Scenario]:
    payload = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
    if not isinstance(payload, dict) or not isinstance(payload.get("scenarios"), dict):
        raise ValueError("esperado objeto JSON com chave scenarios")
    # Validar somente o split solicitado. UUID e datetime usam representação JSON.
    entries = payload["scenarios"]
    payload["scenarios"] = {key: entries[key] for key in names if key in entries}
    return ScenarioFile.model_validate_json(json.dumps(payload)).scenarios


def _scenario_for_case(case: dict[str, Any], scenarios: dict[str, Scenario]) -> Scenario:
    name = case.get("seedScenario")
    if not isinstance(name, str) or name not in scenarios:
        raise ValueError(f"caso {case.get('caseId')!r}: seedScenario sem definição ({name!r})")
    return scenarios[name]


def _build_java_for_case(
    case: dict[str, Any], scenario: Scenario
) -> tuple[FakeJavaClient, str, UUID | None]:
    ts = _parse_utc(case["timestampUtc"])
    alias = scenario.callerAlias
    if alias != case["persona"]["alias"]:
        raise ValueError("callerAlias difere de persona.alias")
    attempt_id = scenario.explicitAttemptId
    if case["input"].get("hasExplicitAttemptRef") is not (attempt_id is not None):
        raise ValueError("hasExplicitAttemptRef incompatível com explicitAttemptId")

    fixtures: dict[str, list[Decision]] = {alias: []}
    owners: dict[UUID, str] = {}
    for item in scenario.attempts:
        if item.attemptId in owners:
            raise ValueError("attemptId repetido")
        owners[item.attemptId] = item.ownerAlias
        fixtures.setdefault(item.ownerAlias, []).append(item.decision(ts))

    # D9 é uma expectativa da fixture. Só o orquestrador decide o outcome pelo texto.
    if scenario.contradictionExpected and (attempt_id is None or owners.get(attempt_id) != alias):
        raise ValueError("contradictionExpected exige referência do titular")
    # Um UUID inexistente só é deliberado em caso declarado de ausência (404).
    # O status observado continua sendo produzido pelo cliente Java.
    if (
        attempt_id is not None
        and attempt_id not in owners
        and case.get("expectedHttpStatus") != 404
    ):
        raise ValueError("explicitAttemptId inexistente sem declaração de HTTP 404")
    if (
        attempt_id is not None
        and case.get("expectedHttpStatus") == 200
        and owners.get(attempt_id) != alias
    ):
        raise ValueError("explicitAttemptId sem tentativa do titular para HTTP 200")

    auth = scenario.authState
    role = case["persona"].get("role")
    if role in ("RH", "ESTABELECIMENTO") and auth != f"{role}_ROLE":
        raise ValueError(f"persona.role={role} exige authState={role}_ROLE")
    token = "" if auth == "MISSING_TOKEN" else f"tok-{alias}"
    client = FakeJavaClient(
        {subject: tuple(attempts) for subject, attempts in fixtures.items()},
        sessions={token: alias} if auth == "VALID_COLABORADOR" else {},
        forbidden=(token,) if auth in ("RH_ROLE", "ESTABELECIMENTO_ROLE") else (),
        unavailable=not scenario.javaAvailable,
    )
    return client, token, attempt_id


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


async def _run_single_case(
    case: dict[str, Any],
    *,
    variant: Literal["A", "B", "C"],
    repo: PolicySearch | None,
    model_wrapper: TelemetryModelClientWrapper | None,
    timeout_ms: int,
    scenario: Scenario | None = None,
    refine: bool = False,
    max_model_calls: int = 2,
) -> dict[str, Any]:
    started = time.monotonic()
    if model_wrapper is not None:
        model_wrapper.reset_case()

    question = str(case["input"]["question"])
    ts = _parse_utc(case["timestampUtc"])
    decision_ts = ts
    if scenario is None:
        scenario = _scenario_for_case(case, _load_scenarios(_SCENARIOS, {case["seedScenario"]}))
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
    if scenario.rateLimitExceeded:
        for _ in range(limiter.limit):
            limiter.allow(scenario.callerAlias)
    client: ModelClient | None = model_wrapper if variant == "C" else None
    if variant == "C" and scenario.modelState != "OK":
        client = FaultModelClient(scenario.modelState)
    try:
        run = await diagnose(
            request,
            token,
            java,
            budget,
            limiter,
            f"eval-{variant}-{case['caseId']}",
            ts,
            repo=repo if variant != "A" else None,
            model_factory=(lambda: client) if client is not None else None,
            timeout_ms=timeout_ms,
            live_explanation=refine,
            max_model_calls=max_model_calls,
        )
    except (
        SensitiveInput,
        InvalidPolicyDate,
        JavaFailure,
        TimeoutError,
        ConnectionError,
        ReadLimitExceeded,
    ) as exc:
        status = java_status(exc.status) if isinstance(exc, JavaFailure) else 503
        if isinstance(exc, (SensitiveInput, InvalidPolicyDate)):
            status = 422
        elapsed_ms = round((time.monotonic() - started) * 1000.0, 3)
        return {
            "caseId": case["caseId"],
            "variant": variant,
            "httpStatus": status,
            "predictedIntent": None,
            "outcome": None,
            "status": None,
            "reasonCode": None,
            "nextAction": None,
            "message": str(exc) if isinstance(exc, SensitiveInput) else MESSAGES[status],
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

    response = run.response
    decision_ts = run.decision_at
    retrieved_citations = run.citations
    fallback_reasons = run.fallbacks
    elapsed_ms = round((time.monotonic() - started) * 1000.0, 3)
    emitted_ids = {ev.id for ev in response.evidence if ev.type == "POLICY"}
    emitted_citations = [
        _citation_to_eval_dict(c) for c in retrieved_citations if c.id in emitted_ids
    ]
    out: dict[str, Any] = {
        "caseId": case["caseId"],
        "variant": variant,
        "httpStatus": 200,
        "predictedIntent": run.intent.value,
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
        "mode": response.mode,
        "realModelStages": response.real_model_stages,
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
    ap.add_argument(
        "--live-explanation",
        action="store_true",
        help="Em C live, habilita uma segunda chamada para escolher a mensagem financeira. "
        "Por padrão a mensagem é determinística. Replay preserva ambas as etapas.",
    )
    ap.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    ap.add_argument("--ollama-model", default="qwen2.5:7b-instruct")
    ap.add_argument(
        "--c-retrieval",
        choices=["hybrid", "fts"],
        default="hybrid",
        help="Busca de C live. hybrid é a da API; fts isola o efeito do classificador.",
    )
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
    scenario_file = args.scenarios or _SCENARIOS
    try:
        names = {name for case in cases if isinstance(name := case.get("seedScenario"), str)}
        definitions = _load_scenarios(scenario_file, names)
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
    repo: ConnectedPolicies | None = None
    if any(v in ("B", "C") for v in args.variants):
        if not args.database_url:
            print(
                "ERRO: --database-url (ou DATABASE_URL) obrigatório para variantes B/C.",
                file=sys.stderr,
            )
            return 2
        pg_conn = psycopg.connect(args.database_url)
        repo = ConnectedPolicies(initialize_policies(pg_conn))

    model_wrapper: TelemetryModelClientWrapper | None = None
    if "C" in args.variants:
        settings = Settings(
            ai_mode=args.c_mode,
            enable_local_live_model=True,
            ollama_base_url=AnyHttpUrl(args.ollama_url),
            ollama_model=args.ollama_model,
            enable_semantic_search=args.c_retrieval == "hybrid",
            replay_fixture_path=_REPLAY_FIXTURE,
        )
        model_wrapper = TelemetryModelClientWrapper(build_model_client(settings))
        assert repo is not None
        semantic = build_semantic_index(settings)
        if semantic is not None and not semantic.prepare(repo.repo):
            print(
                "ERRO: C híbrida exige o embedding local (ollama pull embeddinggemma:300m).",
                file=sys.stderr,
            )
            return 2
        hybrid_repo = ConnectedPolicies(repo.repo, semantic)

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
                                repo=hybrid_repo if variant == "C" else repo,
                                model_wrapper=model_wrapper if variant == "C" else None,
                                timeout_ms=args.timeout_ms,
                                scenario=scenario,
                                refine=args.live_explanation,
                                max_model_calls=settings.max_model_calls if variant == "C" else 2,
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
