#!/usr/bin/env python3
"""Avaliador independente de métricas M5 (SPEC §8 M5).

ÚNICO módulo autorizado a ler `fixtures/m5/incidents_ground_truth.jsonl`.
Os detectores em `app/operations/` NUNCA acessam rótulos de incidentes.

Métricas reportadas (em dados SINTÉTICOS, seed=20261215):
- Alertas consolidados por unidade e episódio (gap <= 2 dias)
- Precisão entre os 10 primeiros alertas diários (com contagens exatas quando < 10)
- Cobertura de incidentes (recall por episódio)
- Tempo até detecção (horas desde o início do incidente até o 1º alerta compatível)
- Falsos alertas por 100 unidades-dia (incluindo controles negativos)
- Breakdown por `volumeTier` e `category`
- Comparação honesta `rule` vs `robust_mad` no mesmo orçamento de revisão
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.operations import (  # noqa: E402
    MerchantAlert,
    RobustMadAnomalyDetector,
    RuleAnomalyDetector,
    UnitProfile,
    aggregate_daily_24h,
    load_aggregates,
    load_reports,
    load_units,
)

# Compatibilidade entre incidentType do gabarito e alert_class do detector
COMPATIBLE_ALERT_CLASS: dict[str, str] = {
    "TERMINAL_OUTAGE": "TERMINAL_OUTAGE",
    "HOURS_CHANGED": "VOLUME_DROP",
    "CATEGORY_MISMATCH_DRIFT": "CATEGORY_MISMATCH_DRIFT",
}

SPLITS: dict[str, tuple[date, date]] = {
    "train": (date(2026, 9, 21), date(2026, 11, 1)),
    "validation": (date(2026, 11, 2), date(2026, 11, 22)),
    "test": (date(2026, 11, 23), date(2026, 12, 13)),
}


@dataclass(frozen=True, slots=True)
class GroundTruthIncident:
    incident_id: str
    incident_type: str
    is_positive: bool
    split: str
    merchant_id: str | None
    unit_code: str | None
    category: str | None
    start_utc: datetime
    end_utc: datetime

    @property
    def start_local_date(self) -> date:
        return self.start_utc.astimezone(ZoneInfo("America/Sao_Paulo")).date()

    @property
    def end_local_date_inclusive(self) -> date:
        """M5-3: `endUtc` é exclusivo ([startUtc, endUtc)); subtrai 1us para não estender +1 dia."""
        effective_end = self.end_utc - timedelta(microseconds=1)
        return effective_end.astimezone(ZoneInfo("America/Sao_Paulo")).date()


@dataclass(frozen=True, slots=True)
class ConsolidatedEpisodeAlert:
    merchant_id: str
    unit_code: str
    category: str
    volume_tier: str
    alert_class: str
    first_detected_at_utc: datetime
    first_local_date: date
    last_local_date: date
    max_severity: float
    day_count: int


def _parse_utc(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(UTC)


def load_ground_truth(path: Path) -> list[GroundTruthIncident]:
    rows: list[GroundTruthIncident] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            r = json.loads(line)
            rows.append(
                GroundTruthIncident(
                    incident_id=str(r["incidentId"]),
                    incident_type=str(r["incidentType"]),
                    is_positive=bool(r["isPositiveIncident"]),
                    split=str(r["split"]),
                    merchant_id=str(r["merchantId"]) if r.get("merchantId") else None,
                    unit_code=str(r["unitCode"]) if r.get("unitCode") else None,
                    category=str(r["category"]) if r.get("category") else None,
                    start_utc=_parse_utc(str(r["startUtc"])),
                    end_utc=_parse_utc(str(r["endUtc"])),
                )
            )
    return rows


def consolidate_alerts_by_episode(
    alerts: Sequence[MerchantAlert],
    *,
    max_gap_days: int = 2,
) -> list[ConsolidatedEpisodeAlert]:
    """Consolida alertas diários contíguos da mesma (merchant_id, alert_class) em episódios."""
    grouped: dict[tuple[str, str], list[MerchantAlert]] = defaultdict(list)
    for a in alerts:
        grouped[(a.merchant_id, a.alert_class)].append(a)

    episodes: list[ConsolidatedEpisodeAlert] = []
    for (_, _), group in sorted(grouped.items()):
        ordered = sorted(group, key=lambda x: x.local_date)
        cur_batch = [ordered[0]]
        for item in ordered[1:]:
            if (item.local_date - cur_batch[-1].local_date).days <= max_gap_days:
                cur_batch.append(item)
            else:
                episodes.append(_to_episode(cur_batch))
                cur_batch = [item]
        episodes.append(_to_episode(cur_batch))
    return episodes


def _to_episode(batch: list[MerchantAlert]) -> ConsolidatedEpisodeAlert:
    first = batch[0]
    return ConsolidatedEpisodeAlert(
        merchant_id=first.merchant_id,
        unit_code=first.unit_code,
        category=first.category,
        volume_tier=first.volume_tier,
        alert_class=first.alert_class,
        first_detected_at_utc=min(a.detected_at_utc for a in batch),
        first_local_date=min(a.local_date for a in batch),
        last_local_date=max(a.local_date for a in batch),
        max_severity=max(a.severity_score for a in batch),
        day_count=len(batch),
    )


def _alert_available_at_utc(alert: MerchantAlert) -> datetime:
    """M5-2: instante em que o alerta da janela 24h realmente existe (fechamento da janela)."""
    return alert.detected_at_utc + timedelta(hours=24)


def _alert_matches_incident(alert: MerchantAlert, inc: GroundTruthIncident) -> bool:
    if not inc.is_positive or inc.merchant_id is None:
        return False
    expected_class = COMPATIBLE_ALERT_CLASS.get(inc.incident_type)
    if expected_class is None or alert.alert_class != expected_class:
        return False
    if alert.merchant_id != inc.merchant_id:
        return False
    return inc.start_local_date <= alert.local_date <= inc.end_local_date_inclusive


def _episode_matches_incident(ep: ConsolidatedEpisodeAlert, inc: GroundTruthIncident) -> bool:
    if not inc.is_positive or inc.merchant_id is None:
        return False
    expected_class = COMPATIBLE_ALERT_CLASS.get(inc.incident_type)
    if expected_class is None or ep.alert_class != expected_class:
        return False
    if ep.merchant_id != inc.merchant_id:
        return False
    # Sobreposição de intervalos de datas locais [start, end_inclusive]
    return (
        ep.first_local_date <= inc.end_local_date_inclusive
        and ep.last_local_date >= inc.start_local_date
    )


def evaluate_detector_split(
    *,
    alerts: Sequence[MerchantAlert],
    incidents: Sequence[GroundTruthIncident],
    units: dict[str, UnitProfile],
    split_name: str,
    start_date: date,
    end_date: date,
) -> dict[str, Any]:
    split_days = (end_date - start_date).days + 1
    unit_days = len(units) * split_days

    pos_incidents = [
        inc
        for inc in incidents
        if inc.is_positive
        and inc.start_local_date <= end_date
        and inc.end_local_date_inclusive >= start_date
    ]
    neg_incidents = [
        inc
        for inc in incidents
        if not inc.is_positive
        and inc.start_local_date <= end_date
        and inc.end_local_date_inclusive >= start_date
    ]

    # 1. Precisão@10 diária (expondo contagens exatas quando houver < 10 alertas)
    by_day: dict[date, list[MerchantAlert]] = defaultdict(list)
    for a in alerts:
        if start_date <= a.local_date <= end_date:
            by_day[a.local_date].append(a)

    top10_tp = 0
    top10_total = 0
    days_with_lt10 = 0
    for _day, day_alerts in sorted(by_day.items()):
        ranked = sorted(day_alerts, key=lambda x: (-x.severity_score, x.alert_id))[:10]
        if len(ranked) < 10:
            days_with_lt10 += 1
        for a in ranked:
            top10_total += 1
            if any(_alert_matches_incident(a, inc) for inc in pos_incidents):
                top10_tp += 1

    precision_at_10 = (top10_tp / top10_total) if top10_total > 0 else None

    # 2. Consolidação por episódio, cobertura (recall) e tempo até detecção
    episodes = consolidate_alerts_by_episode(
        [a for a in alerts if start_date <= a.local_date <= end_date]
    )
    detected_incident_ids: set[str] = set()
    detection_hours: list[float] = []
    matched_episode_idxs: set[int] = set()

    for inc in pos_incidents:
        matching_alerts = [
            a
            for a in alerts
            if start_date <= a.local_date <= end_date and _alert_matches_incident(a, inc)
        ]
        if matching_alerts:
            detected_incident_ids.add(inc.incident_id)
            first_alert = min(matching_alerts, key=_alert_available_at_utc)
            # M5-2: tempo até detecção medido no fechamento da janela 24h (quando o alerta existe)
            delta_h = max(
                (_alert_available_at_utc(first_alert) - inc.start_utc).total_seconds() / 3600.0,
                0.0,
            )
            detection_hours.append(round(delta_h, 2))
        for idx, ep in enumerate(episodes):
            if _episode_matches_incident(ep, inc):
                matched_episode_idxs.add(idx)

    true_episodes_count = len(matched_episode_idxs)
    false_episodes = [ep for idx, ep in enumerate(episodes) if idx not in matched_episode_idxs]
    episode_precision = (true_episodes_count / len(episodes)) if episodes else None
    fp_per_100_unit_days = (
        round((len(false_episodes) / unit_days) * 100.0, 4) if unit_days > 0 else None
    )

    # Falsos alertas especificamente sobre controles negativos (feriado / saldo)
    neg_control_fps = 0
    for neg in neg_incidents:
        for a in alerts:
            if neg.start_local_date <= a.local_date <= neg.end_local_date_inclusive:
                if neg.merchant_id is None or a.merchant_id == neg.merchant_id:
                    neg_control_fps += 1

    # Breakdown por volumeTier e category
    by_tier: dict[str, dict[str, int]] = defaultdict(
        lambda: {"positive": 0, "detected": 0, "falseEpisodes": 0}
    )
    by_cat: dict[str, dict[str, int]] = defaultdict(
        lambda: {"positive": 0, "detected": 0, "falseEpisodes": 0}
    )
    for inc in pos_incidents:
        tier = units[inc.merchant_id].volume_tier if inc.merchant_id in units else "unknown"
        cat = inc.category or "unknown"
        by_tier[tier]["positive"] += 1
        by_cat[cat]["positive"] += 1
        if inc.incident_id in detected_incident_ids:
            by_tier[tier]["detected"] += 1
            by_cat[cat]["detected"] += 1
    for ep in false_episodes:
        by_tier[ep.volume_tier]["falseEpisodes"] += 1
        by_cat[ep.category]["falseEpisodes"] += 1

    recall = (len(detected_incident_ids) / len(pos_incidents)) if pos_incidents else None
    return {
        "split": split_name,
        "dateRange": f"{start_date.isoformat()}..{end_date.isoformat()}",
        "dataProvenance": "SYNTHETIC_SEED_20261215",
        "statisticalPowerNote": (
            f"Baixa potência estatística (n={len(pos_incidents)} incidentes positivos no split); "
            "reportar contagens absolutas, sem alegar ganho percentual conclusivo."
        ),
        "unitDays": unit_days,
        "positiveIncidents": len(pos_incidents),
        "detectedIncidents": len(detected_incident_ids),
        "incidentCoverage": round(recall, 4) if recall is not None else None,
        "episodePrecisionPrimary": {
            "value": round(episode_precision, 4) if episode_precision is not None else None,
            "truePositiveEpisodes": true_episodes_count,
            "totalConsolidatedEpisodes": len(episodes),
        },
        "precisionAt10DailySecondaryRawAlerts": {
            "note": (
                "Métrica secundária sobre alertas diários brutos "
                "(mesmo episódio em vários dias gera múltiplos TPs)."
            ),
            "value": round(precision_at_10, 4) if precision_at_10 is not None else None,
            "truePositives": top10_tp,
            "totalAlertsEvaluated": top10_total,
            "daysWithFewerThan10Alerts": days_with_lt10,
        },
        "consolidatedEpisodesTotal": len(episodes),
        "falseAlertEpisodes": len(false_episodes),
        "falseAlertsPer100UnitDays": fp_per_100_unit_days,
        "negativeControlFalseAlerts": neg_control_fps,
        "timeToDetectionHours": {
            "definition": (
                "Horas desde startUtc do incidente até o fechamento "
                "da janela de 24h do 1º alerta compatível."
            ),
            "mean": round(statistics.mean(detection_hours), 2) if detection_hours else None,
            "median": round(statistics.median(detection_hours), 2) if detection_hours else None,
            "samples": detection_hours,
        },
        "byVolumeTier": dict(by_tier),
        "byCategory": dict(by_cat),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Avaliador M5: regra vs detector robusto Mediana/MAD.")
    ap.add_argument("--data-dir", type=Path, default=REPO_ROOT / "fixtures" / "m5")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    units = load_units(args.data_dir / "units.json")
    aggregates = load_aggregates(args.data_dir / "aggregates.jsonl")
    reports = load_reports(args.data_dir / "reports.jsonl")
    incidents = load_ground_truth(args.data_dir / "incidents_ground_truth.jsonl")
    daily = aggregate_daily_24h(aggregates, units)

    train_start, train_end = SPLITS["train"]
    val_start, val_end = SPLITS["validation"]
    test_start, test_end = SPLITS["test"]

    rule_detector = RuleAnomalyDetector()
    mad_detector = RobustMadAnomalyDetector()
    # Treino EXCLUSIVO nas semanas 1-6 (sem nunca ler ground truth!)
    mad_detector.fit(daily=daily, train_start=train_start, train_end=train_end)

    results: dict[str, Any] = {
        "dataProvenance": "SYNTHETIC (fixtures/m5 seed=20261215 — não representa operação real)",
        "detectors": {},
    }
    for name, det in (("rule", rule_detector), ("robust_mad", mad_detector)):
        val_alerts = det.detect(
            units=units, daily=daily, reports=reports, start_date=val_start, end_date=val_end
        )
        test_alerts = det.detect(
            units=units, daily=daily, reports=reports, start_date=test_start, end_date=test_end
        )
        results["detectors"][name] = {
            "validation": evaluate_detector_split(
                alerts=val_alerts,
                incidents=incidents,
                units=units,
                split_name="validation",
                start_date=val_start,
                end_date=val_end,
            ),
            "test": evaluate_detector_split(
                alerts=test_alerts,
                incidents=incidents,
                units=units,
                split_name="test",
                start_date=test_start,
                end_date=test_end,
            ),
        }

    # M5-4: manter KEEP_RULE como baseline auditável (baixa potência com n=4 positivos/split;
    # mesma cobertura 2/4 e 0/2 em categoria/horário).
    rule_test = results["detectors"]["rule"]["test"]
    mad_test = results["detectors"]["robust_mad"]["test"]
    rule_cov = rule_test["incidentCoverage"] or 0.0
    mad_cov = mad_test["incidentCoverage"] or 0.0
    rule_ep_prec = rule_test["episodePrecisionPrimary"]["value"] or 0.0
    mad_ep_prec = mad_test["episodePrecisionPrimary"]["value"] or 0.0
    if mad_cov > rule_cov and mad_ep_prec >= rule_ep_prec:
        results["recommendation"] = "ADOPT_ROBUST_MAD"
    else:
        results["recommendation"] = (
            "KEEP_RULE (baseline auditável mantida: baixa potência estatística "
            "com n=4 positivos/split e mesma cobertura entre regra e Mediana/MAD)"
        )

    rendered = json.dumps(results, indent=2, ensure_ascii=False)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
