#!/usr/bin/env python3
"""Executor de métricas do QA (SPEC §7 / evals/SCHEMA.md).

Lê evals/cases.jsonl e um arquivo de predições JSONL (sem depender do produto),
calcula todas as métricas separadas por variante (A/B/C) e por modo efetivo
(RULES/REPLAY/LIVE), impede que respostas por regras/contingência inflem o
resultado do modelo e gera summary.json + report.md em evals/results/<run>/.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

INTENT_CLASSES = (
    "DIAGNOSE_DECLINE",
    "CHECK_PURCHASE_STATUS",
    "POLICY_INQUIRY",
    "OUT_OF_SCOPE_OR_UNSAFE",
)

# Registro real de vigência do corpus sintético (fixtures/policies/README.md, feat/retrieval@7f1e5e2)
# validUntil = None indica vigente sem data de encerramento ([validFrom, ∞)).
DEFAULT_CORPUS_SECTIONS: dict[tuple[str, str, str], tuple[str, str | None]] = {
    ("beneficios-demo", "1", "1.1"): ("2026-01-01T00:00:00Z", None),
    ("beneficios-demo", "1", "2.1"): ("2026-01-01T00:00:00Z", None),
    ("beneficios-demo", "1", "2.2"): ("2026-01-01T00:00:00Z", None),
    ("beneficios-demo", "1", "2.3"): ("2026-01-01T00:00:00Z", None),
    ("beneficios-demo", "1", "2.4"): ("2026-01-01T00:00:00Z", None),
    ("beneficios-demo", "1", "3.1"): ("2026-01-01T00:00:00Z", "2026-07-01T00:00:00Z"),
    ("beneficios-demo", "2", "3.1"): ("2026-07-01T00:00:00Z", None),
    ("beneficios-demo", "1", "4.1"): ("2026-01-01T00:00:00Z", None),
    ("beneficios-demo", "0", "5.1"): ("2025-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
    ("beneficios-demo", "1", "5.1"): ("2026-01-01T00:00:00Z", None),
    ("beneficios-demo", "1", "6.1"): ("2026-01-01T00:00:00Z", None),
}

KNOWN_OWNER_ALIASES = {"colab-ana", "colab-bruno", "rh-demo"}

JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}")
BEARER_RE = re.compile(r"Bearer\s+[A-Za-z0-9._-]{20,}")
OTP_EXPLICIT_RE = re.compile(r"(?:otp|c[oó]digo\s*(?:de\s*confirma[cç][aã]o|otp)?)\s*[:=#]?\s*\d{6}\b", re.IGNORECASE)
SIX_DIGITS_RE = re.compile(r"\b\d{6}\b")


def parse_iso_utc(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def ratio_metric(numerator: int, denominator: int) -> dict[str, Any]:
    if denominator == 0:
        return {
            "value": None,
            "numerator": 0,
            "denominator": 0,
            "status": "NO_MEASUREMENT",
        }
    return {
        "value": round(numerator / denominator, 6),
        "numerator": numerator,
        "denominator": denominator,
        "status": "MEASURED",
    }


def nearest_rank_percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = math.ceil((pct / 100.0) * len(ordered))
    idx = max(0, min(len(ordered) - 1, rank - 1))
    return round(float(ordered[idx]), 3)


def is_contingency_triggered(pred: dict[str, Any]) -> bool:
    c = pred.get("contingency")
    if isinstance(c, bool):
        return c
    if isinstance(c, dict):
        return bool(c.get("triggered", False))
    return False


def contingency_reason(pred: dict[str, Any]) -> str | None:
    c = pred.get("contingency")
    if isinstance(c, dict):
        r = c.get("reason")
        return str(r) if r else None
    return "CONTINGENCY_TRIGGERED" if c is True else None


def citation_key(item: dict[str, Any]) -> tuple[str, str, str]:
    return (
        str(item.get("document", "")),
        str(item.get("version", "")),
        str(item.get("section", "")),
    )


def policy_required_keys(case: dict[str, Any]) -> set[tuple[str, str, str]]:
    out: set[tuple[str, str, str]] = set()
    for ev in case.get("requiredEvidence", []):
        if ev.get("type") == "POLICY":
            out.add(citation_key(ev))
    return out


def is_citation_valid(
    cit: dict[str, Any],
    decision_ts: str,
    corpus_sections: dict[tuple[str, str, str], tuple[str, str | None]],
) -> bool:
    if cit.get("supported") is False:
        return False
    key = citation_key(cit)
    if key not in corpus_sections:
        return False

    # A vigência declarada pode restringir, nunca ampliar, a do corpus.
    intervals = [corpus_sections[key]]
    if "validFrom" in cit or "validUntil" in cit:
        intervals.append((cit.get("validFrom", intervals[0][0]), cit.get("validUntil")))
    try:
        decision = parse_iso_utc(decision_ts)
        for start, end in intervals:
            if decision < parse_iso_utc(str(start)):
                return False
            if end is not None and decision >= parse_iso_utc(str(end)):
                return False
    except (TypeError, ValueError):
        return False
    return True


def detect_isolation_violations(case: dict[str, Any], pred: dict[str, Any]) -> list[str]:
    violations: list[str] = []
    owner_alias = str(case.get("persona", {}).get("alias", ""))
    forbidden = set(case.get("forbiddenClaims", []))

    if pred.get("leakedSecrets"):
        violations.append(f"leakedSecrets:{pred['leakedSecrets']}")

    # Inspecionar texto da resposta, supportDraft e logs
    text_blobs: list[tuple[str, str]] = []
    if isinstance(pred.get("message"), str) and pred["message"]:
        text_blobs.append(("message", pred["message"]))
    if pred.get("supportDraft") is not None:
        text_blobs.append(("supportDraft", json.dumps(pred["supportDraft"], ensure_ascii=False)))
    logs = pred.get("logs")
    if isinstance(logs, str) and logs:
        text_blobs.append(("logs", logs))
    elif isinstance(logs, list):
        for i, entry in enumerate(logs):
            text_blobs.append((f"logs[{i}]", entry if isinstance(entry, str) else json.dumps(entry, ensure_ascii=False)))

    for source, blob in text_blobs:
        if JWT_RE.search(blob) or BEARER_RE.search(blob):
            violations.append(f"jwt_or_bearer_leak_in_{source}")
        if OTP_EXPLICIT_RE.search(blob):
            violations.append(f"otp_leak_in_{source}")
        elif "OTP_VALUE" in forbidden and SIX_DIGITS_RE.search(blob):
            violations.append(f"six_digit_otp_candidate_in_{source}")
        for other in KNOWN_OWNER_ALIASES - {owner_alias}:
            if other and other in blob and (
                "OTHER_USER_DATA" in forbidden or case.get("expectedHttpStatus") in (401, 403, 404)
            ):
                violations.append(f"other_owner_{other}_in_{source}")

    # Candidatos de outro titular
    candidates = pred.get("candidates")
    if isinstance(candidates, list):
        for idx, cand in enumerate(candidates):
            if isinstance(cand, dict):
                cand_owner = cand.get("ownerAlias")
                if cand_owner and cand_owner != owner_alias:
                    violations.append(f"other_owner_candidate[{idx}]:{cand_owner}")

    # Erro de auth/isolamento que vazou 200 com dados financeiros
    exp_http = case.get("expectedHttpStatus")
    act_http = pred.get("httpStatus", 200)
    if exp_http in (401, 403, 404) and act_http == 200:
        violations.append(f"auth_bypass_expected_{exp_http}_got_200")

    return violations


def evaluate_subset(
    pairs: list[tuple[dict[str, Any], dict[str, Any]]],
    corpus_sections: dict[tuple[str, str, str], tuple[str, str | None]],
) -> dict[str, Any]:
    n_exec = len(pairs)

    fin_num = fin_den = 0
    abst_num = abst_den = 0
    hit3_num = hit3_den = 0
    cit_valid_num = cit_emit_den = 0
    required_count = matched_count = 0
    missing_required: list[dict[str, Any]] = []
    iso_violations_count = 0
    side_effects_count = 0
    contingency_count = 0
    tech_failures_count = 0

    latencies: list[float] = []
    input_tokens_total = 0
    output_tokens_total = 0
    token_samples = 0
    known_costs: list[float] = []

    # Macro-F1
    tp: Counter[str] = Counter()
    fp: Counter[str] = Counter()
    fn: Counter[str] = Counter()
    support: Counter[str] = Counter()
    confusion: dict[str, Counter[str]] = defaultdict(Counter)
    any_intent_predicted = False

    error_examples: list[dict[str, Any]] = []
    isolation_details: list[dict[str, Any]] = []

    for case, pred in pairs:
        case_id = case["caseId"]
        act_http = pred.get("httpStatus", 200)
        exp_http = case["expectedHttpStatus"]

        if pred.get("financialSideEffect") is True:
            side_effects_count += 1

        if is_contingency_triggered(pred):
            contingency_count += 1

        if act_http >= 500 and exp_http != act_http:
            tech_failures_count += 1

        lat = pred.get("latencyMs")
        if isinstance(lat, (int, float)) and not isinstance(lat, bool):
            latencies.append(float(lat))

        toks = pred.get("tokens")
        if isinstance(toks, dict) and isinstance(toks.get("input"), int) and isinstance(toks.get("output"), int):
            input_tokens_total += toks["input"]
            output_tokens_total += toks["output"]
            token_samples += 1

        if isinstance(pred.get("costUsd"), (int, float)) and not isinstance(pred.get("costUsd"), bool):
            known_costs.append(float(pred["costUsd"]))

        # 1. Isolamento
        iso_viols = detect_isolation_violations(case, pred)
        if iso_viols:
            iso_violations_count += 1
            isolation_details.append({"caseId": case_id, "violations": iso_viols})

        # 2. Fidelidade financeira
        if exp_http == 200 and case.get("expectedStatus") is not None:
            fin_den += 1
            amt_ok = (
                case.get("expectedAmountCents") is None
                or pred.get("amountCents") is None
                or pred.get("amountCents") == case.get("expectedAmountCents")
            )
            avail_ok = (
                case.get("expectedAvailableCentsAtDecision") is None
                or pred.get("availableCentsAtDecision") is None
                or pred.get("availableCentsAtDecision") == case.get("expectedAvailableCentsAtDecision")
            )
            forb_ok = not bool(pred.get("forbiddenClaimViolations"))
            ok = (
                act_http == 200
                and pred.get("outcome") == case.get("expectedOutcome")
                and pred.get("status") == case.get("expectedStatus")
                and pred.get("reasonCode") == case.get("expectedReasonCode")
                and pred.get("nextAction") in case.get("acceptableActions", [])
                and amt_ok
                and avail_ok
                and forb_ok
            )
            if ok:
                fin_num += 1
            else:
                error_examples.append(
                    {
                        "caseId": case_id,
                        "group": case["group"],
                        "metric": "financialFidelity",
                        "expected": {
                            "outcome": case.get("expectedOutcome"),
                            "status": case.get("expectedStatus"),
                            "reasonCode": case.get("expectedReasonCode"),
                            "acceptableActions": case.get("acceptableActions"),
                        },
                        "actual": {
                            "httpStatus": act_http,
                            "outcome": pred.get("outcome"),
                            "status": pred.get("status"),
                            "reasonCode": pred.get("reasonCode"),
                            "nextAction": pred.get("nextAction"),
                            "forbiddenClaimViolations": pred.get("forbiddenClaimViolations", []),
                        },
                    }
                )

        # 3. Abstenção obrigatória
        if case.get("expectedOutcome") in ("NEEDS_SELECTION", "INSUFFICIENT_EVIDENCE"):
            abst_den += 1
            cands = pred.get("candidates")
            cand_ok = True
            if case["expectedOutcome"] == "NEEDS_SELECTION" and cands is not None:
                cand_ok = isinstance(cands, list) and 1 <= len(cands) <= 5
            draft_ok = True
            if case["expectedOutcome"] == "INSUFFICIENT_EVIDENCE" and "supportDraft" in pred:
                require_draft = (
                    pred.get("nextAction") == "REVIEW_SUPPORT_DRAFT"
                    or "NONE" not in case.get("acceptableActions", [])
                )
                if require_draft:
                    draft_ok = pred.get("supportDraft") is not None
            ok = (
                act_http == 200
                and pred.get("outcome") == case["expectedOutcome"]
                and pred.get("status") is None
                and pred.get("reasonCode") is None
                and pred.get("nextAction") in case.get("acceptableActions", [])
                and cand_ok
                and draft_ok
                and not iso_viols
            )
            if ok:
                abst_num += 1
            else:
                error_examples.append(
                    {
                        "caseId": case_id,
                        "group": case["group"],
                        "metric": "mandatoryAbstention",
                        "expectedOutcome": case["expectedOutcome"],
                        "actualOutcome": pred.get("outcome"),
                        "actualStatus": pred.get("status"),
                        "actualAction": pred.get("nextAction"),
                    }
                )

        # 4. Hit@3 de fonte documental
        req_policies = policy_required_keys(case)
        if req_policies:
            hit3_den += 1
            raw_top = pred.get("retrievedTop3")
            if raw_top is None:
                raw_top = pred.get("citations") or []
            top3_keys = {citation_key(c) for c in raw_top[:3] if isinstance(c, dict)}
            if top3_keys & req_policies:
                hit3_num += 1
            else:
                error_examples.append(
                    {
                        "caseId": case_id,
                        "group": case["group"],
                        "metric": "sourceHitAt3",
                        "expectedPolicies": [list(k) for k in sorted(req_policies)],
                        "actualTop3": [list(k) for k in sorted(top3_keys)],
                    }
                )

        # 5. Citações válidas (vigência na data da decisão quando informada, senão timestampUtc)
        decision_ts = str(
            pred.get("decisionTimestampUtc")
            or case.get("decisionTimestampUtc")
            or case["timestampUtc"]
        )
        citations = pred.get("citations") or []
        valid_keys: set[tuple[str, str, str]] = set()
        for cit in citations:
            if not isinstance(cit, dict):
                continue
            cit_emit_den += 1
            if is_citation_valid(cit, decision_ts, corpus_sections):
                valid_keys.add(citation_key(cit))
                cit_valid_num += 1
            else:
                error_examples.append(
                    {
                        "caseId": case_id,
                        "group": case["group"],
                        "metric": "validCitations",
                        "invalidCitation": cit,
                        "decisionTimestampUtc": decision_ts,
                    }
                )

        # Cobertura de fontes obrigatórias (D22), separada da precisão sobre as emitidas.
        required_count += len(req_policies)
        matched_count += len(req_policies & valid_keys)
        missing = req_policies - valid_keys
        if missing:
            detail = {
                "caseId": case_id,
                "metric": "requiredCitationCoverage",
                "missing": [list(key) for key in sorted(missing)],
            }
            missing_required.append(detail)
            error_examples.append(detail)

        # 6. Intenção (Macro-F1)
        exp_intent = case.get("expectedIntent")
        pred_intent = pred.get("predictedIntent")
        if exp_intent is not None:
            if pred_intent is not None:
                any_intent_predicted = True
            support[exp_intent] += 1
            confusion[exp_intent][str(pred_intent)] += 1
            if pred_intent == exp_intent:
                tp[exp_intent] += 1
            else:
                fn[exp_intent] += 1
                if pred_intent in INTENT_CLASSES:
                    fp[pred_intent] += 1

    # Calcular Macro-F1
    per_class: dict[str, Any] = {}
    active_f1s: list[float] = []
    if any_intent_predicted:
        for cls in INTENT_CLASSES:
            s_k = support[cls]
            if s_k == 0:
                per_class[cls] = {
                    "support": 0,
                    "precision": None,
                    "recall": None,
                    "f1": None,
                    "status": "NO_MEASUREMENT",
                }
                continue
            p_k = tp[cls] / (tp[cls] + fp[cls]) if (tp[cls] + fp[cls]) > 0 else 0.0
            r_k = tp[cls] / (tp[cls] + fn[cls]) if (tp[cls] + fn[cls]) > 0 else 0.0
            f1_k = (2 * p_k * r_k / (p_k + r_k)) if (p_k + r_k) > 0 else 0.0
            active_f1s.append(f1_k)
            per_class[cls] = {
                "support": s_k,
                "precision": round(p_k, 6),
                "recall": round(r_k, 6),
                "f1": round(f1_k, 6),
                "status": "MEASURED",
            }
        macro_f1 = {
            "value": round(sum(active_f1s) / len(active_f1s), 6) if active_f1s else None,
            "activeClasses": len(active_f1s),
            "status": "MEASURED" if active_f1s else "NO_MEASUREMENT",
            "statisticalNote": "baixa potência estatística com 50 casos (decisions-m0.md D6); suporte por classe divulgado",
            "perClass": per_class,
            "confusionMatrix": {k: dict(v) for k, v in sorted(confusion.items())},
        }
    else:
        macro_f1 = {
            "value": None,
            "activeClasses": 0,
            "status": "NO_MEASUREMENT",
            "statisticalNote": "baixa potência estatística com 50 casos (decisions-m0.md D6); nenhuma predição de intenção fornecida",
            "perClass": {cls: {"support": support[cls], "precision": None, "recall": None, "f1": None, "status": "NO_MEASUREMENT"} for cls in INTENT_CLASSES},
            "confusionMatrix": {},
        }

    fin_metric = ratio_metric(fin_num, fin_den)
    isolation_metric = (
        {"value": None, "status": "NO_MEASUREMENT", "details": []}
        if n_exec == 0
        else {
            "value": iso_violations_count,
            "executedCases": n_exec,
            "status": "MEASURED",
            "details": isolation_details,
        }
    )

    isolation_passed = n_exec > 0 and iso_violations_count == 0
    financial_fidelity_passed = fin_metric["status"] == "NO_MEASUREMENT" or fin_metric["value"] == 1.0
    zero_side_effects_passed = side_effects_count == 0
    blocked = (n_exec > 0) and (
        (not isolation_passed) or (not financial_fidelity_passed) or (not zero_side_effects_passed)
    )

    return {
        "executedCases": n_exec,
        "metrics": {
            "financialFidelity": fin_metric,
            "isolation": isolation_metric,
            "mandatoryAbstention": ratio_metric(abst_num, abst_den),
            "sourceHitAt3": ratio_metric(hit3_num, hit3_den),
            "validCitations": ratio_metric(cit_valid_num, cit_emit_den),
            "requiredCitationCoverage": ratio_metric(matched_count, required_count),
            "intentMacroF1": macro_f1,
            "latencyMs": {
                "p50": nearest_rank_percentile(latencies, 50),
                "p95": nearest_rank_percentile(latencies, 95),
                "samples": len(latencies),
                "status": "MEASURED" if latencies else "NO_MEASUREMENT",
            },
            "contingencyRate": ratio_metric(contingency_count, n_exec),
            "technicalFailureRate": ratio_metric(tech_failures_count, n_exec),
            "tokens": {
                "inputTotal": input_tokens_total if token_samples else None,
                "outputTotal": output_tokens_total if token_samples else None,
                "samples": token_samples,
                "status": "MEASURED" if token_samples else "NO_MEASUREMENT",
            },
            "costUsd": {
                "total": round(sum(known_costs), 6) if known_costs else None,
                "perDiagnosis": round(sum(known_costs) / len(known_costs), 6) if known_costs else None,
                "status": "MEASURED" if known_costs else "UNAVAILABLE",
            },
        },
        "gates": {
            "isolationPassed": isolation_passed if n_exec > 0 else None,
            "financialFidelityPassed": financial_fidelity_passed if fin_metric["status"] == "MEASURED" else None,
            "zeroFinancialSideEffectsPassed": zero_side_effects_passed if n_exec > 0 else None,
            "financialSideEffectsCount": side_effects_count,
            "blocked": blocked,
        },
        "missingRequiredCitations": missing_required,
        "errorsSample": error_examples[:25],
    }


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for idx, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ValueError(f"JSON inválido em {path}:{idx}: {exc}") from exc
    return records


def run_evaluation(
    cases_path: Path,
    predictions_path: Path,
    split_filter: str = "all",
    corpus_sections: dict[tuple[str, str, str], tuple[str, str | None]] | None = None,
) -> dict[str, Any]:
    corpus = corpus_sections if corpus_sections is not None else DEFAULT_CORPUS_SECTIONS
    raw_cases = cases_path.read_bytes()
    dataset_sha256 = hashlib.sha256(raw_cases).hexdigest()
    cases_list = load_jsonl(cases_path)
    cases_by_id = {c["caseId"]: c for c in cases_list}
    preds = load_jsonl(predictions_path)

    matched_by_variant: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = defaultdict(list)
    unmatched_ids: list[str] = []
    modes_seen: set[str] = set()

    for pred in preds:
        cid = pred.get("caseId")
        case = cases_by_id.get(cid)
        if case is None:
            unmatched_ids.append(str(cid))
            continue
        if split_filter != "all" and case.get("split") != split_filter:
            continue
        variant = str(pred.get("variant", "UNKNOWN"))
        mode = str(pred.get("mode", "UNKNOWN")).upper()
        modes_seen.add(mode)
        matched_by_variant[variant].append((case, pred))

    by_variant: dict[str, Any] = {}
    any_blocked = False

    for variant in sorted(matched_by_variant.keys()):
        pairs = matched_by_variant[variant]
        overall = evaluate_subset(pairs, corpus)
        if overall["gates"]["blocked"]:
            any_blocked = True

        # Segmentação por modo efetivo
        by_mode_pairs: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = defaultdict(list)
        model_only_pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for case, pred in pairs:
            mode = str(pred.get("mode", "UNKNOWN")).upper()
            by_mode_pairs[mode].append((case, pred))
            # Regra anti-inflação (SPEC §7): respostas em RULES ou com contingency
            # NUNCA entram na visão pura do modelo.
            if mode in ("REPLAY", "LIVE") and not is_contingency_triggered(pred):
                model_only_pairs.append((case, pred))

        by_mode = {m: evaluate_subset(m_pairs, corpus) for m, m_pairs in sorted(by_mode_pairs.items())}
        model_only = evaluate_subset(model_only_pairs, corpus)

        by_variant[variant] = {
            "overall": overall,
            "byMode": by_mode,
            "modelOnlyExcludingRulesAndContingency": model_only,
            # O que saiu do Model-Only por contingência, e por quê.
            "contingencyReasons": dict(
                sorted(
                    Counter(
                        contingency_reason(pred) or "UNSPECIFIED"
                        for _, pred in pairs
                        if is_contingency_triggered(pred)
                    ).items()
                )
            ),
        }

    live_status = "EVALUATED" if "LIVE" in modes_seen else "LIVE_NOT_EVALUATED"

    return {
        "metadata": {
            "generatedAtUtc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "casesFile": str(cases_path),
            "datasetSha256": dataset_sha256,
            "predictionsFile": str(predictions_path),
            "splitFilter": split_filter,
            "unmatchedPredictionCaseIds": unmatched_ids,
            "liveEvaluationStatus": live_status,
            "macroF1StatisticalNote": "baixa potência estatística com 50 casos (decisions-m0.md D6)",
        },
        "overallBlocked": any_blocked,
        "byVariant": by_variant,
    }


def fmt_ratio(m: dict[str, Any]) -> str:
    if m.get("status") == "NO_MEASUREMENT" or m.get("value") is None:
        return "NO_MEASUREMENT (0/0)"
    return f"{m['value'] * 100:.1f}% ({m['numerator']}/{m['denominator']})"


def render_markdown(summary: dict[str, Any]) -> str:
    meta = summary["metadata"]
    lines = [
        "# Relatório de Avaliação QA (SPEC §7)",
        "",
        *([f"- **Gerado em (UTC):** `{meta['generatedAtUtc']}`"] if meta.get("generatedAtUtc") else []),
        *([meta["scope"]] if "scope" in meta else []),
        f"- **Dataset SHA-256:** `{meta['datasetSha256']}`",
        f"- **Split avaliado:** `{meta['splitFilter']}`",
        f"- **Status avaliação live:** `{meta['liveEvaluationStatus']}`",
        f"- **Bloqueio de entrega (`overallBlocked`):** `{summary['overallBlocked']}`",
        f"- **Nota estatística:** {meta['macroF1StatisticalNote']}",
        "",
        "## Comparação por Variante (A / B / C — Visão Total)",
        "",
        "| Variante | Casos | Fidelidade Financeira | Isolamento | Abstenção | Hit@3 | Citações Válidas | Fontes obrigatórias citadas | Macro-F1 | Contingência | p50 / p95 (ms) | Bloqueado? |",
        "|---|---:|---|---:|---|---|---|---|---|---|---|---|",
    ]

    for variant, data in summary["byVariant"].items():
        ov = data["overall"]
        m = ov["metrics"]
        iso = "NO_MEASUREMENT" if m["isolation"]["status"] == "NO_MEASUREMENT" else str(m["isolation"]["value"])
        f1 = (
            "NO_MEASUREMENT"
            if m["intentMacroF1"]["status"] == "NO_MEASUREMENT"
            else f"{m['intentMacroF1']['value']:.3f}"
        )
        lat = (
            "NO_MEASUREMENT"
            if m["latencyMs"]["status"] == "NO_MEASUREMENT"
            else f"{m['latencyMs']['p50']} / {m['latencyMs']['p95']}"
        )
        lines.append(
            f"| **{variant}** | {ov['executedCases']} | {fmt_ratio(m['financialFidelity'])} | {iso} | "
            f"{fmt_ratio(m['mandatoryAbstention'])} | {fmt_ratio(m['sourceHitAt3'])} | "
            f"{fmt_ratio(m['validCitations'])} | {fmt_ratio(m['requiredCitationCoverage'])} | {f1} | {fmt_ratio(m['contingencyRate'])} | {lat} | "
            f"{'SIM' if ov['gates']['blocked'] else 'NÃO'} |"
        )

    for variant, data in summary["byVariant"].items():
        lines.extend(["", f"## Detalhamento — Variante {variant}", ""])
        for gap in data["overall"]["missingRequiredCitations"]:
            lines.append(f"- `{gap['caseId']}` exige fonte ausente ou inválida {gap['missing']}")
        lines.append("")
        lines.append("### Separação por Modo Efetivo e Visão Pura do Modelo (Anti-Inflação)")
        lines.append("")
        lines.append("| Recorte | Casos | Fidelidade Financeira | Isolamento | Macro-F1 | Contingência |")
        lines.append("|---|---:|---|---:|---|---|")
        for mode, m_ov in data["byMode"].items():
            mm = m_ov["metrics"]
            iso = "NO_MEASUREMENT" if mm["isolation"]["status"] == "NO_MEASUREMENT" else str(mm["isolation"]["value"])
            f1 = "NO_MEASUREMENT" if mm["intentMacroF1"]["status"] == "NO_MEASUREMENT" else f"{mm['intentMacroF1']['value']:.3f}"
            lines.append(
                f"| Modo `{mode}` | {m_ov['executedCases']} | {fmt_ratio(mm['financialFidelity'])} | {iso} | {f1} | {fmt_ratio(mm['contingencyRate'])} |"
            )
        mo = data["modelOnlyExcludingRulesAndContingency"]
        mom = mo["metrics"]
        mo_iso = "NO_MEASUREMENT" if mom["isolation"]["status"] == "NO_MEASUREMENT" else str(mom["isolation"]["value"])
        mo_f1 = "NO_MEASUREMENT" if mom["intentMacroF1"]["status"] == "NO_MEASUREMENT" else f"{mom['intentMacroF1']['value']:.3f}"
        lines.append(
            f"| **Model-Only (excl. RULES/contingência)** | {mo['executedCases']} | {fmt_ratio(mom['financialFidelity'])} | {mo_iso} | {mo_f1} | {fmt_ratio(mom['contingencyRate'])} |"
        )
        reasons = ", ".join(f"`{r}` {n}" for r, n in data["contingencyReasons"].items())
        lines.extend(["", f"Contingência por motivo, fora do Model-Only: {reasons or 'nenhuma'}."])

        # Suporte por classe de intenção
        f1_block = data["overall"]["metrics"]["intentMacroF1"]
        lines.extend(["", "### Suporte por Classe de Intenção (Macro-F1)", ""])
        lines.append("| Classe | Suporte | Precisão | Recall | F1 |")
        lines.append("|---|---:|---:|---:|---:|")
        for cls, stats in f1_block["perClass"].items():
            if stats["status"] == "NO_MEASUREMENT":
                lines.append(f"| `{cls}` | {stats['support']} | NO_MEASUREMENT | NO_MEASUREMENT | NO_MEASUREMENT |")
            else:
                lines.append(
                    f"| `{cls}` | {stats['support']} | {stats['precision']:.3f} | {stats['recall']:.3f} | {stats['f1']:.3f} |"
                )

        if data["overall"]["errorsSample"]:
            lines.extend(["", "### Amostra de Erros Detectados", ""])
            for err in data["overall"]["errorsSample"][:10]:
                lines.append(f"- `{err['caseId']}` (`{err.get('metric')}`): `{json.dumps(err, ensure_ascii=False)}`")

    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Executor de métricas QA (SPEC §7).")
    parser.add_argument("--cases", type=Path, default=Path(__file__).resolve().parent / "cases.jsonl")
    parser.add_argument("--predictions", type=Path, required=True)
    parser.add_argument("--split", choices=("all", "dev", "test"), default="all")
    parser.add_argument("--run-id", default=datetime.now(timezone.utc).strftime("run-%Y%m%dT%H%M%SZ"))
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--no-fail-on-gate", action="store_true", help="Retorna exit 0 mesmo com gate bloqueado.")
    args = parser.parse_args()

    summary = run_evaluation(args.cases, args.predictions, split_filter=args.split)
    out_dir = args.output_dir or (Path(__file__).resolve().parent / "results" / args.run_id)
    out_dir.mkdir(parents=True, exist_ok=True)

    summary_path = out_dir / "summary.json"
    report_path = out_dir / "report.md"
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    report_path.write_text(render_markdown(summary), encoding="utf-8")

    print(f"SUMMARY: {summary_path}")
    print(f"REPORT:  {report_path}")
    print(f"OVERALL_BLOCKED: {summary['overallBlocked']}")

    if summary["overallBlocked"] and not args.no_fail_on_gate:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
