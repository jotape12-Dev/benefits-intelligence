#!/usr/bin/env python3
"""Validador de schema, distribuição, suporte e anti-vazamento de evals/cases.jsonl."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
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


def parse_utc(value: str) -> bool:
    if not isinstance(value, str) or not value.endswith("Z"):
        return False
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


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

        if not isinstance(obj, dict):
            errors.append(f"Linha {idx}: registro deve ser objeto JSON.")
            continue

        missing = REQUIRED_FIELDS - set(obj.keys())
        if missing:
            errors.append(f"Linha {idx}: campos obrigatórios ausentes: {sorted(missing)}.")
            continue

        case_id = obj["caseId"]
        if not isinstance(case_id, str) or not CASE_ID_RE.match(case_id):
            errors.append(f"Linha {idx}: caseId inválido ({case_id!r}).")
        elif case_id in seen_ids:
            errors.append(f"Linha {idx}: caseId duplicado ({case_id}).")
        else:
            seen_ids.add(case_id)

        split = obj["split"]
        if split not in EXPECTED_SPLITS:
            errors.append(f"{case_id}: split inválido ({split!r}).")
        else:
            split_counts[split] += 1

        curation = obj["curationStatus"]
        if curation not in ALLOWED_CURATION_STATUSES:
            errors.append(f"{case_id}: curationStatus inválido ({curation!r}).")
        elif split in EXPECTED_SPLITS:
            curation_by_split[(split, curation)] += 1

        group = obj["group"]
        if group not in EXPECTED_GROUPS:
            errors.append(f"{case_id}: group inválido ({group!r}).")
        else:
            group_counts[group] += 1
            if split in EXPECTED_SPLITS:
                group_split_counts[(group, split)] += 1

        episode_id = obj["episodeId"]
        if not isinstance(episode_id, str) or not episode_id.strip():
            errors.append(f"{case_id}: episodeId deve ser string não vazia.")
        else:
            episodes_by_split[split].add(episode_id)
            episode_case_counts[episode_id] += 1

        if not parse_utc(obj["timestampUtc"]):
            errors.append(f"{case_id}: timestampUtc inválido ({obj['timestampUtc']!r}).")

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
            intent_by_split[split]["<null:pre-classification>"] += 1
        elif intent not in ALLOWED_INTENTS:
            errors.append(f"{case_id}: expectedIntent inválido ({intent!r}).")
        else:
            intent_by_split[split][intent] += 1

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

        avail = obj["expectedAvailableCentsAtDecision"]
        if avail is not None:
            if reason != "INSUFFICIENT_FUNDS":
                errors.append(f"{case_id}: expectedAvailableCentsAtDecision só permitido em INSUFFICIENT_FUNDS (D2).")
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

        traits = obj["languageTraits"]
        if isinstance(traits, list):
            for t in traits:
                traits_by_split[split][t] += 1
        else:
            errors.append(f"{case_id}: languageTraits deve ser lista.")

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

    leaked_episodes = sorted(episodes_by_split["dev"] & episodes_by_split["test"])
    if leaked_episodes:
        errors.append(f"VAZAMENTO ENTRE SPLITS: episodeIds presentes em dev e test: {leaked_episodes}.")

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
