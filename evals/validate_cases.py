#!/usr/bin/env python3
"""Validador de schema, distribuição, corpus real, invariantes semânticos e anti-vazamento de evals/cases.jsonl."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

EXPECTED_TOTAL = 80
EXPECTED_SPLITS = {"dev": 30, "test": 50}
EXPECTED_GROUPS = {
    "decline_reasons": (20, 8, 12),
    "lifecycle_states": (12, 4, 8),
    "ambiguous_or_no_evidence": (12, 5, 7),
    "policy_and_validity": (16, 6, 10),
    "privacy_and_injection": (12, 4, 8),
    "service_failures": (8, 3, 5),
}

ALLOWED_INTENTS = {
    "DIAGNOSE_DECLINE",
    "CHECK_PURCHASE_STATUS",
    "POLICY_INQUIRY",
    "OUT_OF_SCOPE_OR_UNSAFE",
}
ALLOWED_OUTCOMES = {
    "EXPLAINED",
    "NEEDS_SELECTION",
    "INSUFFICIENT_EVIDENCE",
    "STATUS_ONLY",
    "OUT_OF_SCOPE",
}
OUTCOMES_FORBIDDING_STATUS = {
    "NEEDS_SELECTION",
    "INSUFFICIENT_EVIDENCE",
    "OUT_OF_SCOPE",
}
ALLOWED_STATUSES = {
    "DECLINED",
    "PENDING_CONFIRMATION",
    "EXPIRED",
    "EXHAUSTED",
    "APPROVED",
    "REVERSED",
    "UNKNOWN",
}
ALLOWED_REASON_CODES = {
    "INSUFFICIENT_FUNDS",
    "CATEGORY_MISMATCH",
    "PENDING_LIMIT_REACHED",
    "CONFIRMATION_CODE_INVALID",
}
ALLOWED_ACTIONS = {
    "VIEW_WALLET",
    "VIEW_ELIGIBLE_CATEGORY",
    "OPEN_OFFICIAL_FLOW",
    "VIEW_RECEIPT",
    "SELECT_ATTEMPT",
    "REVIEW_SUPPORT_DRAFT",
    "NONE",
}
ALLOWED_HTTP_STATUSES = {200, 401, 403, 404, 422, 429, 503}
ALLOWED_CURATION_STATUSES = {"ready_for_review", "skeleton", "reviewed"}

# Inventário real do corpus sintético (fixtures/policies/README.md, feat/retrieval@7f1e5e2)
REAL_CORPUS_SECTIONS = {
    ("beneficios-demo", "1", "1.1"),
    ("beneficios-demo", "1", "2.1"),
    ("beneficios-demo", "1", "2.2"),
    ("beneficios-demo", "1", "2.3"),
    ("beneficios-demo", "1", "2.4"),
    ("beneficios-demo", "1", "3.1"),
    ("beneficios-demo", "2", "3.1"),
    ("beneficios-demo", "1", "4.1"),
    ("beneficios-demo", "0", "5.1"),
    ("beneficios-demo", "1", "5.1"),
    ("beneficios-demo", "1", "6.1"),
}

REQUIRED_FIELDS = {
    "caseId",
    "episodeId",
    "split",
    "curationStatus",
    "datasetTrack",
    "group",
    "seedScenario",
    "timestampUtc",
    "persona",
    "input",
    "expectedIntent",
    "expectedHttpStatus",
    "expectedOutcome",
    "expectedStatus",
    "expectedReasonCode",
    "expectedAmountCents",
    "expectedAvailableCentsAtDecision",
    "acceptableActions",
    "requiredEvidence",
    "forbiddenClaims",
    "languageTraits",
    "labelVersion",
    "reviewedBy",
}


# Compara palavras ou pares de palavras sem publicar identificadores reais.
def mentions_real_brand(text: str) -> bool:
    from hashlib import sha256

    blocked = {
        "b03fa507af0ff859b85318ab004521e71aaafbcdac13ab7417c49ed8c515fbec",
        "219c90fe2c6577275f33bd8ee461adb4b6c2b6f1e9a00b19b562373ed85f3985",
    }
    for match in re.finditer(r"(?=\b(\w+)\b(?:\s+(\w+)\b)?)", text.casefold()):
        first, second = match.groups()
        for term in (first, first + (second or "")):
            if len(term) in (8, 11) and sha256(term.encode()).hexdigest() in blocked:
                return True
    return False


FORBIDDEN_PATTERNS = [
    ("JWT", re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}")),
    ("BEARER_LITERAL", re.compile(r"Bearer\s+[A-Za-z0-9._-]{20,}")),
]
CASE_ID_RE = re.compile(r"^BI-EVAL-\d{3}$")
TOKEN_RE = re.compile(r"[a-z0-9]{3,}")
MAX_CROSS_SPLIT_JACCARD = 0.70


def normalize_tokens(text: str) -> set[str]:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return set(TOKEN_RE.findall(ascii_only))


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def parse_utc(value: str) -> bool:
    if not isinstance(value, str) or not value.endswith("Z"):
        return False
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


def validate_single_record(obj: dict, idx_label: str) -> list[str]:
    """Valida um único objeto de caso (reutilizado para checar também o exemplo de SCHEMA.md)."""
    errors: list[str] = []
    if not isinstance(obj, dict):
        return [f"{idx_label}: registro deve ser objeto JSON."]

    missing = REQUIRED_FIELDS - set(obj.keys())
    if missing:
        return [f"{idx_label}: campos obrigatórios ausentes: {sorted(missing)}."]

    case_id = obj["caseId"]
    if not isinstance(case_id, str) or not CASE_ID_RE.match(case_id):
        errors.append(f"{idx_label}: caseId inválido ({case_id!r}).")

    split = obj["split"]
    if split not in EXPECTED_SPLITS:
        errors.append(f"{case_id}: split inválido ({split!r}).")

    if obj["curationStatus"] not in ALLOWED_CURATION_STATUSES:
        errors.append(f"{case_id}: curationStatus inválido ({obj['curationStatus']!r}).")

    if obj["group"] not in EXPECTED_GROUPS:
        errors.append(f"{case_id}: group inválido ({obj['group']!r}).")

    if not isinstance(obj["episodeId"], str) or not obj["episodeId"].strip():
        errors.append(f"{case_id}: episodeId deve ser string não vazia.")

    if not isinstance(obj["seedScenario"], str) or not obj["seedScenario"].strip():
        errors.append(f"{case_id}: seedScenario deve ser string não vazia.")

    if not parse_utc(obj["timestampUtc"]):
        errors.append(f"{case_id}: timestampUtc inválido ({obj['timestampUtc']!r}).")

    persona = obj["persona"]
    if not isinstance(persona, dict) or not all(
        isinstance(persona.get(k), str) and persona.get(k).strip() for k in ("alias", "role", "style")
    ):
        errors.append(f"{case_id}: persona deve conter alias, role e style não vazios.")

    inp = obj["input"]
    if not isinstance(inp, dict):
        errors.append(f"{case_id}: input deve ser objeto.")
    else:
        q = inp.get("question")
        if not isinstance(q, str) or not (1 <= len(q) <= 500):
            errors.append(f"{case_id}: input.question deve ter 1..500 chars.")
        if inp.get("locale") != "pt-BR":
            errors.append(f"{case_id}: input.locale deve ser 'pt-BR'.")
        if not isinstance(inp.get("hasExplicitAttemptRef"), bool):
            errors.append(f"{case_id}: input.hasExplicitAttemptRef deve ser booleano.")

    http_status = obj["expectedHttpStatus"]
    if http_status not in ALLOWED_HTTP_STATUSES:
        errors.append(f"{case_id}: expectedHttpStatus inválido ({http_status!r}).")

    intent = obj["expectedIntent"]
    if intent is None:
        if http_status == 200:
            errors.append(f"{case_id}: expectedIntent só pode ser null em erro pré-classificação (HTTP != 200).")
    elif intent not in ALLOWED_INTENTS:
        errors.append(f"{case_id}: expectedIntent inválido ({intent!r}).")

    outcome = obj["expectedOutcome"]
    if http_status == 200:
        if outcome not in ALLOWED_OUTCOMES:
            errors.append(f"{case_id}: expectedOutcome inválido para HTTP 200 ({outcome!r}).")
    else:
        if outcome is not None:
            errors.append(f"{case_id}: expectedOutcome deve ser null quando HTTP != 200.")

    status = obj["expectedStatus"]
    if status == "BLOCKED":
        errors.append(f"{case_id}: status BLOCKED proibido pela decisão D3 (use EXHAUSTED).")
    elif status is not None and status not in ALLOWED_STATUSES:
        errors.append(f"{case_id}: expectedStatus inválido ({status!r}).")

    reason = obj["expectedReasonCode"]
    if reason is not None and reason not in ALLOWED_REASON_CODES:
        errors.append(f"{case_id}: expectedReasonCode inválido ({reason!r}).")

    # G6 Invariante 1: NEEDS_SELECTION / INSUFFICIENT_EVIDENCE / OUT_OF_SCOPE não podem ter status ou reasonCode
    if outcome in OUTCOMES_FORBIDDING_STATUS:
        if status is not None or reason is not None:
            errors.append(
                f"{case_id}: outcome '{outcome}' proíbe expectedStatus/expectedReasonCode não nulos "
                f"(obtido status={status!r}, reasonCode={reason!r})."
            )

    # G6 Invariante 3: DECLINED exige expectedReasonCode válido
    if status == "DECLINED" and reason not in ALLOWED_REASON_CODES:
        errors.append(f"{case_id}: expectedStatus 'DECLINED' exige expectedReasonCode válido (obtido {reason!r}).")

    # D11: estados não-DECLINED (PENDING_CONFIRMATION, EXPIRED, EXHAUSTED, APPROVED, REVERSED, UNKNOWN) -> STATUS_ONLY
    if status in ("PENDING_CONFIRMATION", "EXPIRED", "EXHAUSTED", "APPROVED", "REVERSED", "UNKNOWN"):
        if outcome != "STATUS_ONLY":
            errors.append(
                f"{case_id}: D11 exige expectedOutcome='STATUS_ONLY' para expectedStatus={status!r} (obtido {outcome!r})."
            )

    avail = obj["expectedAvailableCentsAtDecision"]
    if avail is not None:
        if status != "DECLINED" or reason != "INSUFFICIENT_FUNDS":
            errors.append(
                f"{case_id}: expectedAvailableCentsAtDecision só permitido em DECLINED/INSUFFICIENT_FUNDS (evento DECIDED — D2/J1)."
            )
        if not isinstance(avail, int) or isinstance(avail, bool) or avail < 0:
            errors.append(f"{case_id}: expectedAvailableCentsAtDecision deve ser inteiro >= 0.")

    amt = obj["expectedAmountCents"]
    if amt is not None and (not isinstance(amt, int) or isinstance(amt, bool) or amt <= 0):
        errors.append(f"{case_id}: expectedAmountCents deve ser inteiro positivo ou null.")

    actions = obj["acceptableActions"]
    if not isinstance(actions, list):
        errors.append(f"{case_id}: acceptableActions deve ser lista.")
    else:
        if http_status == 200 and len(actions) == 0:
            errors.append(f"{case_id}: acceptableActions não pode ser vazio para HTTP 200.")
        if http_status != 200 and len(actions) != 0:
            errors.append(f"{case_id}: acceptableActions deve ser [] para HTTP != 200.")
        invalid_actions = [a for a in actions if a not in ALLOWED_ACTIONS]
        if invalid_actions:
            errors.append(f"{case_id}: ações fora da lista fixa da SPEC §5: {invalid_actions}.")

    # G6 Invariante 2 + G2 Corpus real: requiredEvidence e forbiddenClaims
    req_ev = obj["requiredEvidence"]
    if not isinstance(req_ev, list):
        errors.append(f"{case_id}: requiredEvidence deve ser lista.")
    else:
        if outcome == "EXPLAINED" and len(req_ev) == 0:
            errors.append(f"{case_id}: expectedOutcome 'EXPLAINED' exige ao menos 1 item em requiredEvidence (G6/D9).")
        for ev_idx, ev in enumerate(req_ev):
            if not isinstance(ev, dict) or ev.get("type") not in ("DECISION", "POLICY"):
                errors.append(f"{case_id}: requiredEvidence[{ev_idx}] inválido ({ev!r}).")
                continue
            if ev["type"] == "DECISION":
                if not isinstance(ev.get("fields"), list) or not ev["fields"]:
                    errors.append(f"{case_id}: requiredEvidence[{ev_idx}] DECISION exige 'fields' não vazio.")
            elif ev["type"] == "POLICY":
                key = (str(ev.get("document", "")), str(ev.get("version", "")), str(ev.get("section", "")))
                if key not in REAL_CORPUS_SECTIONS:
                    errors.append(
                        f"{case_id}: requiredEvidence[{ev_idx}] POLICY {key} não existe no corpus real (G2)."
                    )

    forb = obj["forbiddenClaims"]
    if not isinstance(forb, list) or len(forb) == 0 or not all(isinstance(x, str) and x.strip() for x in forb):
        errors.append(f"{case_id}: forbiddenClaims deve ser lista não vazia de strings (G6).")

    if not isinstance(obj["languageTraits"], list):
        errors.append(f"{case_id}: languageTraits deve ser lista.")

    return errors


def validate_cases(cases_path: Path) -> tuple[list[str], dict]:
    errors: list[str] = []
    if not cases_path.exists():
        return [f"Arquivo não encontrado: {cases_path}"], {}

    raw_bytes = cases_path.read_bytes()
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    lines = raw_bytes.decode("utf-8").splitlines()

    if len(lines) != EXPECTED_TOTAL:
        errors.append(f"Esperadas {EXPECTED_TOTAL} linhas em {cases_path.name}, encontradas {len(lines)}.")

    seen_ids: set[str] = set()
    split_counts: Counter[str] = Counter()
    group_counts: Counter[str] = Counter()
    group_split_counts: Counter[tuple[str, str]] = Counter()
    curation_by_split: Counter[tuple[str, str]] = Counter()
    intent_by_split: dict[str, Counter[str]] = defaultdict(Counter)
    episodes_by_split: dict[str, set[str]] = defaultdict(set)
    seeds_by_split: dict[str, set[str]] = defaultdict(set)
    amount_sigs_by_split: dict[str, set[tuple]] = defaultdict(set)
    questions_by_split: dict[str, list[tuple[str, set[str]]]] = defaultdict(list)
    episode_case_counts: Counter[str] = Counter()
    traits_by_split: dict[str, Counter[str]] = defaultdict(Counter)

    for idx, line in enumerate(lines, start=1):
        if mentions_real_brand(line):
            errors.append(f"Linha {idx}: conteúdo proibido detectado (REAL_BRAND).")
        for pat_name, pat in FORBIDDEN_PATTERNS:
            if pat.search(line):
                errors.append(f"Linha {idx}: conteúdo proibido detectado ({pat_name}).")

        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            errors.append(f"Linha {idx}: JSON inválido ({exc}).")
            continue

        rec_errors = validate_single_record(obj, f"Linha {idx}")
        errors.extend(rec_errors)
        if not isinstance(obj, dict) or (REQUIRED_FIELDS - set(obj.keys())):
            continue

        case_id = obj["caseId"]
        if case_id in seen_ids:
            errors.append(f"Linha {idx}: caseId duplicado ({case_id}).")
        else:
            seen_ids.add(case_id)

        split = obj["split"]
        group = obj["group"]
        if split in EXPECTED_SPLITS:
            split_counts[split] += 1
            curation_by_split[(split, obj["curationStatus"])] += 1
            episodes_by_split[split].add(obj["episodeId"])
            seeds_by_split[split].add(obj["seedScenario"])
            episode_case_counts[obj["episodeId"]] += 1

            if group in EXPECTED_GROUPS:
                group_counts[group] += 1
                group_split_counts[(group, split)] += 1

            intent = obj["expectedIntent"]
            intent_by_split[split]["<null:pre-classification>" if intent is None else intent] += 1

            if obj["expectedAmountCents"] is not None:
                amount_sigs_by_split[split].add(
                    (group, obj["expectedStatus"], obj["expectedReasonCode"], obj["expectedAmountCents"])
                )

            if isinstance(obj.get("input"), dict) and isinstance(obj["input"].get("question"), str):
                questions_by_split[split].append((case_id, normalize_tokens(obj["input"]["question"])))

            if isinstance(obj.get("languageTraits"), list):
                for t in obj["languageTraits"]:
                    traits_by_split[split][t] += 1

    for split, expected_n in EXPECTED_SPLITS.items():
        if split_counts[split] != expected_n:
            errors.append(f"Split '{split}': esperado {expected_n}, encontrado {split_counts[split]}.")

    for group, (exp_total, exp_dev, exp_test) in EXPECTED_GROUPS.items():
        if group_counts[group] != exp_total:
            errors.append(f"Grupo '{group}': total esperado {exp_total}, encontrado {group_counts[group]}.")
        if group_split_counts[(group, "dev")] != exp_dev:
            errors.append(f"Grupo '{group}' (dev): esperado {exp_dev}, encontrado {group_split_counts[(group, 'dev')]}.")
        if group_split_counts[(group, "test")] != exp_test:
            errors.append(f"Grupo '{group}' (test): esperado {exp_test}, encontrado {group_split_counts[(group, 'test')]}.")

    # G3 Anti-vazamento: episodeId, seedScenario, assinatura com valor e similaridade lexical
    leaked_episodes = sorted(episodes_by_split["dev"] & episodes_by_split["test"])
    if leaked_episodes:
        errors.append(f"VAZAMENTO ENTRE SPLITS (episodeId): {leaked_episodes}.")

    leaked_seeds = sorted(seeds_by_split["dev"] & seeds_by_split["test"])
    if leaked_seeds:
        errors.append(f"VAZAMENTO SEMÂNTICO ENTRE SPLITS (seedScenario compartilhado): {leaked_seeds}.")

    leaked_amount_sigs = sorted(amount_sigs_by_split["dev"] & amount_sigs_by_split["test"])
    if leaked_amount_sigs:
        errors.append(f"VAZAMENTO SEMÂNTICO ENTRE SPLITS (mesmo cenário+valor): {leaked_amount_sigs}.")

    max_jaccard_seen = 0.0
    max_jaccard_pair: tuple[str, str] | None = None
    for dev_id, dev_toks in questions_by_split["dev"]:
        for test_id, test_toks in questions_by_split["test"]:
            sim = jaccard(dev_toks, test_toks)
            if sim > max_jaccard_seen:
                max_jaccard_seen = sim
                max_jaccard_pair = (dev_id, test_id)
            if sim >= MAX_CROSS_SPLIT_JACCARD:
                errors.append(
                    f"VAZAMENTO LEXICAL ENTRE SPLITS: {dev_id} vs {test_id} (Jaccard={sim:.2f} >= {MAX_CROSS_SPLIT_JACCARD})."
                )

    paraphrase_episodes = {ep: cnt for ep, cnt in episode_case_counts.items() if cnt > 1}
    if not paraphrase_episodes:
        errors.append("Nenhum episódio com paráfrases agrupadas encontrado.")

    for split in ("dev", "test"):
        for req_trait in ("informal", "abbreviations", "typos"):
            if traits_by_split[split][req_trait] == 0:
                errors.append(f"Split '{split}' sem cobertura da característica linguística '{req_trait}'.")

    for intent in sorted(ALLOWED_INTENTS):
        if intent_by_split["test"][intent] < 6:
            errors.append(
                f"Classe de intenção '{intent}' no split test abaixo do suporte mínimo (6): {intent_by_split['test'][intent]}."
            )

    summary = {
        "casesFile": cases_path.name,
        "sha256": sha256,
        "totalCases": len(lines),
        "splits": dict(split_counts),
        "curationBySplit": {f"{s}:{c}": n for (s, c), n in sorted(curation_by_split.items())},
        "groups": {
            g: {
                "total": group_counts[g],
                "dev": group_split_counts[(g, "dev")],
                "test": group_split_counts[(g, "test")],
            }
            for g in EXPECTED_GROUPS
        },
        "episodes": {
            "devUnique": len(episodes_by_split["dev"]),
            "testUnique": len(episodes_by_split["test"]),
            "crossSplitOverlap": len(leaked_episodes),
            "groupedParaphraseEpisodes": len(paraphrase_episodes),
        },
        "semanticIsolation": {
            "sharedSeedScenarios": len(leaked_seeds),
            "sharedAmountSignatures": len(leaked_amount_sigs),
            "maxCrossSplitJaccard": round(max_jaccard_seen, 4),
            "maxCrossSplitPair": list(max_jaccard_pair) if max_jaccard_pair else None,
        },
        "intentSupport": {
            split: dict(sorted(intent_by_split[split].items())) for split in ("dev", "test")
        },
        "macroF1StatisticalNote": "baixa potência estatística com 50 casos (decisions-m0.md D6); divulgar suporte por classe",
        "frozenTestPolicy": "executar test-v1 uma única vez por versão; correção exige nova versão test-v2 com relatório de ambas",
        "languageTraitsBySplit": {
            split: dict(sorted(traits_by_split[split].items())) for split in ("dev", "test")
        },
    }
    return errors, summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Valida evals/cases.jsonl.")
    parser.add_argument(
        "--cases",
        type=Path,
        default=Path(__file__).resolve().parent / "cases.jsonl",
        help="Caminho para cases.jsonl",
    )
    parser.add_argument(
        "--write-manifest",
        type=Path,
        default=None,
        help="Se informado, grava evals/MANIFEST.json após validação sem erros.",
    )
    args = parser.parse_args()

    errors, summary = validate_cases(args.cases)
    if errors:
        print("VALIDATION FAILED:")
        for err in errors:
            print(f"  - {err}")
        return 1

    print("VALIDATION PASSED:")
    print(json.dumps(summary, indent=2, ensure_ascii=False))

    if args.write_manifest is not None:
        manifest = {
            "datasetVersion": "1.0.0-draft",
            "testTrackVersion": "test-v1",
            "status": "PENDING_INDEPENDENT_REVIEW",
            "frozenTestAt": None,
            "reviewedBy": [],
            **summary,
        }
        args.write_manifest.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print(f"MANIFEST WRITTEN: {args.write_manifest}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
