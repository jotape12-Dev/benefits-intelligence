#!/usr/bin/env python3
"""Testes automatizados dos rótulos e pares de relatos M6."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from scripts import m6_generate_report_labels as m6_gen
from scripts import m6_validate_reports as m6_val

ROOT = Path(__file__).resolve().parent.parent.parent


class TestM6ReportLabels(unittest.TestCase):
    def test_reproducibility_and_validation(self) -> None:
        m5_dir = ROOT / "fixtures" / "m5"
        with tempfile.TemporaryDirectory() as td1, tempfile.TemporaryDirectory() as td2:
            d1, d2 = Path(td1), Path(td2)
            m1 = m6_gen.generate_m6_dataset(seed=20261215, m5_dir=m5_dir, out_dir=d1)
            m2 = m6_gen.generate_m6_dataset(seed=20261215, m5_dir=m5_dir, out_dir=d2)
            self.assertEqual(m1["sha256"], m2["sha256"])
            for fname in (
                "reports.jsonl",
                "reports_labels.jsonl",
                "report_pairs_labels.jsonl",
                "MANIFEST.json",
            ):
                self.assertEqual((d1 / fname).read_bytes(), (d2 / fname).read_bytes())

            errs, summary = m6_val.validate_m6(m5_dir, d1)
            self.assertEqual(errs, [], errs)
            self.assertGreaterEqual(summary["pairsTotal"], 60)
            self.assertEqual(summary["episodesOverlap"], 0)
            self.assertEqual(summary["m5AggregatesSha256"], m6_val.EXPECTED_M5_AGGREGATES_SHA256)


if __name__ == "__main__":
    unittest.main(verbosity=2)
