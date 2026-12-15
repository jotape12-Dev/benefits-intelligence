#!/usr/bin/env python3
"""Testes automatizados do gerador e validador M5 (SPEC §8)."""

from __future__ import annotations

import ast
import json
import tempfile
import unittest
from pathlib import Path

from scripts import m5_generate, m5_validate

ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPTS_DIR = ROOT / "scripts"


class TestM5Generator(unittest.TestCase):
    def test_seed_reproducibility_byte_identical(self) -> None:
        """Acréscimo (6): duas execuções com a mesma seed geram arquivos byte-idênticos."""
        with tempfile.TemporaryDirectory() as td1, tempfile.TemporaryDirectory() as td2:
            d1, d2 = Path(td1), Path(td2)
            m1 = m5_generate.generate_dataset(seed=20261215, out_dir=d1)
            m2 = m5_generate.generate_dataset(seed=20261215, out_dir=d2)
            self.assertEqual(m1["sha256"], m2["sha256"])
            for fname in (
                "units.json",
                "aggregates.jsonl",
                "aggregates_sample.jsonl",
                "reports.jsonl",
                "incidents_ground_truth.jsonl",
                "MANIFEST.json",
            ):
                self.assertEqual(
                    (d1 / fname).read_bytes(),
                    (d2 / fname).read_bytes(),
                    f"Arquivo {fname} divergiu entre duas execuções com mesma seed!",
                )

    def test_schema_validation_k5_and_units_structure(self) -> None:
        """Acréscimos (1), (2), (3): schema, horários por dia da semana, openedAt e k=5."""
        schema_path = ROOT / "contracts" / "aggregates.schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        self.assertEqual(schema["properties"]["schemaVersion"]["const"], "1.0.0")
        self.assertIn("SYNTHETIC", schema["properties"]["source"]["enum"])
        self.assertEqual(schema["properties"]["minDisclosureThreshold"]["const"], 5)

        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            m5_generate.generate_dataset(seed=20261215, out_dir=out)

            u_errs, merchants = m5_validate.validate_units(out / "units.json")
            self.assertEqual(u_errs, [])
            self.assertEqual(len(merchants), 60)

            units = json.loads((out / "units.json").read_text(encoding="utf-8"))
            new_stores = [u for u in units if u["openedAt"] >= "2026-10-12"]
            low_vol = [u for u in units if u["volumeTier"] == "low"]
            self.assertGreaterEqual(len(new_stores), 6)
            self.assertGreaterEqual(len(low_vol), 8)

            a_errs, a_stats = m5_validate.validate_aggregates(out / "aggregates.jsonl", merchants)
            self.assertEqual(a_errs, [])
            self.assertGreater(a_stats["suppressed"], 0)
            self.assertGreater(a_stats["disclosed"], 0)
            self.assertGreater(a_stats["zeroEvent"], 0)

            r_errs, r_stats = m5_validate.validate_reports(out / "reports.jsonl", merchants)
            self.assertEqual(r_errs, [])
            self.assertGreater(r_stats["withMerchant"], 0)
            self.assertGreater(r_stats["withoutMerchant"], 0)
            self.assertGreaterEqual(r_stats["duplicateTexts"], 3)

    def test_zero_label_leakage_and_input_independence(self) -> None:
        """Acréscimo (5): nenhum rótulo/incidentId em units/aggregates/reports."""
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            m5_generate.generate_dataset(seed=20261215, out_dir=out)

            incidents = [
                json.loads(line)
                for line in (out / "incidents_ground_truth.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
                if line.strip()
            ]
            incident_ids = [inc["incidentId"] for inc in incidents]
            self.assertGreaterEqual(len(incident_ids), 15)

            for fname in ("units.json", "aggregates.jsonl", "reports.jsonl"):
                raw = (out / fname).read_text(encoding="utf-8")
                for inc_id in incident_ids:
                    self.assertNotIn(inc_id, raw, f"Vazamento de {inc_id} em {fname}!")
                for forbidden in (
                    "incidentId",
                    "incidentType",
                    "isPositiveIncident",
                    "ownerId",
                    "walletId",
                ):
                    self.assertNotIn(
                        f'"{forbidden}"', raw, f"Chave proibida {forbidden} em {fname}!"
                    )

        # Provar via AST que scripts/m5_validate.py não referencia incidents_ground_truth
        tree = ast.parse((SCRIPTS_DIR / "m5_validate.py").read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                # Ignorar docstring do módulo (primeiro Expr)
                if node is getattr(tree.body[0], "value", None):
                    continue
                self.assertNotIn("incidents_ground_truth", node.value)

    def test_holidays_2026_splits_and_report_diversity(self) -> None:
        """Acréscimos (4) e (7): feriados nacionais BR 2026, splits e relatos."""
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            m5_generate.generate_dataset(seed=20261215, out_dir=out)

            incidents = [
                json.loads(line)
                for line in (out / "incidents_ground_truth.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
                if line.strip()
            ]
            splits = {inc["split"] for inc in incidents}
            self.assertEqual(splits, {"train", "validation", "test"})

            types = {inc["incidentType"] for inc in incidents}
            self.assertEqual(
                types,
                {
                    "TERMINAL_OUTAGE",
                    "CATEGORY_MISMATCH_DRIFT",
                    "HOURS_CHANGED",
                    "HOLIDAY_LOW_VOLUME",
                    "USER_BALANCE_SPIKE",
                },
            )

            br_holidays = [
                inc
                for inc in incidents
                if inc.get("calendarSource") == "BR_NATIONAL_PUBLIC_CALENDAR_2026"
            ]
            self.assertEqual(len(br_holidays), 3)

            reports = [
                json.loads(line)
                for line in (out / "reports.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            ambiguous = [
                r for r in reports if r["merchantId"] is None and r["neighborhoodHint"] is not None
            ]
            no_unit = [
                r for r in reports if r["merchantId"] is None and r["neighborhoodHint"] is None
            ]
            incident_merchants = {
                inc["merchantId"] for inc in incidents if inc["merchantId"] is not None
            }
            noise_healthy = [
                r
                for r in reports
                if r["merchantId"] is not None and r["merchantId"] not in incident_merchants
            ]
            self.assertGreaterEqual(len(ambiguous), 4)
            self.assertGreaterEqual(len(no_unit), 4)
            self.assertGreaterEqual(len(noise_healthy), 6)


if __name__ == "__main__":
    unittest.main(verbosity=2)
