#!/usr/bin/env python3
"""Validador endurecido (M6-1 e M6-2) dos rótulos e pares de relatos M6."""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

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


TOKEN_RE = re.compile(r"[a-z0-9]{3,}")
MAX_CROSS_SPLIT_JACCARD = 0.70
MAX_COPIED_DUPLICATE_RATIO = 0.30
MIN_UNIQUE_TEXTS_PER_CLASS = 8
MIN_SAME_EPISODE_PARAPHRASE_PER_SPLIT = 15
MIN_AMBIGUOUS_PER_SPLIT = 4


def normalize_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(re.findall(r"[a-z0-9]+", ascii_only))


def normalize_tokens(text: str) -> set[str]:
    return set(TOKEN_RE.findall(normalize_text(text)))


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def validate_m6(m5_dir: Path, m6_dir: Path) -> tuple[list[str], dict[str, Any]]:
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
    reports = [json.loads(line) for line in reports_raw.splitlines() if line.strip()]
    labels = [
        json.loads(line)
        for line in (m6_dir / "reports_labels.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    pairs = [
        json.loads(line)
        for line in (m6_dir / "report_pairs_labels.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    rep_by_id = {r["reportId"]: r for r in reports}
    lbl_by_id = {lbl["reportId"]: lbl for lbl in labels}

    if len(reports) != len(rep_by_id):
        errors.append("reportIds duplicados em reports.jsonl.")
    if set(rep_by_id.keys()) != set(lbl_by_id.keys()):
        errors.append("reports.jsonl e reports_labels.jsonl não têm correspondência 1-para-1.")

    for idx, r in enumerate(reports, start=1):
        bad = FORBIDDEN_IN_INPUT_REPORTS & set(r.keys())
        if bad:
            errors.append(
                f"reports.jsonl:{idx} contém chaves proibidas de rótulo/PII: {sorted(bad)}"
            )

    episodes_by_split: dict[str, set[str]] = defaultdict(set)
    classes_by_split: dict[str, Counter[str]] = defaultdict(Counter)
    unique_texts_by_split_class: dict[str, dict[str, set[str]]] = defaultdict(
        lambda: defaultdict(set)
    )
    amb_by_split: dict[str, Counter[str]] = defaultdict(Counter)
    norm_texts_by_split: dict[str, set[str]] = defaultdict(set)
    tokens_by_split: dict[str, list[tuple[str, set[str]]]] = defaultdict(list)

    for lbl in labels:
        rid = lbl["reportId"]
        sp = lbl.get("split")
        cls = lbl.get("expectedClass")
        amb = lbl.get("ambiguityType")
        if sp not in ("dev", "test"):
            errors.append(f"{rid}: split inválido {sp!r}")
            continue
        if cls not in ALLOWED_CLASSES:
            errors.append(f"{rid}: expectedClass inválida {cls!r}")
        if amb not in ALLOWED_AMBIGUITY:
            errors.append(f"{rid}: ambiguityType inválido {amb!r}")
        mid = lbl.get("expectedMerchantId")
        if amb == "UNAMBIGUOUS" and mid not in known_merchants:
            errors.append(f"{rid}: UNAMBIGUOUS exige expectedMerchantId válido.")
        if amb in ("AMBIGUOUS_NAME", "NO_UNIT") and mid is not None:
            errors.append(f"{rid}: {amb} exige expectedMerchantId=null.")

        episodes_by_split[sp].add(lbl["episodeId"])
        classes_by_split[sp][cls] += 1
        amb_by_split[sp][amb] += 1
        txt = rep_by_id[rid]["text"]
        norm = normalize_text(txt)
        unique_texts_by_split_class[sp][cls].add(norm)
        norm_texts_by_split[sp].add(norm)
        tokens_by_split[sp].append((rid, normalize_tokens(txt)))

    # M6-1: anti-vazamento de episódio, texto exato e similaridade lexical entre dev e test
    leaked_eps = sorted(episodes_by_split["dev"] & episodes_by_split["test"])
    if leaked_eps:
        errors.append(f"VAZAMENTO ENTRE SPLITS (episodeId): {leaked_eps}")

    exact_text_overlap = sorted(norm_texts_by_split["dev"] & norm_texts_by_split["test"])
    if exact_text_overlap:
        errors.append(
            f"M6-1 VAZAMENTO DE TEXTO EXATO ENTRE SPLITS "
            f"({len(exact_text_overlap)}): {exact_text_overlap[:5]}"
        )

    max_jaccard = 0.0
    max_jaccard_pair: tuple[str, str] | None = None
    for d_id, d_toks in tokens_by_split["dev"]:
        for t_id, t_toks in tokens_by_split["test"]:
            sim = jaccard(d_toks, t_toks)
            if sim > max_jaccard:
                max_jaccard = sim
                max_jaccard_pair = (d_id, t_id)
            if sim >= MAX_CROSS_SPLIT_JACCARD:
                errors.append(
                    f"M6-1 VAZAMENTO LEXICAL: {d_id} vs {t_id} "
                    f"(Jaccard={sim:.2f} >= {MAX_CROSS_SPLIT_JACCARD})"
                )

    # M6-2: cobertura e diversidade de textos únicos e ambiguidade por split
    for sp in ("dev", "test"):
        for cls in sorted(ALLOWED_CLASSES):
            n_uniq = len(unique_texts_by_split_class[sp][cls])
            if n_uniq < MIN_UNIQUE_TEXTS_PER_CLASS:
                errors.append(
                    f"M6-2 Split {sp} classe {cls}: apenas {n_uniq} textos "
                    f"únicos (mínimo {MIN_UNIQUE_TEXTS_PER_CLASS})."
                )
        if amb_by_split[sp]["AMBIGUOUS_NAME"] < MIN_AMBIGUOUS_PER_SPLIT:
            errors.append(
                f"M6-2 Split {sp}: apenas {amb_by_split[sp]['AMBIGUOUS_NAME']} "
                f"AMBIGUOUS_NAME (mínimo {MIN_AMBIGUOUS_PER_SPLIT})."
            )

    if len(pairs) < 60:
        errors.append(
            f"Esperados >= 60 pares em report_pairs_labels.jsonl, encontrados {len(pairs)}."
        )

    rel_counts: Counter[str] = Counter()
    cat_counts: Counter[str] = Counter()
    cat_by_split: dict[str, Counter[str]] = defaultdict(Counter)
    pairs_by_split: Counter[str] = Counter()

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
        cat_by_split[p["split"]][p["pairCategory"]] += 1
        pairs_by_split[p["split"]] += 1

    for req_rel in ALLOWED_RELATIONS:
        if rel_counts[req_rel] == 0:
            errors.append(f"Nenhuma ocorrência da relação {req_rel} nos pares.")
    for req_cat in (
        "copied_duplicate",
        "same_episode_paraphrase",
        "similar_name_different_unit",
        "no_unit_different",
    ):
        if cat_counts[req_cat] == 0:
            errors.append(f"Nenhuma ocorrência da categoria de par {req_cat}.")

    # M6-2: >= 15 same_episode_paraphrase por split e copied_duplicate <= 30%
    for sp in ("dev", "test"):
        n_para = cat_by_split[sp]["same_episode_paraphrase"]
        if n_para < MIN_SAME_EPISODE_PARAPHRASE_PER_SPLIT:
            errors.append(
                f"M6-2 Split {sp}: apenas {n_para} pares same_episode_paraphrase "
                f"(mínimo {MIN_SAME_EPISODE_PARAPHRASE_PER_SPLIT})."
            )
        if pairs_by_split[sp] > 0:
            dup_ratio_sp = cat_by_split[sp]["copied_duplicate"] / pairs_by_split[sp]
            if dup_ratio_sp > MAX_COPIED_DUPLICATE_RATIO:
                errors.append(
                    f"M6-2 Split {sp}: copied_duplicate={dup_ratio_sp:.2%} excede "
                    f"teto de {MAX_COPIED_DUPLICATE_RATIO:.0%}."
                )

    dup_ratio_total = cat_counts["copied_duplicate"] / len(pairs) if pairs else 0.0
    if dup_ratio_total > MAX_COPIED_DUPLICATE_RATIO:
        errors.append(
            f"M6-2 Total: copied_duplicate={dup_ratio_total:.2%} excede "
            f"teto de {MAX_COPIED_DUPLICATE_RATIO:.0%}."
        )

    summary = {
        "status": "PASSED" if not errors else "FAILED",
        "m5AggregatesSha256": agg_sha,
        "reports": len(reports),
        "splits": {s: sum(classes_by_split[s].values()) for s in ("dev", "test")},
        "episodesOverlap": len(leaked_eps),
        "exactTextOverlap": len(exact_text_overlap),
        "maxCrossSplitJaccard": round(max_jaccard, 4),
        "maxCrossSplitPair": list(max_jaccard_pair) if max_jaccard_pair else None,
        "uniqueTextsPerClassBySplit": {
            s: {c: len(unique_texts_by_split_class[s][c]) for c in sorted(ALLOWED_CLASSES)}
            for s in ("dev", "test")
        },
        "ambiguityBySplit": {s: dict(sorted(amb_by_split[s].items())) for s in ("dev", "test")},
        "pairsTotal": len(pairs),
        "copiedDuplicateRatio": round(dup_ratio_total, 4),
        "pairRelations": dict(sorted(rel_counts.items())),
        "pairCategoriesBySplit": {
            s: dict(sorted(cat_by_split[s].items())) for s in ("dev", "test")
        },
    }
    return errors, summary


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Valida rótulos e pares de relatos M6 (M6-1/M6-2)."
    )
    parser.add_argument(
        "--m5-dir", type=Path, default=Path(__file__).resolve().parent.parent / "fixtures" / "m5"
    )
    parser.add_argument(
        "--m6-dir", type=Path, default=Path(__file__).resolve().parent.parent / "fixtures" / "m6"
    )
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
