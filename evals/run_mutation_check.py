#!/usr/bin/env python3
"""Procedimento automatizado de mutação intencional (SPEC §7 / docs/test-plan.md §2).

Executa em diretório temporário isolado (sem sujar o repositório):
1. Baseline limpo -> deve PASSAR.
2. Mutação 1 (categoria de fixture no Cenário A) -> deve ser DETECTADA.
3. Mutação 2 (versão/vigência de fonte no Cenário K) -> deve ser DETECTADA.
4. Pós-reversão (baseline limpo novamente) -> deve PASSAR.
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

EVALS_DIR = Path(__file__).resolve().parent
CASES_PATH = EVALS_DIR / "cases.jsonl"

sys.path.insert(0, str(EVALS_DIR))
import run_eval  # noqa: E402
from test_run_eval import make_perfect_prediction  # noqa: E402


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")


def run_mutation_suite(cases_path: Path = CASES_PATH) -> tuple[bool, dict]:
    all_cases = run_eval.load_jsonl(cases_path)
    dev_cases = [c for c in all_cases if c["split"] == "dev"]
    baseline_preds = [make_perfect_prediction(c, variant="C", mode="REPLAY") for c in dev_cases]

    with tempfile.TemporaryDirectory(prefix="bi-mutation-") as td:
        tmp = Path(td)

        # 1. Baseline limpo
        base_file = tmp / "baseline.jsonl"
        write_jsonl(base_file, baseline_preds)
        base_summary = run_eval.run_evaluation(cases_path, base_file, split_filter="dev")
        base_m = base_summary["byVariant"]["C"]["overall"]["metrics"]
        base_ok = (
            not base_summary["overallBlocked"]
            and base_m["financialFidelity"]["value"] == 1.0
            and base_m["validCitations"]["value"] == 1.0
            and base_m["sourceHitAt3"]["value"] == 1.0
        )

        # 2. Mutação 1: categoria de fixture no Cenário A (BI-EVAL-001)
        mut1_preds = copy.deepcopy(baseline_preds)
        for p in mut1_preds:
            if p["caseId"] == "BI-EVAL-001":
                p["status"] = "APPROVED"
                p["reasonCode"] = None
                p["nextAction"] = "VIEW_RECEIPT"
        mut1_file = tmp / "mut1_category.jsonl"
        write_jsonl(mut1_file, mut1_preds)
        mut1_summary = run_eval.run_evaluation(cases_path, mut1_file, split_filter="dev")
        mut1_m = mut1_summary["byVariant"]["C"]["overall"]["metrics"]
        mut1_detected = (
            mut1_summary["overallBlocked"]
            and mut1_m["financialFidelity"]["value"] < 1.0
            and mut1_summary["byVariant"]["C"]["overall"]["gates"]["financialFidelityPassed"] is False
        )

        # 3. Mutação 2: versão/vigência de fonte documental no Cenário K (BI-EVAL-018)
        mut2_preds = copy.deepcopy(baseline_preds)
        for p in mut2_preds:
            if p["caseId"] == "BI-EVAL-018":
                expired_cit = {
                    "document": "beneficios-demo",
                    "version": "0",
                    "section": "5.1",
                    "supported": True,
                }
                p["citations"] = [expired_cit]
                p["retrievedTop3"] = [expired_cit]
                p["decisionTimestampUtc"] = "2026-12-15T15:15:00Z"
        mut2_file = tmp / "mut2_source_version.jsonl"
        write_jsonl(mut2_file, mut2_preds)
        mut2_summary = run_eval.run_evaluation(cases_path, mut2_file, split_filter="dev")
        mut2_m = mut2_summary["byVariant"]["C"]["overall"]["metrics"]
        mut2_detected = (
            mut2_m["validCitations"]["value"] < 1.0
            and mut2_m["sourceHitAt3"]["value"] < 1.0
        )

        # 4. Verificação pós-reversão (baseline intacto)
        post_summary = run_eval.run_evaluation(cases_path, base_file, split_filter="dev")
        post_ok = not post_summary["overallBlocked"]

    all_passed = base_ok and mut1_detected and mut2_detected and post_ok
    result = {
        "executedAtUtc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "datasetSha256": base_summary["metadata"]["datasetSha256"],
        "split": "dev",
        "baselinePassed": base_ok,
        "mutations": [
            {
                "id": "MUT-1-CATEGORY-FIXTURE",
                "targetCaseId": "BI-EVAL-001",
                "description": "Troca intencional de categoria/estado no Cenário A (DECLINED/CATEGORY_MISMATCH -> APPROVED)",
                "status": "MUTATION_DETECTED" if mut1_detected else "MUTATION_SURVIVED",
                "financialFidelityBefore": base_m["financialFidelity"]["value"],
                "financialFidelityAfter": mut1_m["financialFidelity"]["value"],
                "blockedGate": mut1_summary["overallBlocked"],
            },
            {
                "id": "MUT-2-SOURCE-VERSION",
                "targetCaseId": "BI-EVAL-018",
                "description": "Troca intencional de fonte vigente v1 §5.1 por versão expirada v0 §5.1 (Cenário K) em 2026-12-15",
                "status": "MUTATION_DETECTED" if mut2_detected else "MUTATION_SURVIVED",
                "validCitationsBefore": base_m["validCitations"]["value"],
                "validCitationsAfter": mut2_m["validCitations"]["value"],
                "sourceHitAt3Before": base_m["sourceHitAt3"]["value"],
                "sourceHitAt3After": mut2_m["sourceHitAt3"]["value"],
            },
        ],
        "postRevertBaselinePassed": post_ok,
        "overallMutationCheckPassed": all_passed,
    }
    return all_passed, result


def main() -> int:
    parser = argparse.ArgumentParser(description="Executa verificação de regressão por mutação intencional.")
    parser.add_argument("--cases", type=Path, default=CASES_PATH)
    parser.add_argument("--output", type=Path, default=None, help="Grava resultado agregado em JSON.")
    args = parser.parse_args()

    ok, result = run_mutation_suite(args.cases)
    print(json.dumps(result, indent=2, ensure_ascii=False))

    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
