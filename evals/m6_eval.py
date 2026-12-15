"""Avalia o split escolhido sem entregar rótulos ao classificador ou agrupador."""

import argparse
import hashlib
import json
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

from app.operations import (
    classify_report,
    cluster_reports,
    cluster_to_ops_record,
    load_reports,
    load_units,
    write_ops_alerts_jsonl,
)

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "fixtures/m6"


def scores(tp: int, fp: int, fn: int) -> dict[str, Any]:
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "support": tp + fn,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
        "f1": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None,
    }


def split_rows(filename: str, split: str) -> list[dict[str, Any]]:
    with (DATA / filename).open(encoding="utf-8") as f:
        return [r for r in map(json.loads, f) if r["split"] == split]


def evaluate(split: str, out: Path) -> dict[str, Any]:
    manifest = json.loads((DATA / "MANIFEST.json").read_text())
    for name, digest in manifest["sha256"].items():
        if hashlib.sha256((DATA / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Hash divergente em {name}")
    labels = {r["reportId"]: r for r in split_rows("reports_labels.jsonl", split)}
    units = load_units(ROOT / "fixtures/m5/units.json")
    reports = [r for r in load_reports(DATA / "reports.jsonl") if r.report_id in labels]
    classified = {r.report_id: classify_report(r, units) for r in reports}
    if not labels or classified.keys() != labels.keys():
        raise ValueError("Split vazio ou incompleto")
    groups = cluster_reports(list(classified.values()))
    membership = {rid: g.cluster_id for g in groups for rid in g.report_ids}
    exported = write_ops_alerts_jsonl(
        [
            cluster_to_ops_record(g, units[g.merchant_id])
            for g in groups
            if g.effective_distinct_count >= 2
        ],
        out / "groups.jsonl",
    )
    confusion = Counter((r["expectedClass"], classified[k].report_class) for k, r in labels.items())
    classes = {}
    for name in sorted({r["expectedClass"] for r in labels.values()}):
        classes[name] = scores(
            confusion[name, name],
            sum(n for (a, b), n in confusion.items() if a != name and b == name),
            sum(n for (a, b), n in confusion.items() if a == name and b != name),
        )
    pairs = split_rows("report_pairs_labels.jsonl", split)
    table: Counter[tuple[bool, bool]] = Counter()
    relations: Counter[str] = Counter()
    hits: Counter[str] = Counter()
    for p in pairs:
        a, b = p["reportIdA"], p["reportIdB"]
        if a not in labels or b not in labels:
            raise ValueError("Par entre splits")
        rel = p["relation"]
        predicted = a in membership and membership[a] == membership.get(b)
        actual = rel in ("SAME_EPISODE", "DUPLICATE")
        table[actual, predicted] += 1
        relations[rel] += 1
        hits[rel] += int(actual == predicted)
    return {
        "version": manifest["datasetVersion"],
        "split": split,
        "sha": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "n": len(labels),
        "correct": sum(n for (a, b), n in confusion.items() if a == b),
        "macroF1": sum(c["f1"] for c in classes.values()) / len(classes),
        "classes": classes,
        "unitCorrect": sum(
            classified[k].resolved_merchant_id == r["expectedMerchantId"] for k, r in labels.items()
        ),
        "awaitingConfirmation": sum(c.needs_unit_confirmation for c in classified.values()),
        "clusters": len(groups),
        "exported": exported,
        "pairs": {
            **scores(table[True, True], table[False, True], table[True, False]),
            "tn": table[False, False],
            "n": len(pairs),
            "correctByRelation": {rel: [hits[rel], n] for rel, n in relations.items()},
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("dev", "test"), default="dev")
    parser.add_argument("--allow-frozen-test", action="store_true")
    args = parser.parse_args()
    if args.split == "test" and not args.allow_frozen_test:
        parser.error("Test congelado requer --allow-frozen-test")
    out = ROOT / ".local" / f"m6-{args.split}"
    out.mkdir(parents=True, exist_ok=args.split == "dev")
    result = evaluate(args.split, out)
    text = json.dumps(result, indent=2, ensure_ascii=False)
    (out / "metrics.json").write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
