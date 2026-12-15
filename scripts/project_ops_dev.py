"""Gera projeções operacionais exclusivamente do dev, sem executar avaliação."""

import argparse
import hashlib
import json
from pathlib import Path

from app.operations import (
    classify_report,
    cluster_reports,
    cluster_to_ops_record,
    load_reports,
    load_units,
    write_ops_alerts_jsonl,
)


def project(root: Path, out: Path) -> None:
    data = root / "fixtures/m6"
    manifest = json.loads((data / "MANIFEST.json").read_text())
    for name in ("reports.jsonl", "reports_labels.jsonl"):
        if hashlib.sha256((data / name).read_bytes()).hexdigest() != manifest["sha256"][name]:
            raise ValueError("Fixture divergente")
    # Os rótulos só selecionam IDs de desenvolvimento. Nenhuma classe esperada é usada.
    ids = {
        r["reportId"]
        for r in map(json.loads, (data / "reports_labels.jsonl").read_text().splitlines())
        if r["split"] == "dev"
    }
    units = load_units(root / "fixtures/m5/units.json")
    classified = [
        classify_report(r, units)
        for r in load_reports(data / "reports.jsonl")
        if r.report_id in ids
    ]
    if len(classified) != 66 or {r.report_id for r in classified} != ids:
        raise ValueError("Desenvolvimento incompleto")
    groups = [g for g in cluster_reports(classified) if g.effective_distinct_count >= 2]
    records = [cluster_to_ops_record(g, units[g.merchant_id]) for g in groups]
    membership = {
        rid: record["id"] for g, record in zip(groups, records, strict=True) for rid in g.report_ids
    }
    out.mkdir(parents=True, exist_ok=True)
    write_ops_alerts_jsonl(records, out / "groups.jsonl")
    rows = [
        dict(
            reportId=r.report_id,
            alertId=membership.get(r.report_id),
            suggestedClass=r.report_class,
            merchantId=r.resolved_merchant_id,
            needsUnitConfirmation=r.needs_unit_confirmation,
            candidateMerchantIds=r.candidate_merchant_ids,
        )
        for r in classified
    ]
    (out / "review.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    print(f"Dev somente: {len(rows)} relatos, {len(records)} grupos. Sem avaliação.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    project(args.root, args.out)
