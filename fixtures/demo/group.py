"""Demonstração de integração, NÃO é avaliação. Executar com o módulo do Vitral."""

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


# A projeção fornecida pelo Vitral é a lista fechada de IDs de desenvolvimento.
def verified(path: str, digest: str) -> Path:
    source = Path(path)
    if hashlib.sha256(source.read_bytes()).hexdigest() != digest:
        raise ValueError(f"Entrada sintética divergente: {path}")
    return source


projection = verified(
    ".local/dev-review.jsonl", "c37b50a4df08c199ea04d7e67e9bf9eb24c7594090b4a96781d5ae501717256a"
)
fixture = verified(
    "fixtures/m6/reports.jsonl", "4db6f3c19afdf19521c3efc4c9f67aa1f7626b94757776b316ad69cb939b025f"
)
verified(
    "fixtures/demo/reports.jsonl",
    "a269f2ec30e3c6ef24414b44828d955ac248e3c427729b470c5c08a83e9a8dde",
)
units = load_units(Path("fixtures/m5/units.json"))
reports = load_reports(Path("fixtures/demo/reports.jsonl"))
classified = [classify_report(r, units) for r in reports]
(pair,) = cluster_reports(classified[:2])
(group,) = cluster_reports(classified)
if not (
    group.raw_count == 3
    and group.duplicate_copies_collapsed == 1
    and group.effective_distinct_count == pair.effective_distinct_count == 2
    and group.priority_score == pair.priority_score
):
    raise ValueError("A cópia alterou o grupo ou a prioridade")
record = cluster_to_ops_record(group, units[group.merchant_id])
record["observedFact"] = (
    "Demonstração de integração, NÃO é avaliação. "
    f"Grupo de {group.report_class} com {group.raw_count} relatos, "
    f"{group.effective_distinct_count} distintos. A cópia manteve a prioridade "
    f"em {group.priority_score}."
)
write_ops_alerts_jsonl([record], Path(".local/ops/group.jsonl"))
print(record["observedFact"])


rows = [json.loads(line) for line in projection.read_text().splitlines()]
ids = {row["reportId"] for row in rows}
dev = [classify_report(r, units) for r in load_reports(fixture) if r.report_id in ids]
if len(dev) != 66 or {r.report_id for r in dev} != ids:
    raise ValueError("Projeção dev incompleta")
for r in classified:
    rows.append(
        dict(
            reportId=r.report_id,
            alertId=record["id"],
            suggestedClass=r.report_class,
            merchantId=r.resolved_merchant_id,
            needsUnitConfirmation=r.needs_unit_confirmation,
            candidateMerchantIds=r.candidate_merchant_ids,
        )
    )
excerpts = {r.report_id: r.support_excerpt for r in dev + classified}
Path(".local/ops/excerpts.json").write_text(json.dumps(excerpts, sort_keys=True))
Path(".local/ops/review.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
