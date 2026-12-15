from __future__ import annotations

import unittest
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from app.operations import (
    MerchantAlert,
    MerchantReport,
    OpeningWindow,
    OperationalRate,
    RobustMadAnomalyDetector,
    RuleAnomalyDetector,
    UnitProfile,
    WindowAggregate,
    aggregate_daily_24h,
)
from evals.m5_eval import GroundTruthIncident, evaluate_detector_split

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_unit(merchant_id: str = "u-1", unit_code: str = "unit-001") -> UnitProfile:
    hours = {k: OpeningWindow(10, 20) for k in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")}
    return UnitProfile(
        unit_code=unit_code,
        merchant_id=merchant_id,
        name="Loja Demo",
        category="REFEICAO",
        neighborhood="Centro",
        timezone="America/Sao_Paulo",
        opened_at=date(2026, 1, 1),
        volume_tier="high",
        opening_hours=hours,
    )


def _make_window(
    *,
    merchant_id: str,
    day: date,
    approvals: int | None,
    tech_fail: int | None,
    personal: int | None = 0,
    category_declines: int | None = 0,
    coverage: float = 1.0,
    suppressed: bool = False,
) -> WindowAggregate:
    start = datetime(day.year, day.month, day.day, 15, 0, tzinfo=UTC)
    eligible = None if suppressed else (approvals or 0) + (tech_fail or 0)
    return WindowAggregate(
        merchant_id=merchant_id,
        category="REFEICAO",
        window_start_utc=start,
        window_end_utc=start + timedelta(hours=1),
        timezone="America/Sao_Paulo",
        approvals=None if suppressed else approvals,
        confirmed_technical_failures=None if suppressed else tech_fail,
        operational_eligible_attempts=eligible,
        personal_declines=None if suppressed else personal,
        category_declines=None if suppressed else category_declines,
        pending_or_expired_count=None if suppressed else 0,
        unknown_causes=None if suppressed else 0,
        data_coverage_ratio=coverage,
        suppressed_below_min_disclosure=suppressed,
    )


class TestM5Detector(unittest.TestCase):
    def test_operational_rate_excludes_non_operational_and_handles_zero_denom(self) -> None:
        empty = OperationalRate.compute(approvals=0, confirmed_technical_failures=0)
        self.assertTrue(empty.insufficient_data)
        self.assertIsNone(empty.rate)

        rate = OperationalRate.compute(approvals=15, confirmed_technical_failures=5)
        self.assertFalse(rate.insufficient_data)
        self.assertAlmostEqual(rate.rate or 0.0, 0.25)

    def test_personal_balance_spike_does_not_trigger_terminal_outage(self) -> None:
        unit = _make_unit()
        units = {unit.merchant_id: unit}
        target = date(2026, 11, 9)
        windows = [
            _make_window(
                merchant_id=unit.merchant_id,
                day=target - timedelta(days=7 * w),
                approvals=25,
                tech_fail=0,
            )
            for w in range(1, 5)
        ]
        # Dia alvo: 40 recusas por saldo (personal_declines), 0 falhas técnicas!
        windows.append(
            _make_window(
                merchant_id=unit.merchant_id,
                day=target,
                approvals=25,
                tech_fail=0,
                personal=40,
            )
        )
        daily = aggregate_daily_24h(windows, units)
        alerts = RuleAnomalyDetector().detect(
            units=units, daily=daily, reports=[], start_date=target, end_date=target
        )
        self.assertEqual(alerts, [])
        from app.operations.exporter import activity_records

        (record,) = activity_records(daily, units, target, alerts)
        self.assertEqual(record["displayStatus"], "RECENT_ACTIVITY")
        self.assertEqual(record["sampleSize"], 25)
        self.assertEqual(record["evidence"]["personalDeclines"], 40)
        self.assertEqual(record["evidence"]["observedValue"], 0)

    def test_terminal_outage_triggers_at_15pp_and_5_failures(self) -> None:
        unit = _make_unit()
        units = {unit.merchant_id: unit}
        target = date(2026, 11, 9)
        windows = [
            _make_window(
                merchant_id=unit.merchant_id,
                day=target - timedelta(days=7 * w),
                approvals=25,
                tech_fail=0,
            )
            for w in range(1, 5)
        ]
        windows.append(
            _make_window(merchant_id=unit.merchant_id, day=target, approvals=15, tech_fail=6)
        )
        daily = aggregate_daily_24h(windows, units)
        alerts = RuleAnomalyDetector().detect(
            units=units, daily=daily, reports=[], start_date=target, end_date=target
        )
        self.assertEqual(len(alerts), 1)
        from dataclasses import replace

        from app.operations.exporter import alert_to_ops_record, consolidate_ops_records

        first = alerts[0]
        self.assertEqual(first.detected_at_utc, datetime(2026, 11, 10, 3, tzinfo=UTC))
        rows = [
            alert_to_ops_record(
                replace(
                    first,
                    local_date=target + timedelta(days=d),
                    detected_at_utc=first.detected_at_utc + timedelta(days=d),
                )
            )
            for d in (0, 1, 2, 4)
        ]
        self.assertTrue(rows[0]["episodeKey"].endswith("|2026-11-10"))
        self.assertEqual(rows[0]["evidence"]["windowStartUtc"], "2026-11-09T03:00:00Z")
        self.assertEqual(rows[0]["firstDetectedAt"], "2026-11-10T03:00:00Z")
        merged = consolidate_ops_records(rows[::-1])
        self.assertEqual(len(merged), 2)
        self.assertEqual(merged[0]["id"], rows[0]["id"])
        self.assertEqual(merged[0]["updatedAt"], "2026-11-12T03:00:00Z")
        self.assertEqual(merged[0]["evidence"], rows[2]["evidence"])
        self.assertEqual(merged[1], rows[3])
        self.assertEqual(alerts[0].alert_class, "TERMINAL_OUTAGE")

    def test_low_data_coverage_does_not_trigger_volume_drop(self) -> None:
        unit = _make_unit()
        units = {unit.merchant_id: unit}
        target = date(2026, 11, 9)
        windows = [
            _make_window(
                merchant_id=unit.merchant_id,
                day=target - timedelta(days=7 * w),
                approvals=30,
                tech_fail=0,
            )
            for w in range(1, 5)
        ]
        windows.append(
            _make_window(
                merchant_id=unit.merchant_id, day=target, approvals=2, tech_fail=0, coverage=0.3
            )
        )
        daily = aggregate_daily_24h(windows, units)
        alerts = RuleAnomalyDetector().detect(
            units=units, daily=daily, reports=[], start_date=target, end_date=target
        )
        self.assertEqual(alerts, [])

    def test_category_alert_requires_distinct_convergent_reports(self) -> None:
        unit = _make_unit()
        units = {unit.merchant_id: unit}
        target = date(2026, 11, 9)
        windows = [
            _make_window(
                merchant_id=unit.merchant_id,
                day=target - timedelta(days=7 * w),
                approvals=25,
                tech_fail=0,
            )
            for w in range(1, 5)
        ]
        windows.append(
            _make_window(
                merchant_id=unit.merchant_id,
                day=target,
                approvals=15,
                tech_fail=0,
                category_declines=8,
            )
        )
        daily = aggregate_daily_24h(windows, units)
        # Cópias idênticas do mesmo relato NÃO contam como 2 relatos distintos
        duplicate_reports = [
            MerchantReport(
                "r1",
                datetime(2026, 11, 9, 15, 0, tzinfo=UTC),
                unit.merchant_id,
                "Centro",
                "Categoria errada na carteira",
            ),
            MerchantReport(
                "r2",
                datetime(2026, 11, 9, 16, 0, tzinfo=UTC),
                unit.merchant_id,
                "Centro",
                "Categoria errada na carteira",
            ),
        ]
        no_alert = RuleAnomalyDetector().detect(
            units=units, daily=daily, reports=duplicate_reports, start_date=target, end_date=target
        )
        self.assertEqual(no_alert, [])

        # Dois relatos distintos sobre categoria => dispara CATEGORY_MISMATCH_DRIFT
        distinct_reports = [
            duplicate_reports[0],
            MerchantReport(
                "r3",
                datetime(2026, 11, 9, 17, 0, tzinfo=UTC),
                unit.merchant_id,
                "Centro",
                "Recusou cartão alimentação por cadastro incorreto",
            ),
        ]
        alerts = RuleAnomalyDetector().detect(
            units=units, daily=daily, reports=distinct_reports, start_date=target, end_date=target
        )
        self.assertEqual([a.alert_class for a in alerts], ["CATEGORY_MISMATCH_DRIFT"])

    def test_detector_code_never_references_ground_truth(self) -> None:
        ops_dir = REPO_ROOT / "app" / "operations"
        for py_file in ops_dir.glob("*.py"):
            content = py_file.read_text(encoding="utf-8")
            self.assertNotIn("incidents_ground_truth", content, f"Proibido em {py_file}")
            self.assertNotIn("isPositiveIncident", content, f"Proibido em {py_file}")

    def test_robust_mad_fits_only_on_train_window(self) -> None:
        unit = _make_unit()
        units = {unit.merchant_id: unit}
        windows = [
            _make_window(
                merchant_id=unit.merchant_id,
                day=date(2026, 9, 21) + timedelta(days=d),
                approvals=25,
                tech_fail=0,
            )
            for d in range(14)
        ]
        daily = aggregate_daily_24h(windows, units)
        det = RobustMadAnomalyDetector()
        det.fit(daily=daily, train_start=date(2026, 9, 21), train_end=date(2026, 11, 1))
        alerts = det.detect(
            units=units,
            daily=daily,
            reports=[],
            start_date=date(2026, 9, 21),
            end_date=date(2026, 10, 4),
        )
        self.assertEqual(alerts, [])

    def test_m5_eval_episode_precision_ttd_window_close_and_half_open_end(self) -> None:
        unit = _make_unit()
        units = {unit.merchant_id: unit}
        # M5-3: incidente [2026-11-10T03:00Z, 2026-11-11T03:00Z) = só dia local 2026-11-10 BRT
        inc = GroundTruthIncident(
            incident_id="INC-TEST-1",
            incident_type="TERMINAL_OUTAGE",
            is_positive=True,
            split="test",
            merchant_id=unit.merchant_id,
            unit_code=unit.unit_code,
            category="REFEICAO",
            start_utc=datetime(2026, 11, 10, 3, 0, 0, tzinfo=UTC),
            end_utc=datetime(2026, 11, 11, 3, 0, 0, tzinfo=UTC),
        )
        self.assertEqual(inc.start_local_date, date(2026, 11, 10))
        self.assertEqual(inc.end_local_date_inclusive, date(2026, 11, 10))

        alerts = [
            MerchantAlert(
                alert_id="a1",
                merchant_id=unit.merchant_id,
                unit_code=unit.unit_code,
                category="REFEICAO",
                volume_tier="high",
                alert_class="TERMINAL_OUTAGE",
                detector="rule",
                detected_at_utc=datetime(2026, 11, 11, 3, 0, 0, tzinfo=UTC),
                local_date=date(2026, 11, 10),
                severity_score=30.0,
                sample_size=25,
                reference_size=100,
                current_rate=0.3,
                reference_rate=0.02,
                delta_pp=28.0,
                explanation="teste",
            ),
            MerchantAlert(
                alert_id="a2-after-end",
                merchant_id=unit.merchant_id,
                unit_code=unit.unit_code,
                category="REFEICAO",
                volume_tier="high",
                alert_class="VOLUME_DROP",
                detector="rule",
                detected_at_utc=datetime(2026, 11, 12, 3, 0, 0, tzinfo=UTC),
                local_date=date(2026, 11, 11),
                severity_score=40.0,
                sample_size=5,
                reference_size=40,
                current_rate=0.12,
                reference_rate=1.0,
                delta_pp=-88.0,
                explanation="falso",
            ),
        ]
        res = evaluate_detector_split(
            alerts=alerts,
            incidents=[inc],
            units=units,
            split_name="test",
            start_date=date(2026, 11, 10),
            end_date=date(2026, 11, 12),
        )
        # M5-1: precisão principal por episódio consolidado = 1/2 = 0.5
        self.assertEqual(res["episodePrecisionPrimary"]["truePositiveEpisodes"], 1)
        self.assertEqual(res["episodePrecisionPrimary"]["totalConsolidatedEpisodes"], 2)
        self.assertAlmostEqual(res["episodePrecisionPrimary"]["value"], 0.5)
        # D14: início 10/11 03:00Z, lote 11/11 03:00Z.
        self.assertEqual(res["timeToDetectionHours"]["samples"], [24.0])


if __name__ == "__main__":
    unittest.main()
