#!/usr/bin/env python3
"""Validador de integridade, anti-vazamento e cobertura dos rótulos de relatos M6."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

EXPECTED_M5_AGGREGATES_SHA256 = "66e4ee60c66ab57c9a9fc1242928c0fd16fa5bf3b81754cb3691f6508a472695"
ALLOWED_CLASSES = {"aceitacao", "terminal", "categoria", "cadastro", "acesso", "outros"}
ALLOWED_RELATIONS = {"DUPLICATE", "SAME_EPISODE", "DIFFERENT"}
ALLOWED_AMBIGUITY = {"UNAMBIGUOUS", "AMBIGUOUS_NAME", "NO_UNIT"}
FORBIDDEN_IN_INPUT_REPORTS = {
    "expectedClass",
    "episodeId",
    "split",
    "relation",
    "ambiguityType",
    "incidentId",
    "incidentType",
    "label",
    "ownerId",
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




def validate_m6(m5_dir: Path, m6_dir: Path) -> tuple[list[str], dict]:
    errors: list[str] = []

    m5_manifest = json.loads((m5_dir / "MANIFEST.json").read_text(encoding="utf-8"))
    agg_sha = m5_manifest["sha256"]["aggregates.jsonl"]
    if agg_sha != EXPECTED_M5_AGGREGATES_SHA256:
        errors.append(f"SHA-256 de M5 aggregates.jsonl alterado: {agg_sha}")

    units = json.loads((m5_dir / "units.json").read_text(encoding="utf-8"))
    known_merchants = {u["merchantId"] for u in units}

    reports_raw = (m6_dir / "reports.jsonl").read_text(encoding="utf-8")
    if mentions_real_brand(reports_raw):
        errors.append("reports.jsonl contém marca proibida.")
    reports = [json.loads(l) for l in reports_raw.splitlines() if l.strip()]
    labels = [json.loads(l) for l in (m6_dir / "reports_labels.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    pairs = [json.loads(l) for l in (m6_dir / "report_pairs_labels.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]

    rep_ids = {r["reportId"] for r in reports}
    lbl_by_id = {l["reportId"]: l for l in labels}

    if len(reports) != len(rep_ids):
        errors.append("reportIds duplicados em reports.jsonl.")
    if rep_ids != set(lbl_by_id.keys()):
        errors.append("reports.jsonl e reports_labels.jsonl não têm correspondência 1-para-1.")

    for idx, r in enumerate(reports, start=1):
        bad = FORBIDDEN_IN_INPUT_REPORTS & set(r.keys())
        if bad:
            errors.append(f"reports.jsonl:{idx} contém chaves proibidas de rótulo/PII: {sorted(bad)}")

    episodes_by_split: dict[str, set[str]] = defaultdict(set)
    classes_by_split: dict[str, Counter[str]] = defaultdict(Counter)
    for l in labels:
        sp = l.get("split")
        cls = l.get("expectedClass")
        amb = l.get("ambiguityType")
        if sp not in ("dev", "test"):
            errors.append(f"{l['reportId']}: split inválido {sp!r}")
        if cls not in ALLOWED_CLASSES:
            errors.append(f"{l['reportId']}: expectedClass inválida {cls!r}")
        if amb not in ALLOWED_AMBIGUITY:
            errors.append(f"{l['reportId']}: ambiguityType inválido {amb!r}")
        mid = l.get("expectedMerchantId")
        if amb == "UNAMBIGUOUS" and mid not in known_merchants:
            errors.append(f"{l['reportId']}: UNAMBIGUOUS exige expectedMerchantId válido.")
        if amb in ("AMBIGUOUS_NAME", "NO_UNIT") and mid is not None:
            errors.append(f"{l['reportId']}: {amb} exige expectedMerchantId=null.")
        if sp in ("dev", "test"):
            episodes_by_split[sp].add(l["episodeId"])
            classes_by_split[sp][cls] += 1

    leaked_eps = sorted(episodes_by_split["dev"] & episodes_by_split["test"])
    if leaked_eps:
        errors.append(f"VAZAMENTO ENTRE SPLITS (episodeId): {leaked_eps}")

    for sp in ("dev", "test"):
        missing_cls = sorted(ALLOWED_CLASSES - set(classes_by_split[sp].keys()))
        if missing_cls:
            errors.append(f"Split {sp} sem cobertura das classes: {missing_cls}")

    if len(pairs) < 60:
        errors.append(f"Esperados >= 60 pares em report_pairs_labels.jsonl, encontrados {len(pairs)}.")

    rel_counts: Counter[str] = Counter()
    cat_counts: Counter[str] = Counter()
    for p in pairs:
        a, b = p["reportIdA"], p["reportIdB"]
        if a not in lbl_by_id or b not in lbl_by_id:
            errors.append(f"{p['pairId']}: reportId inexistente ({a}, {b})")
            continue
        if lbl_by_id[a]["split"] != p["split"] or lbl_by_id[b]["split"] != p["split"]:
            errors.append(f"{p['pairId']}: par cruza splits dev/test!")
        if p["relation"] not in ALLOWED_RELATIONS:
            errors.append(f"{p['pairId']}: relation inválida {p['relation']!r}")
        rel_counts[p["relation"]] += 1
        cat_counts[p["pairCategory"]] += 1

    for req_rel in ALLOWED_RELATIONS:
        if rel_counts[req_rel] == 0:
            errors.append(f"Nenhuma ocorrência da relação {req_rel} nos pares.")
    for req_cat in ("copied_duplicate", "similar_name_different_unit", "no_unit_different"):
        if cat_counts[req_cat] == 0:
            errors.append(f"Nenhuma ocorrência da categoria de par {req_cat}.")

    summary = {
        "status": "PASSED" if not errors else "FAILED",
        "m5AggregatesSha256": agg_sha,
        "reports": len(reports),
        "episodesOverlap": len(leaked_eps),
        "classesBySplit": {s: dict(sorted(classes_by_split[s].items())) for s in ("dev", "test")},
        "pairsTotal": len(pairs),
        "pairRelations": dict(sorted(rel_counts.items())),
        "pairCategories": dict(sorted(cat_counts.items())),
    }
    return errors, summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Valida rótulos e pares de relatos M6.")
    parser.add_argument("--m5-dir", type=Path, default=Path(__file__).resolve().parent.parent / "fixtures" / "m5")
    parser.add_argument("--m6-dir", type=Path, default=Path(__file__).resolve().parent.parent / "fixtures" / "m6")
    args = parser.parse_args()

    errors, summary = validate_m6(args.m5_dir, args.m6_dir)
    if errors:
        print("M6 VALIDATION FAILED:")
        for e in errors:
            print(f"  - {e}")
        return 1
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
