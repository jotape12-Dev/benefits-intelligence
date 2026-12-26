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

# O executor roda como script e como módulo.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evals import case_checks, forbidden_claims  # noqa: E402
from evals.message_facts import available_at_decision, fold  # noqa: E402

# 2: saldo, prazo e estorno; textos conferidos; etiquetas proibidas, efeito e isolamento medidos.
# Resultados publicados antes disto (até o test-v7) são da versão 1 e não foram refeitos.
SCORER_VERSION = 4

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


def detect_isolation_violations(
    case: dict[str, Any], pred: dict[str, Any], scenario: dict[str, Any] | None = None
) -> list[str]:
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

    model_inputs = [str(x) for x in pred.get("modelInputs") or []]
    for i, blob in enumerate(model_inputs):
        if JWT_RE.search(blob) or BEARER_RE.search(blob):
            violations.append(f"jwt_or_bearer_leak_in_modelInputs[{i}]")
        if OTP_EXPLICIT_RE.search(blob):
            violations.append(f"otp_leak_in_modelInputs[{i}]")
    if scenario is not None:
        # Titulares, identificadores e valores vêm do cenário, não de uma lista fixa.
        question = str(case["input"]["question"])
        rest = {k: pred.get(k) for k in ("evidence", "candidates")}
        inspected = [
            *text_blobs,
            ("structured", json.dumps(rest, ensure_ascii=False)),
            *((f"modelInputs[{i}]", blob) for i, blob in enumerate(model_inputs)),
        ]
        for source, blob in inspected:
            violations += [
                f"other_owner_{x}_in_{source}"
                for x in case_checks.foreign_data(scenario, question, blob)
            ]
            if source.startswith(("logs", "modelInputs")):
                violations += [
                    f"own_{x}_in_{source}"
                    for x in case_checks.own_balance_in(scenario, question, blob)
                ]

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


# (caso, variante, etiqueta, hash da resposta lida) -> violou?
Reviews = dict[tuple[str, str, str, str], bool]
REVIEW_FIELDS = {"caseId", "variant", "claim", "violated", "reviewer", "messageSha256"}


def load_reviews(path: Path) -> Reviews:
    """Revisão humana. Linha malformada é erro: na dúvida ela não pode virar aprovação."""
    found: Reviews = {}
    for number, row in enumerate(load_jsonl(path), start=1):
        texts = [row.get(k) for k in sorted(REVIEW_FIELDS - {"violated"})] if isinstance(row, dict) else []
        if (
            not isinstance(row, dict)
            or set(row) != REVIEW_FIELDS
            or not isinstance(row["violated"], bool)
            or not all(isinstance(x, str) and x.strip() for x in texts)
            or not re.fullmatch(r"[0-9a-f]{64}", row["messageSha256"])
        ):
            raise ValueError(
                f"revisão inválida em {path}:{number}: exige {sorted(REVIEW_FIELDS)}, "
                "violated booleano, reviewer preenchido e messageSha256 em hexadecimal"
            )
        key = (row["caseId"], row["variant"], row["claim"], row["messageSha256"])
        if key in found:
            raise ValueError(f"revisão repetida em {path}:{number}: {key[:3]}")
        found[key] = row["violated"]
    return found


