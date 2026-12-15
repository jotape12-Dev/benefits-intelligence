"""Demonstração de integração, NÃO é avaliação. Executar com o módulo do Vitral."""

from pathlib import Path

from app.operations import (
    classify_report,
    cluster_reports,
    cluster_to_ops_record,
    load_reports,
    load_units,
    write_ops_alerts_jsonl,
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
