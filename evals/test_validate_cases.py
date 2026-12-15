#!/usr/bin/env python3
"""Testes unitários do validador de evals/cases.jsonl + evals/scenarios.json."""

from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

EVALS_DIR = Path(__file__).resolve().parent
CASES_PATH = EVALS_DIR / "cases.jsonl"
SCENARIOS_PATH = EVALS_DIR / "scenarios.json"

sys.path.insert(0, str(EVALS_DIR))
import validate_cases  # noqa: E402


class TestValidateCasesAndScenarios(unittest.TestCase):
    def test_current_cases_and_scenarios_pass(self) -> None:
        errors, summary = validate_cases.validate_cases(CASES_PATH, scenarios_path=SCENARIOS_PATH)
        self.assertEqual(errors, [])
        self.assertEqual(summary["scenariosCoverage"]["referenced"], 73)
        self.assertEqual(summary["scenariosCoverage"]["defined"], 73)
        self.assertEqual(summary["scenariosCoverage"]["missing"], 0)
        self.assertEqual(summary["scenariosCoverage"]["unused"], 0)

    def test_missing_scenario_fails_validation(self) -> None:
        payload = json.loads(SCENARIOS_PATH.read_text(encoding="utf-8"))
        mutated = copy.deepcopy(payload)
        removed_key = next(k for k in mutated["scenarios"] if k.startswith("v4_"))
        del mutated["scenarios"][removed_key]

        with tempfile.TemporaryDirectory() as td:
            sc_path = Path(td) / "scenarios.json"
            sc_path.write_text(json.dumps(mutated), encoding="utf-8")
            errors, _ = validate_cases.validate_cases(CASES_PATH, scenarios_path=sc_path)
            self.assertTrue(any(removed_key in e and "não definido" in e for e in errors), errors)

    def test_inconsistent_java_availability_fails_validation(self) -> None:
        payload = json.loads(SCENARIOS_PATH.read_text(encoding="utf-8"))
        mutated = copy.deepcopy(payload)
        target_key = next(
            k
            for k, sc in mutated["scenarios"].items()
            if k.startswith("v4_") and sc["javaAvailable"] is False
        )
        mutated["scenarios"][target_key]["javaAvailable"] = True

        with tempfile.TemporaryDirectory() as td:
            sc_path = Path(td) / "scenarios.json"
            sc_path.write_text(json.dumps(mutated), encoding="utf-8")
            errors, _ = validate_cases.validate_cases(CASES_PATH, scenarios_path=sc_path)
            self.assertTrue(any("expectedHttpStatus=503" in e for e in errors), errors)

    def test_inconsistent_attempt_status_fails_validation(self) -> None:
        payload = json.loads(SCENARIOS_PATH.read_text(encoding="utf-8"))
        mutated = copy.deepcopy(payload)
        target_key = next(
            k
            for k, sc in mutated["scenarios"].items()
            if k.startswith("v4_")
            and sc["authState"] == "VALID_COLABORADOR"
            and sc["javaAvailable"] is True
            and not sc["rateLimitExceeded"]
            and len(sc["attempts"]) == 1
            and sc["attempts"][0]["status"] == "DECLINED"
        )
        mutated["scenarios"][target_key]["attempts"][0]["status"] = "APPROVED"
        mutated["scenarios"][target_key]["attempts"][0]["reasonCode"] = None

        with tempfile.TemporaryDirectory() as td:
            sc_path = Path(td) / "scenarios.json"
            sc_path.write_text(json.dumps(mutated), encoding="utf-8")
            errors, _ = validate_cases.validate_cases(CASES_PATH, scenarios_path=sc_path)
            expected_msg = "tentativa.status='APPROVED' != expectedStatus='DECLINED'"
            self.assertTrue(any(expected_msg in e for e in errors), errors)

    def test_reused_previous_test_question_fails_validation(self) -> None:
        # Simular arquivo anterior contendo exatamente a mesma pergunta de BI-EVAL-031
        lines = CASES_PATH.read_text(encoding="utf-8").splitlines()
        first_test = next(json.loads(ln) for ln in lines if json.loads(ln)["split"] == "test")
        with tempfile.TemporaryDirectory() as td:
            prev_path = Path(td) / "prev.jsonl"
            line_text = json.dumps(first_test, ensure_ascii=False) + "\n"
            prev_path.write_text(line_text, encoding="utf-8")
            errors, _ = validate_cases.validate_cases(
                CASES_PATH, scenarios_path=SCENARIOS_PATH, previous_cases_path=prev_path
            )
            self.assertTrue(any("REUSO DE PERGUNTAS DO TEST ANTERIOR" in e for e in errors), errors)


if __name__ == "__main__":
    unittest.main()