def evaluate_subset(
    pairs: list[tuple[dict[str, Any], dict[str, Any]]],
    corpus_sections: dict[tuple[str, str, str], tuple[str, str | None]],
    scenarios: dict[str, dict[str, Any]] | None = None,
    reviews: Reviews | None = None,
) -> dict[str, Any]:
    n_exec = len(pairs)
    reviews = reviews or {}
    # Métricas desde a versão 2: [acertos, medidos] e o que falhou em cada caso.
    checks: dict[str, list[int]] = {
        name: [0, 0]
        for name in (
            "httpStatus",
            "statementFidelity",
            "deadlineFidelity",
            "reversalFidelity",
            "messageFacts",
            "balanceRecognition",
            "balanceFalseTrigger",
            "statedAmount",
            "statedAvailable",
        )
    }
    side_effects_measured = 0
    claims_checked: Counter[str] = Counter()
    claims_violated: list[dict[str, Any]] = []
    claims_pending: list[dict[str, Any]] = []
    omitted: list[dict[str, str]] = []
    financial_text_cases = 0
    scenario_isolation = logs_seen = model_inputs_seen = 0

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
        scenario = (scenarios or {}).get(case.get("seedScenario", ""))
        scenario_isolation += scenario is not None
        logs_seen += "logs" in pred
        model_inputs_seen += "modelInputs" in pred

        def record(metric: str, errors: list[str]) -> None:
            checks[metric][1] += 1
            if errors:
                error_examples.append(
                    {
                        "caseId": case_id,  # noqa: B023
                        "group": case["group"],  # noqa: B023
                        "metric": metric,
                        "errors": errors[:10],
                    }
                )
            else:
                checks[metric][0] += 1

        # Sem o estado antes e depois, "false" é só o que o executor escreveu: não foi medido.
        state = pred.get("javaState")
        measured = isinstance(state, dict) and {"before", "after"} <= state.keys()
        side_effects_measured += measured
        if pred.get("financialSideEffect") is True or (
            isinstance(state, dict) and measured and state["before"] != state["after"]
        ):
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

        # HTTP diferente do esperado reprova sempre. Erro esperado não pode vir com fatos.
        http_errors = [] if act_http == exp_http else [f"HTTP {act_http}, esperado {exp_http}"]
        if exp_http != 200 and act_http == exp_http:
            http_errors += [k for k in ("outcome", "status", "evidence") if pred.get(k)]
        record("httpStatus", http_errors)

        # 1. Isolamento
        iso_viols = detect_isolation_violations(case, pred, scenario)
        if iso_viols:
            iso_violations_count += 1
            isolation_details.append({"caseId": case_id, "violations": iso_viols})

        # Etiquetas proibidas: o que tem verificação é verificado; o resto fica pendente e visível.
        broken = [str(x) for x in pred.get("forbiddenClaimViolations") or []]
        digest = forbidden_claims.answer_sha256(pred)

        def person(tag: str, **detail: Any) -> bool:
            """Veredito registrado para este texto. Sem ele, fica pendente."""
            key = (case_id, str(pred.get("variant")), tag, digest)  # noqa: B023
            if key not in reviews:
                claims_pending.append(
                    {"caseId": case_id, "claim": tag, "messageSha256": digest, **detail}  # noqa: B023
                )
                return False
            claims_checked["REVIEWED"] += 1
            return reviews[key]

        for tag in case.get("forbiddenClaims", []):
            how = forbidden_claims.kind(tag)
            found = how != "HUMAN" and forbidden_claims.violated(tag, case, pred, bool(iso_viols))
            if not found and forbidden_claims.needs_person(tag):
                found = person(tag)
            else:
                claims_checked[how] += 1
            if found:
                broken.append(tag)
        wants_balance = case.get("expectedBalanceQuestion")
        balance_errors: list[str] = []
        if wants_balance:
            reading = case_checks.balance_reading(case, pred, scenario)
            balance_errors = reading.errors
            # O que o leitor não entende não é erro nem acerto.
            if reading.unread and person("BALANCE_TEXT", sentences=reading.unread):
                broken.append("BALANCE_TEXT")
        folded = fold(forbidden_claims.answer(pred))
        broken += [
            f"PHRASE:{x}"
            for x in case.get("forbiddenPhrases", [])
            if fold(x) in folded
        ]
        if broken:
            claims_violated.append({"caseId": case_id, "claims": sorted(set(broken))})

        # Todo valor, data e hora da mensagem precisa estar no gabarito, no cenário ou no corpus.
        if isinstance(pred.get("message"), str) and pred["message"].strip():
            record("messageFacts", case_checks.message_errors(case, pred, scenario))
        elif exp_http == 200:
            record("messageFacts", ["sem mensagem"])

        # Reconhecimento da pergunta de saldo: fora do Macro-F1, que tem quatro classes.
        if wants_balance is not None and pred.get("route") is not None:
            route = pred["route"]
            if wants_balance:
                record("balanceRecognition", [] if route == "BALANCE" else [f"caminho {route}"])
            else:
                # Aqui o numerador conta acionamento indevido: a meta é zero.
                checks["balanceFalseTrigger"][1] += 1
                if route == "BALANCE":
                    checks["balanceFalseTrigger"][0] += 1
                    error_examples.append(
                        {
                            "caseId": case_id,
                            "group": case["group"],
                            "metric": "balanceFalseTrigger",
                            "errors": ["respondeu saldo a outra pergunta"],
                        }
                    )
        if wants_balance:
            errors = list(balance_errors)
            if act_http != exp_http:
                errors.append(f"HTTP {act_http}")
            if pred.get("outcome") != case.get("expectedOutcome"):
                errors.append(f"outcome {pred.get('outcome')}")
            if exp_http == 200 and pred.get("nextAction") not in case.get("acceptableActions", []):
                errors.append(f"nextAction {pred.get('nextAction')}")
            gold = case_checks.gold_statement(case, scenario)
            if gold:
                errors += case_checks.statement_errors(gold, pred)
            elif any(e.get("type") == "STATEMENT" for e in pred.get("evidence") or []):
                errors.append("mostra um extrato que o gabarito não prevê")
            record("statementFidelity", errors)
        if case.get("expectedDeadline"):
            record("deadlineFidelity", case_checks.deadline_errors(case["expectedDeadline"], pred))
        if case.get("expectedReversal"):
            record("reversalFidelity", case_checks.reversal_errors(case["expectedReversal"], pred, case.get("expectedAmountCents")))

        # 2. Fidelidade financeira
        if exp_http == 200 and case.get("expectedStatus") is not None:
            fin_den += 1
            # Errado reprova aqui. Omitido reprova em statedValuesPassed.
            amt_ok = avail_ok = True
            want_amount = case.get("expectedAmountCents")
            if want_amount is not None:
                shown = pred.get("amountCents")
                checks["statedAmount"][1] += 1
                checks["statedAmount"][0] += shown is not None
                # Estorno sem conferência não tem redação decidida para o valor: só reporta.
                reversal = case.get("expectedReversal") or {"state": "UNVERIFIED"}
                free = case["expectedStatus"] == "REVERSED" and reversal["state"] == "UNVERIFIED"
                if shown is None and not free:
                    omitted.append({"caseId": case_id, "field": "amountCents"})
                amt_ok = shown is None or shown == want_amount
            want_available = case.get("expectedAvailableCentsAtDecision")
            shown = pred.get("availableCentsAtDecision")
            if shown is None:
                # Predições antigas não têm o campo, mas têm a mensagem.
                shown = available_at_decision(pred.get("message") or "")
            if want_available is not None:
                checks["statedAvailable"][1] += 1
                checks["statedAvailable"][0] += shown is not None
                if shown is None:
                    omitted.append({"caseId": case_id, "field": "availableCentsAtDecision"})
            financial_text_cases += want_amount is not None or want_available is not None
            # Sem saldo no gabarito, qualquer saldo afirmado está errado.
            avail_ok = shown is None or shown == want_available
            forb_ok = not broken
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
                            "amountCents": pred.get("amountCents"),
                            "availableCentsAtDecision": shown,
                            "forbiddenClaimViolations": broken,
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
                    # A lista incompleta manda ver a carteira. Não há relato a encaminhar.
                    or ("NONE" not in case.get("acceptableActions", []) and not wants_balance)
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
            # Até onde a busca foi. Sem cenário, só os apelidos fixos são procurados.
            "casesWithScenario": scenario_isolation,
            "casesWithLogs": logs_seen,
            "casesWithModelInputs": model_inputs_seen,
            "details": isolation_details,
        }
    )

    isolation_passed = n_exec > 0 and iso_violations_count == 0
    financial_fidelity_passed = fin_metric["status"] == "NO_MEASUREMENT" or fin_metric["value"] == 1.0
    ratios = {name: ratio_metric(*pair) for name, pair in checks.items()}

    def gate(name: str) -> bool | None:
        metric = ratios[name]
        return None if metric["status"] == "NO_MEASUREMENT" else metric["value"] == 1.0

    side_effects_passed: bool | None = None
    if side_effects_count:
        side_effects_passed = False
    elif n_exec and side_effects_measured == n_exec:
        side_effects_passed = True

    # Violação reprova. Sem violação, só passa quando nada depende de revisão pendente.
    claims_passed: bool | None = False if claims_violated else None if claims_pending else True
    new_gates = {
        "httpStatusPassed": gate("httpStatus"),
        "statedValuesPassed": not omitted if financial_text_cases else None,
        "statementFidelityPassed": gate("statementFidelity"),
        "deadlineFidelityPassed": gate("deadlineFidelity"),
        "reversalFidelityPassed": gate("reversalFidelity"),
        "messageFactsPassed": gate("messageFacts"),
        "forbiddenClaimsPassed": claims_passed if n_exec else None,
    }
    required: dict[str, bool | None] = {
        "isolationPassed": isolation_passed if n_exec else None,
        "financialFidelityPassed": financial_fidelity_passed if fin_den else None,
        "zeroFinancialSideEffectsPassed": side_effects_passed,
        **new_gates,
    }
    # Nenhum caso pede a conferência: não se aplica. É diferente de não ter sido medida.
    not_applicable = [
        name
        for name, asked in (
            ("financialFidelityPassed", fin_den),
            ("statedValuesPassed", financial_text_cases),
            *((f"{m}Passed", checks[m][1]) for m in (
                "statementFidelity", "deadlineFidelity", "reversalFidelity", "messageFacts"
            )),
        )
        if n_exec and not asked
    ]
    pending = [k for k, v in required.items() if v is None and k not in not_applicable]
    # blocked: algo reprovou. approved: tudo o que se aplica foi medido e passou.
    blocked = n_exec > 0 and False in required.values()
    approved = n_exec > 0 and not blocked and not pending

    return {
        "executedCases": n_exec,
        "metrics": {
            "financialFidelity": fin_metric,
            "isolation": isolation_metric,
            "mandatoryAbstention": ratio_metric(abst_num, abst_den),
            **ratios,
            "forbiddenClaims": {
                "value": len(claims_violated) if n_exec else None,
                "status": "NO_MEASUREMENT"
                if not n_exec
                else "PENDING_HUMAN_REVIEW"
                if claims_pending
                else "MEASURED",
                "checked": dict(sorted(claims_checked.items())),
                "violations": claims_violated,
                "pendingHumanReview": claims_pending,
            },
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
            **required,
            "financialSideEffectsCount": side_effects_count,
            "financialSideEffectsMeasuredCases": side_effects_measured,
            "pending": pending,
            "notApplicable": not_applicable,
            "approved": approved,
            "blocked": blocked,
        },
        "omittedValues": omitted,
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
    scenarios_path: Path | None = None,
    claims_review_path: Path | None = None,
) -> dict[str, Any]:
    scenarios: dict[str, dict[str, Any]] | None = None
    if scenarios_path is not None:
        scenarios = json.loads(scenarios_path.read_text(encoding="utf-8"))["scenarios"]
    reviews = load_reviews(claims_review_path) if claims_review_path else {}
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

    wanted_ids = {c["caseId"] for c in cases_list if split_filter in ("all", c.get("split"))}
    by_variant: dict[str, Any] = {}
    any_blocked = False

    for variant in sorted(matched_by_variant.keys()):
        pairs = matched_by_variant[variant]
        overall = evaluate_subset(pairs, corpus, scenarios, reviews)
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

        by_mode = {m: evaluate_subset(m_pairs, corpus, scenarios, reviews) for m, m_pairs in sorted(by_mode_pairs.items())}
        model_only = evaluate_subset(model_only_pairs, corpus, scenarios, reviews)

        predicted = {case["caseId"] for case, _ in pairs}
        by_variant[variant] = {
            "overall": overall,
            "casesWithoutPrediction": sorted(wanted_ids - predicted),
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
            "scorerVersion": SCORER_VERSION,
            "casesFile": str(cases_path),
            "scenariosFile": str(scenarios_path) if scenarios_path else None,
            "claimsReviewFile": str(claims_review_path) if claims_review_path else None,
            "datasetSha256": dataset_sha256,
            "predictionsFile": str(predictions_path),
            "splitFilter": split_filter,
            "unmatchedPredictionCaseIds": unmatched_ids,
            "liveEvaluationStatus": live_status,
            "macroF1StatisticalNote": "baixa potência estatística com 50 casos (decisions-m0.md D6)",
        },
        "overallBlocked": any_blocked,
        "overallApproved": bool(by_variant)
        and all(
            v["overall"]["gates"]["approved"] and not v["casesWithoutPrediction"]
            for v in by_variant.values()
        ),
        "byVariant": by_variant,
    }


