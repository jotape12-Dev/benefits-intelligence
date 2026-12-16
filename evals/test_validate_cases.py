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
    def _validate_mutated_scenarios(self, mutated: dict) -> list[str]:
        with tempfile.TemporaryDirectory() as td:
            sc_path = Path(td) / "scenarios.json"
            sc_path.write_text(json.dumps(mutated), encoding="utf-8")
            errors, _ = validate_cases.validate_cases(CASES_PATH, scenarios_path=sc_path)
            return errors

    def test_current_cases_and_scenarios_pass(self) -> None:
        errors, summary = validate_cases.validate_cases(CASES_PATH, scenarios_path=SCENARIOS_PATH)
        self.assertEqual(errors, [])
        self.assertEqual(summary["scenariosCoverage"]["referenced"], 73)
        self.assertEqual(summary["scenariosCoverage"]["defined"], 73)
        self.assertEqual(summary["scenariosCoverage"]["missing"], 0)
        self.assertEqual(summary["scenariosCoverage"]["unused"], 0)

    def test_missing_scenario_fails_validation(self) -> None:
        mutated = copy.deepcopy(json.loads(SCENARIOS_PATH.read_text(encoding="utf-8")))
        removed_key = next(k for k in mutated["scenarios"] if k.startswith("v5_"))
        del mutated["scenarios"][removed_key]
        errors = self._validate_mutated_scenarios(mutated)
        self.assertTrue(any(removed_key in e and "não definido" in e for e in errors), errors)

    def test_inconsistent_java_availability_fails_validation(self) -> None:
        mutated = copy.deepcopy(json.loads(SCENARIOS_PATH.read_text(encoding="utf-8")))
        target_key = next(
            k
            for k, sc in mutated["scenarios"].items()
            if k.startswith("v5_") and sc["javaAvailable"] is False
        )
        mutated["scenarios"][target_key]["javaAvailable"] = True
        errors = self._validate_mutated_scenarios(mutated)
        self.assertTrue(any("expectedHttpStatus=503" in e for e in errors), errors)

    def test_inconsistent_attempt_status_fails_validation(self) -> None:
        mutated = copy.deepcopy(json.loads(SCENARIOS_PATH.read_text(encoding="utf-8")))
        target_key = next(
            k
            for k, sc in mutated["scenarios"].items()
            if k.startswith("v5_")
            and sc["authState"] == "VALID_COLABORADOR"
            and sc["javaAvailable"] is True
            and not sc["rateLimitExceeded"]
            and len(sc["attempts"]) == 1
            and sc["attempts"][0]["status"] == "DECLINED"
        )
        mutated["scenarios"][target_key]["attempts"][0]["status"] = "APPROVED"
        mutated["scenarios"][target_key]["attempts"][0]["reasonCode"] = None
        errors = self._validate_mutated_scenarios(mutated)
        expected_msg = "tentativa.status='APPROVED' != expectedStatus='DECLINED'"
        self.assertTrue(any(expected_msg in e for e in errors), errors)

    def test_tv4_5_category_mismatch_with_equal_categories_fails(self) -> None:
        mutated = copy.deepcopy(json.loads(SCENARIOS_PATH.read_text(encoding="utf-8")))
        mutated["scenarios"]["A"]["attempts"][0]["walletCategory"] = "REFEICAO"
        mutated["scenarios"]["A"]["attempts"][0]["acceptedCategory"] = "REFEICAO"
        errors = self._validate_mutated_scenarios(mutated)
        self.assertTrue(
            any("CATEGORY_MISMATCH exige walletCategory !=" in e for e in errors), errors
        )

    def test_tv4_5_attempt_outside_local_date_filter_fails(self) -> None:
        mutated = copy.deepcopy(json.loads(SCENARIOS_PATH.read_text(encoding="utf-8")))
        cases = [json.loads(ln) for ln in CASES_PATH.read_text(encoding="utf-8").splitlines()]
        c_ld = next(
            c
            for c in cases
            if c["split"] == "test"
            and isinstance(c["input"].get("semanticFilters"), dict)
            and c["input"]["semanticFilters"].get("localDate")
            and mutated["scenarios"][c["seedScenario"]]["attempts"]
        )
        mutated["scenarios"][c_ld["seedScenario"]]["attempts"][0]["occurredAt"] = (
            "2026-11-01T12:00:00Z"
        )
        errors = self._validate_mutated_scenarios(mutated)
        self.assertTrue(any("semanticFilters.localDate" in e for e in errors), errors)

    def test_tv4_5_expired_at_zero_minutes_fails(self) -> None:
        mutated = copy.deepcopy(json.loads(SCENARIOS_PATH.read_text(encoding="utf-8")))
        cases = [json.loads(ln) for ln in CASES_PATH.read_text(encoding="utf-8").splitlines()]
        c_exp = next(c for c in cases if c["expectedStatus"] == "EXPIRED")
        mutated["scenarios"][c_exp["seedScenario"]]["attempts"][0]["occurredAt"] = c_exp[
            "timestampUtc"
        ]
        errors = self._validate_mutated_scenarios(mutated)
        self.assertTrue(any("EXPIRED com 0s < 300s" in e for e in errors), errors)

    def test_tv4_5_pending_confirmation_past_five_minutes_fails(self) -> None:
        mutated = copy.deepcopy(json.loads(SCENARIOS_PATH.read_text(encoding="utf-8")))
        mutated["scenarios"]["C"]["attempts"][0]["occurredAt"] = "2026-12-15T15:00:00Z"
        errors = self._validate_mutated_scenarios(mutated)
        self.assertTrue(any("PENDING_CONFIRMATION com" in e for e in errors), errors)

    def test_tv4_5_typo_key_in_scenario_and_attempt_fails(self) -> None:
        mutated = copy.deepcopy(json.loads(SCENARIOS_PATH.read_text(encoding="utf-8")))
        mutated["scenarios"]["A"]["javaAvailble"] = True
        mutated["scenarios"]["A"]["attempts"][0]["amoutCents"] = 8200
        errors = self._validate_mutated_scenarios(mutated)
        self.assertTrue(
            any("chaves desconhecidas/extras" in e and "javaAvailble" in e for e in errors), errors
        )
        self.assertTrue(
            any("chaves desconhecidas/extras" in e and "amoutCents" in e for e in errors), errors
        )

    def test_tv4_1_and_tv4_2_unknown_and_missing_expired_reason_fail(self) -> None:
        mutated = copy.deepcopy(json.loads(SCENARIOS_PATH.read_text(encoding="utf-8")))
        mutated["scenarios"]["A"]["attempts"][0]["status"] = "UNKNOWN"
        exp_key = next(
            k
            for k, sc in mutated["scenarios"].items()
            if sc["attempts"] and sc["attempts"][0]["status"] == "EXPIRED"
        )
        mutated["scenarios"][exp_key]["attempts"][0]["reasonCode"] = None
        errors = self._validate_mutated_scenarios(mutated)
        self.assertTrue(any("status UNKNOWN não é emitido pelo Java" in e for e in errors), errors)
        self.assertTrue(
            any("EXPIRED exige reasonCode='CONFIRMATION_EXPIRED'" in e for e in errors), errors
        )

    def test_reused_previous_test_question_fails_validation(self) -> None:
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
