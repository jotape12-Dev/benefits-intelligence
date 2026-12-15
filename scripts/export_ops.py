"""Exportação local do lote M5 sem leitura de rótulos ou de incidentes."""

import argparse
from datetime import date
from pathlib import Path

from app.operations import (
    RuleAnomalyDetector,
    aggregate_daily_24h,
    alert_to_ops_record,
    classify_report,
    cluster_reports,
    cluster_to_ops_record,
    load_aggregates,
    load_reports,
    load_units,
    write_ops_alerts_jsonl,
)
from app.operations.exporter import activity_records


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path("fixtures/m5"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--start", type=date.fromisoformat, default=date(2026, 11, 23))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2026, 12, 13))
    args = parser.parse_args()
    if args.start > args.end:
        parser.error("Intervalo inválido")
    units = load_units(args.data_dir / "units.json")
    daily = aggregate_daily_24h(load_aggregates(args.data_dir / "aggregates.jsonl"), units)
    reports = load_reports(args.data_dir / "reports.jsonl")
    alerts = RuleAnomalyDetector().detect(
        units=units, daily=daily, reports=reports, start_date=args.start, end_date=args.end
    )
    records = [alert_to_ops_record(a) for a in alerts]
    from zoneinfo import ZoneInfo

    zone = ZoneInfo("America/Sao_Paulo")
    classified = [
        classify_report(r, units)
        for r in reports
        if args.start <= r.reported_at_utc.astimezone(zone).date() <= args.end
    ]
    groups = [c for c in cluster_reports(classified) if c.effective_distinct_count >= 2]
    records.extend(cluster_to_ops_record(c, units[c.merchant_id]) for c in groups)
    records.extend(activity_records(daily, units, args.end, alerts))
    count = write_ops_alerts_jsonl(records, args.out)
    print(f"{len(alerts)} sinais diários, {len(groups)} grupos, {count} registros em {args.out}")


if __name__ == "__main__":
    main()
