from __future__ import annotations

import tempfile
import unittest
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from app.operations import (
    MerchantReport,
    OpeningWindow,
    RuleAnomalyDetector,
    UnitProfile,
    aggregate_daily_24h,
    alert_to_ops_record,
    classify_report,
    cluster_reports,
    cluster_to_ops_record,
    insufficient_data_ops_record,
    load_aggregates,
    load_reports,
    load_units,
    make_ops_alert_id,
    write_ops_alerts_jsonl,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _sample_units() -> dict[str, UnitProfile]:
    hours = {k: OpeningWindow(10, 20) for k in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")}
    u1 = UnitProfile(
        unit_code="unit-001",
        merchant_id="8871edcf-545b-4677-a2d7-5354864a6406",
        name="Cantina Aurora Sul",
        category="REFEICAO",
        neighborhood="Bairro Aurora",
        timezone="America/Sao_Paulo",
        opened_at=date(2025, 11, 18),
        volume_tier="high",
        opening_hours=hours,
    )
    u2 = UnitProfile(
        unit_code="unit-002",
        merchant_id="42268aa9-8c84-4494-90ee-75afd7bc0936",
        name="Cantina Aurora Norte",
        category="REFEICAO",
        neighborhood="Bairro Aurora",
        timezone="America/Sao_Paulo",
        opened_at=date(2025, 11, 18),
        volume_tier="high",
        opening_hours=hours,
    )
    return {u1.merchant_id: u1, u2.merchant_id: u2}


class TestM6ReportsAndOpsExport(unittest.TestCase):
    def test_classify_all_6_classes_and_extract_period(self) -> None:
        units = _sample_units()
        mid = "8871edcf-545b-4677-a2d7-5354864a6406"
        cases = [
            ("Maquininha fora do ar no almoço em Cantina Aurora Sul", "terminal", "no almoço"),
            ("Recusou por categoria alimentação no terminal", "categoria", None),
            (
                "Passei no fim da tarde mas estava com as portas fechadas",
                "cadastro",
                "fim da tarde",
            ),
            ("Não consegui fazer login no app hoje", "acesso", "hoje"),
            ("O caixa disse que não aceita o benefício", "aceitacao", None),
            ("Atendimento demorado no balcão", "outros", None),
        ]
        for idx, (text, exp_cls, exp_period) in enumerate(cases):
            rep = MerchantReport(
                report_id=f"R-{idx}",
                reported_at_utc=datetime(2026, 12, 10, 15, 0, tzinfo=UTC),
                merchant_id=mid,
                neighborhood_hint="Bairro Aurora",
                text=text,
            )
            res = classify_report(rep, units)
            self.assertEqual(res.report_class, exp_cls)
            self.assertEqual(res.extracted_period, exp_period)
            self.assertFalse(res.needs_unit_confirmation)

    def test_ambiguous_unit_requests_confirmation(self) -> None:
        units = _sample_units()
        rep = MerchantReport(
            report_id="R-amb",
            reported_at_utc=datetime(2026, 12, 10, 15, 0, tzinfo=UTC),
            merchant_id=None,
            neighborhood_hint="Bairro Aurora",
            text="A maquininha estava fora do ar no almoço.",
        )
        res = classify_report(rep, units)
        self.assertTrue(res.needs_unit_confirmation)
        self.assertIsNone(res.resolved_merchant_id)
        self.assertEqual(len(res.candidate_merchant_ids), 2)

    def test_duplicate_copies_do_not_increase_cluster_priority(self) -> None:
        units = _sample_units()
        mid = "8871edcf-545b-4677-a2d7-5354864a6406"
        base_ts = datetime(2026, 12, 10, 15, 0, tzinfo=UTC)
        # 5 cópias idênticas do mesmo texto
        dups = [
            classify_report(
                MerchantReport(
                    f"R-dup-{i}",
                    base_ts,
                    mid,
                    "Bairro Aurora",
                    "A maquininha em Cantina Aurora Sul ficou fora do ar no almoço.",
                ),
                units,
            )
            for i in range(5)
        ]
        clusters = cluster_reports(dups)
        self.assertEqual(len(clusters), 1)
        self.assertEqual(clusters[0].raw_count, 5)
        self.assertEqual(clusters[0].effective_distinct_count, 1)
        self.assertEqual(clusters[0].duplicate_copies_collapsed, 4)
        self.assertEqual(clusters[0].priority_score, 1.0)

        with self.assertRaises(ValueError):
            cluster_to_ops_record(clusters[0], units[mid])

    def test_paraphrases_require_unit_and_bounded_window(self) -> None:
        units = _sample_units()
        mid = next(iter(units))
        start = datetime(2026, 11, 10, 16, tzinfo=UTC)
        samples = [
            (0, "A maquininha da Cantina Aurora Sul travou"),
            (1, "A maquininha da Cantina Aurora Sul travou"),
            (48, "Leitor da Cantina Aurora Sul sem sinal"),
            (96, "Leitor da Cantina Aurora Sul sem sinal"),
        ]
        rows = [
            classify_report(MerchantReport(str(h), start + timedelta(hours=h), mid, None, t), units)
            for h, t in samples
        ]
        first, second = cluster_reports(rows)
        self.assertEqual(first.effective_distinct_count, 2)
        self.assertEqual(second.report_ids, ("96",))
        record = cluster_to_ops_record(first, units[mid])
        self.assertEqual(record["firstDetectedAt"], "2026-11-13T03:00:00Z")
        self.assertEqual(record["evidence"]["reportCount"], 2)
        self.assertEqual(record["evidence"]["windowStartUtc"], "2026-11-10T03:00:00Z")

    def test_cluster_collision_aborts_before_overwriting_output(self) -> None:
        units = _sample_units()
        mid = next(iter(units))
        when = datetime(2026, 11, 10, 16, tzinfo=UTC)
        texts = [
            "Terminal sem sinal na Cantina Aurora Sul",
            "Terminal reiniciando na Cantina Aurora Sul",
            "Horário incorreto na Cantina Aurora Sul",
            "Horário desatualizado na Cantina Aurora Sul",
        ]
        groups = cluster_reports(
            [
                classify_report(MerchantReport(str(i), when, mid, None, t), units)
                for i, t in enumerate(texts)
            ]
        )
        self.assertEqual({g.report_class for g in groups}, {"terminal", "cadastro"})
        records = [cluster_to_ops_record(g, units[mid]) for g in groups]
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0]["id"], records[1]["id"])
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "ops.jsonl"
            dest.write_text("anterior")
            with self.assertRaisesRegex(ValueError, "Colisão de REPORT_CLUSTER"):
                write_ops_alerts_jsonl(records, dest)
            self.assertEqual(dest.read_text(), "anterior")

    def test_ops_alert_uuid5_matches_contract_example_exactly(self) -> None:
        alert_id, ep_key = make_ops_alert_id(
            merchant_id="8871edcf-545b-4677-a2d7-5354864a6406",
            category="REFEICAO",
            signal="TECHNICAL_FAILURE_RATE",
            first_detected_at_utc=datetime(2026, 12, 13, 21, 0, 0, tzinfo=UTC),
        )
        self.assertEqual(
            ep_key,
            "8871edcf-545b-4677-a2d7-5354864a6406|REFEICAO|TECHNICAL_FAILURE_RATE|2026-12-13",
        )
        # UUIDv5 idêntico ao 1º exemplo de contracts/ops-alerts.example.jsonl!
        self.assertEqual(alert_id, "fb88179a-5cf5-53d0-a0c2-e6d527b35183")

    def test_export_jsonl_produces_valid_records_for_real_m5_fixtures(self) -> None:
        data_dir = REPO_ROOT / "fixtures" / "m5"
        if not (data_dir / "aggregates.jsonl").exists():
            self.skipTest("aggregates.jsonl não gerado")
        units = load_units(data_dir / "units.json")
        aggs = load_aggregates(data_dir / "aggregates.jsonl")
        reps = load_reports(data_dir / "reports.jsonl")
        daily = aggregate_daily_24h(aggs, units)

        alerts = RuleAnomalyDetector().detect(
            units=units,
            daily=daily,
            reports=reps,
            start_date=date(2026, 11, 23),
            end_date=date(2026, 12, 13),
        )
        records = [alert_to_ops_record(a) for a in alerts]

        classified = [classify_report(r, units) for r in reps]
        clusters = [c for c in cluster_reports(classified) if c.effective_distinct_count >= 2]
        records.extend(cluster_to_ops_record(c, units[c.merchant_id]) for c in clusters[:3])

        # Adiciona 1 linha informativa INSUFFICIENT_DATA
        for (mid, day), summ in sorted(daily.items()):
            if day == date(2026, 12, 13) and 0 < summ.eligible_attempts < 20:
                records.append(insufficient_data_ops_record(summ, units[mid]))
                break

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "ops_alerts.jsonl"
            count = write_ops_alerts_jsonl(records, out)
            self.assertGreater(count, 0)

    def test_d13_exporter_refuses_mad_shadow_alerts(self) -> None:
        from app.operations import MerchantAlert

        mad_alert = MerchantAlert(
            alert_id="mad-1",
            merchant_id="8871edcf-545b-4677-a2d7-5354864a6406",
            unit_code="unit-001",
            category="REFEICAO",
            volume_tier="high",
            alert_class="TERMINAL_OUTAGE",
            detector="robust_mad",
            detected_at_utc=datetime(2026, 12, 13, 15, 0, tzinfo=UTC),
            local_date=date(2026, 12, 13),
            severity_score=5.2,
            sample_size=30,
            reference_size=20,
            current_rate=0.3,
            reference_rate=0.02,
            delta_pp=28.0,
            explanation="shadow",
        )
        with self.assertRaisesRegex(ValueError, "D13"):
            alert_to_ops_record(mad_alert)


if __name__ == "__main__":
    unittest.main()
