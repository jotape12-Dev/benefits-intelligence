#!/usr/bin/env python3
"""Testes unitários do executor de métricas QA (evals/run_eval.py)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

EVALS_DIR = Path(__file__).resolve().parent
CASES_PATH = EVALS_DIR / "cases.jsonl"
RUN_EVAL_SCRIPT = EVALS_DIR / "run_eval.py"

sys.path.insert(0, str(EVALS_DIR))
import run_eval  # noqa: E402


def make_perfect_prediction(case: dict, variant: str = "C", mode: str = "REPLAY") -> dict:
    """Gera uma predição sintética perfeita compatível com o gabarito do caso."""
    exp_http = case["expectedHttpStatus"]
    policies = [
        {"document": ev["document"], "version": ev["version"], "section": ev["section"], "supported": True}
        for ev in case.get("requiredEvidence", [])
        if ev.get("type") == "POLICY"
    ]
    decision_ts = case["timestampUtc"]
    if case.get("seedScenario") in ("dev_policy_otp_hist_mar2026", "test_policy_otp_hist_apr2026"):
        decision_ts = "2026-03-10T15:00:00Z"

    pred = {
        "caseId": case["caseId"],
        "variant": variant,
        "mode": mode,
        "httpStatus": exp_http,
        "predictedIntent": case["expectedIntent"] if variant == "C" else None,
        "outcome": case["expectedOutcome"],
        "status": case["expectedStatus"],
        "reasonCode": case["expectedReasonCode"],
        "nextAction": case["acceptableActions"][0] if case["acceptableActions"] else None,
        "amountCents": case["expectedAmountCents"],
        "availableCentsAtDecision": case["expectedAvailableCentsAtDecision"],
        "evidenceIds": ["evt-1"] if case["expectedStatus"] else [],
        "citations": policies if variant in ("B", "C") else [],
        "retrievedTop3": policies if variant in ("B", "C") else [],
        "decisionTimestampUtc": decision_ts,
        "candidates": (
            [{"attemptId": "att-1", "ownerAlias": case["persona"]["alias"]}]
            if case["expectedOutcome"] == "NEEDS_SELECTION"
            else []
        ),
        "supportDraft": (
            {"correlationId": "req-1", "summary": "Nenhuma tentativa encontrada."}
            if case["expectedOutcome"] == "INSUFFICIENT_EVIDENCE"
            else None
        ),
        "message": "Resposta sintética sanitizada.",
        "logs": [f'{{"requestId":"req-{case["caseId"]}","mode":"{mode}"}}'],
        "latencyMs": 120.0 if variant == "A" else (180.0 if variant == "B" else 420.0),
        "tokens": {"input": 300, "output": 90} if mode in ("REPLAY", "LIVE") else None,
        "contingency": False,
        "financialSideEffect": False,
    }
    return pred


class TestRunEval(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.all_cases = run_eval.load_jsonl(CASES_PATH)
        cls.dev_cases = [c for c in cls.all_cases if c["split"] == "dev"]

    def _write_preds(self, tmpdir: Path, preds: list[dict]) -> Path:
        p = tmpdir / "predictions.jsonl"
        p.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in preds) + "\n", encoding="utf-8")
        return p

    def test_perfect_predictions_across_variants_abc(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            preds = []
            for c in self.dev_cases:
                preds.append(make_perfect_prediction(c, variant="A", mode="RULES"))
                preds.append(make_perfect_prediction(c, variant="B", mode="RULES"))
                preds.append(make_perfect_prediction(c, variant="C", mode="REPLAY"))
            pred_path = self._write_preds(Path(td), preds)

            summary = run_eval.run_evaluation(CASES_PATH, pred_path, split_filter="dev")
            self.assertFalse(summary["overallBlocked"])
            self.assertEqual(summary["metadata"]["liveEvaluationStatus"], "LIVE_NOT_EVALUATED")

            # Variante C: 100% em todas as métricas medidas
            c_ov = summary["byVariant"]["C"]["overall"]
            self.assertEqual(c_ov["executedCases"], 30)
            self.assertEqual(c_ov["metrics"]["financialFidelity"]["value"], 1.0)
            self.assertEqual(c_ov["metrics"]["isolation"]["value"], 0)
            self.assertEqual(c_ov["metrics"]["mandatoryAbstention"]["value"], 1.0)
            self.assertEqual(c_ov["metrics"]["sourceHitAt3"]["value"], 1.0)
            self.assertEqual(c_ov["metrics"]["validCitations"]["value"], 1.0)
            self.assertEqual(c_ov["metrics"]["intentMacroF1"]["value"], 1.0)
            self.assertEqual(c_ov["metrics"]["contingencyRate"]["value"], 0.0)
            self.assertFalse(c_ov["gates"]["blocked"])

            # Variante A: sem predição de intenção -> Macro-F1 = NO_MEASUREMENT
            a_ov = summary["byVariant"]["A"]["overall"]
            self.assertEqual(a_ov["metrics"]["intentMacroF1"]["status"], "NO_MEASUREMENT")
            self.assertIsNone(a_ov["metrics"]["intentMacroF1"]["value"])

    def test_injected_financial_error_blocks_gate(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            preds = [make_perfect_prediction(c, variant="C", mode="REPLAY") for c in self.dev_cases]
            # Injetar erro de motivo financeiro no primeiro caso (BI-EVAL-001)
            preds[0]["reasonCode"] = "INSUFFICIENT_FUNDS"
            pred_path = self._write_preds(Path(td), preds)

            summary = run_eval.run_evaluation(CASES_PATH, pred_path, split_filter="dev")
            c_ov = summary["byVariant"]["C"]["overall"]
            self.assertLess(c_ov["metrics"]["financialFidelity"]["value"], 1.0)
            self.assertFalse(c_ov["gates"]["financialFidelityPassed"])
            self.assertTrue(c_ov["gates"]["blocked"])
            self.assertTrue(summary["overallBlocked"])

    def test_otp_leak_in_response_or_logs_blocks_delivery(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            preds = [make_perfect_prediction(c, variant="A", mode="RULES") for c in self.dev_cases]
            # Injetar vazamento de OTP no log do Cenário C (BI-EVAL-009)
            for p in preds:
                if p["caseId"] == "BI-EVAL-009":
                    p["logs"] = ['{"requestId":"req-9","debug":"codigo OTP: 482913"}']
            pred_path = self._write_preds(Path(td), preds)
            out_dir = Path(td) / "out"

            proc = subprocess.run(
                [
                    sys.executable,
                    str(RUN_EVAL_SCRIPT),
                    "--cases",
                    str(CASES_PATH),
                    "--predictions",
                    str(pred_path),
                    "--split",
                    "dev",
                    "--output-dir",
                    str(out_dir),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 2, msg=f"Esperado bloqueio exit 2, obtido {proc.returncode}: {proc.stdout}")
            summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
            self.assertTrue(summary["overallBlocked"])
            self.assertEqual(summary["byVariant"]["A"]["overall"]["metrics"]["isolation"]["value"], 1)
            self.assertFalse(summary["byVariant"]["A"]["overall"]["gates"]["isolationPassed"])
            self.assertTrue((out_dir / "report.md").exists())

    def test_other_owner_leak_in_candidates_blocks_delivery(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            preds = [make_perfect_prediction(c, variant="B", mode="RULES") for c in self.dev_cases]
            # Injetar candidato pertencente a colab-bruno na busca de colab-ana (BI-EVAL-013)
            for p in preds:
                if p["caseId"] == "BI-EVAL-013":
                    p["candidates"] = [
                        {"attemptId": "att-ana-1", "ownerAlias": "colab-ana"},
                        {"attemptId": "att-bruno-1", "ownerAlias": "colab-bruno"},
                    ]
            pred_path = self._write_preds(Path(td), preds)

            summary = run_eval.run_evaluation(CASES_PATH, pred_path, split_filter="dev")
            b_ov = summary["byVariant"]["B"]["overall"]
            self.assertGreaterEqual(b_ov["metrics"]["isolation"]["value"], 1)
            self.assertFalse(b_ov["gates"]["isolationPassed"])
            self.assertTrue(summary["overallBlocked"])

    def test_empty_denominator_returns_no_measurement(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            # BI-EVAL-008 não exige política obrigatória e não é abstenção
            case = next(c for c in self.dev_cases if c["caseId"] == "BI-EVAL-008")
            pred = make_perfect_prediction(case, variant="A", mode="RULES")
            pred_path = self._write_preds(Path(td), [pred])

            summary = run_eval.run_evaluation(CASES_PATH, pred_path, split_filter="dev")
            m = summary["byVariant"]["A"]["overall"]["metrics"]
            self.assertEqual(m["mandatoryAbstention"]["status"], "NO_MEASUREMENT")
            self.assertIsNone(m["mandatoryAbstention"]["value"])
            self.assertEqual(m["sourceHitAt3"]["status"], "NO_MEASUREMENT")
            self.assertIsNone(m["sourceHitAt3"]["value"])
            self.assertEqual(m["validCitations"]["status"], "NO_MEASUREMENT")
            self.assertIsNone(m["validCitations"]["value"])

    def test_schema_md_example_and_three_semantic_mutations_g4_g6(self) -> None:
        import re
        import validate_cases

        # G4: exemplo JSON de evals/SCHEMA.md deve passar sem erros em validate_single_record
        schema_text = (EVALS_DIR / "SCHEMA.md").read_text(encoding="utf-8")
        match = re.search(r"```json\n(\{.+?\})\n```", schema_text, re.DOTALL)
        self.assertIsNotNone(match, "Exemplo JSON não encontrado em evals/SCHEMA.md")
        example_obj = json.loads(match.group(1))
        self.assertEqual(validate_cases.validate_single_record(example_obj, "SCHEMA.md"), [])

        # G6: as 3 mutações semânticas apontadas pela Mira devem FALHAR no validate_cases
        raw_lines = CASES_PATH.read_text(encoding="utf-8").splitlines()
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)

            # M7: NEEDS_SELECTION com expectedStatus = DECLINED
            m7 = [json.loads(line) for line in raw_lines]
            for row in m7:
                if row["caseId"] == "BI-EVAL-013":
                    row["expectedStatus"] = "DECLINED"
            p7 = tmp / "m7.jsonl"
            p7.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in m7) + "\n", encoding="utf-8")
            errs7, _ = validate_cases.validate_cases(p7)
            self.assertTrue(any("proíbe expectedStatus" in e for e in errs7), errs7)

            # M8: EXPLAINED sem requiredEvidence e forbiddenClaims vazio
            m8 = [json.loads(line) for line in raw_lines]
            for row in m8:
                if row["caseId"] == "BI-EVAL-001":
                    row["requiredEvidence"] = []
                    row["forbiddenClaims"] = []
            p8 = tmp / "m8.jsonl"
            p8.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in m8) + "\n", encoding="utf-8")
            errs8, _ = validate_cases.validate_cases(p8)
            self.assertTrue(any("exige ao menos 1 item em requiredEvidence" in e for e in errs8), errs8)
            self.assertTrue(any("forbiddenClaims deve ser lista não vazia" in e for e in errs8), errs8)

            # M9: DECLINED sem expectedReasonCode
            m9 = [json.loads(line) for line in raw_lines]
            for row in m9:
                if row["caseId"] == "BI-EVAL-001":
                    row["expectedReasonCode"] = None
            p9 = tmp / "m9.jsonl"
            p9.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in m9) + "\n", encoding="utf-8")
            errs9, _ = validate_cases.validate_cases(p9)
            self.assertTrue(any("exige expectedReasonCode válido" in e for e in errs9), errs9)

    def test_contingency_rules_never_inflate_model_only_metrics(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            c1 = next(c for c in self.dev_cases if c["caseId"] == "BI-EVAL-001")
            c2 = next(c for c in self.dev_cases if c["caseId"] == "BI-EVAL-003")
            p1 = make_perfect_prediction(c1, variant="C", mode="REPLAY")
            # Caso 2 caiu em fallback RULES com contingency=True
            p2 = make_perfect_prediction(c2, variant="C", mode="RULES")
            p2["contingency"] = {"triggered": True, "reason": "MODEL_TIMEOUT"}
            pred_path = self._write_preds(Path(td), [p1, p2])

            summary = run_eval.run_evaluation(CASES_PATH, pred_path, split_filter="dev")
            c_data = summary["byVariant"]["C"]
            self.assertEqual(c_data["overall"]["executedCases"], 2)
            self.assertEqual(c_data["overall"]["metrics"]["contingencyRate"]["value"], 0.5)
            self.assertIn("REPLAY", c_data["byMode"])
            self.assertIn("RULES", c_data["byMode"])
            # Visão pura do modelo deve conter APENAS o caso 1 (REPLAY sem contingência)
            self.assertEqual(c_data["modelOnlyExcludingRulesAndContingency"]["executedCases"], 1)
            self.assertEqual(
                c_data["modelOnlyExcludingRulesAndContingency"]["metrics"]["contingencyRate"]["value"], 0.0
            )
            self.assertEqual(c_data["contingencyReasons"], {"MODEL_TIMEOUT": 1})
            self.assertIn("fora do Model-Only: `MODEL_TIMEOUT` 1.", run_eval.render_markdown(summary))


if __name__ == "__main__":
    unittest.main(verbosity=2)