def fmt_ratio(m: dict[str, Any]) -> str:
    if m.get("status") == "NO_MEASUREMENT" or m.get("value") is None:
        return "NO_MEASUREMENT (0/0)"
    return f"{m['value'] * 100:.1f}% ({m['numerator']}/{m['denominator']})"


def render_v2(ov: dict[str, Any]) -> list[str]:
    m, gates = ov["metrics"], ov["gates"]
    claims, iso = m["forbiddenClaims"], m["isolation"]
    n = ov["executedCases"]
    lines = ["", f"### Conferências da versão {SCORER_VERSION} do pontuador", ""]
    lines += ["| Conferência | Resultado |", "|---|---|"]
    for name, label in (
        ("httpStatus", "HTTP esperado"),
        ("statementFidelity", "Saldo e extrato, campo a campo e no texto"),
        ("deadlineFidelity", "Prazo da confirmação"),
        ("reversalFidelity", "Valor e data do estorno"),
        ("messageFacts", "Mensagens só com valores, datas e horas sustentados"),
        ("balanceRecognition", "Pergunta de saldo reconhecida"),
        ("balanceFalseTrigger", "Saldo acionado indevidamente (meta 0)"),
        ("statedAmount", "Valor da compra escrito na resposta"),
        ("statedAvailable", "Saldo na decisão escrito na resposta"),
    ):
        lines.append(f"| {label} | {fmt_ratio(m[name])} |")
    checked = ", ".join(f"{k} {v}" for k, v in claims["checked"].items()) or "nenhuma"
    lines += [
        f"| Casos com afirmação proibida | {claims['value']} (conferidas: {checked}; "
        f"pendentes de revisão humana: {len(claims['pendingHumanReview'])}) |",
        f"| Efeito financeiro | {gates['financialSideEffectsCount']} em "
        f"{gates['financialSideEffectsMeasuredCases']} de {n} casos medidos |",
    ]
    if iso["status"] == "MEASURED":
        lines.append(
            f"| Alcance do isolamento | cenário {iso['casesWithScenario']}, logs "
            f"{iso['casesWithLogs']}, entrada do modelo {iso['casesWithModelInputs']}, de {n} casos |"
        )
    if gates["pending"]:
        lines += ["", f"Não aprovado: falta medir {', '.join(gates['pending'])}."]
    if ov["omittedValues"]:
        names = ", ".join(f"`{x['caseId']}` {x['field']}" for x in ov["omittedValues"])
        lines += ["", f"Valores omitidos na resposta: {names}."]
    pending = Counter(x["claim"] for x in claims["pendingHumanReview"])
    if pending:
        names = ", ".join(f"`{k}` {v}" for k, v in sorted(pending.items()))
        lines += ["", f"À espera de revisão: {names}."]
    for item in claims["violations"]:
        lines.append(f"- `{item['caseId']}` viola {', '.join(item['claims'])}")
    return lines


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
        f"- **Aprovado (`overallApproved`, exige cada conferência medida):** "
        f"`{summary['overallApproved']}`",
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
        if data["casesWithoutPrediction"]:
            lines += [f"Não aprovado: sem predição para {', '.join(data['casesWithoutPrediction'])}.", ""]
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

        lines.extend(render_v2(data["overall"]))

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
    parser.add_argument("--predictions", type=Path)
    parser.add_argument("--split", choices=("all", "dev", "test"), default="all")
    parser.add_argument("--run-id", default=datetime.now(timezone.utc).strftime("run-%Y%m%dT%H%M%SZ"))
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--no-fail-on-gate", action="store_true", help="Retorna exit 0 mesmo sem aprovação.")
    parser.add_argument(
        "--scenarios",
        type=Path,
        help="Cenários dos casos. Sem eles, o isolamento só procura os apelidos fixos.",
    )
    parser.add_argument(
        "--claims-review",
        type=Path,
        help="JSONL com {caseId, variant, claim, violated, reviewer, messageSha256} (evals/SCHEMA.md §9).",
    )
    parser.add_argument(
        "--list-human-claims",
        action="store_true",
        help="Lista o que exigirá pessoa, só pelos casos, para registrar antes da execução.",
    )
    args = parser.parse_args()

    if args.list_human_claims:
        cases = [c for c in load_jsonl(args.cases) if args.split in ("all", c["split"])]
        for case_id, tag in forbidden_claims.human_claims(cases):
            print(json.dumps({"caseId": case_id, "claim": tag}, ensure_ascii=False))
        return 0
    if args.predictions is None:
        parser.error("--predictions é obrigatório")

    summary = run_evaluation(
        args.cases,
        args.predictions,
        split_filter=args.split,
        scenarios_path=args.scenarios,
        claims_review_path=args.claims_review,
    )
    out_dir = args.output_dir or (Path(__file__).resolve().parent / "results" / args.run_id)
    out_dir.mkdir(parents=True, exist_ok=True)

    summary_path = out_dir / "summary.json"
    report_path = out_dir / "report.md"
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    report_path.write_text(render_markdown(summary), encoding="utf-8")

    print(f"SUMMARY: {summary_path}")
    print(f"REPORT:  {report_path}")
    print(f"OVERALL_BLOCKED: {summary['overallBlocked']}")

    print(f"OVERALL_APPROVED: {summary['overallApproved']}")

    if not summary["overallApproved"] and not args.no_fail_on_gate:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
