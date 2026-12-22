"""Prova de detecção de regressão no ambiente de teste (SPEC §7).

Diferente de `run_mutation_check.py`, que adultera predições para testar o
avaliador, este procedimento executa o produto (variante B: regras e busca
textual em PostgreSQL real, o modo padrão) sobre o split dev em quatro fases:

1. linha de base com fixtures e corpus originais;
2. mutação de fixture: a carteira do cenário A passa a ter a mesma categoria
   da loja; o Java simulado registra a aprovação, como o Java real faria;
3. mutação de fonte: a seção 2.1 de categorias passa da versão 1 para a 9
   num corpus copiado;
4. reversão: confere que nenhum arquivo do repositório mudou e repete a base.

Cada fase usa um PostgreSQL temporário e limpo, com migrações aplicadas do
zero. Só o resultado agregado vai para `evals/results/mutation-check/`. Sai
com código 1 se a base falhar, se uma mutação não for detectada ou se a
reversão não reproduzir a base.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import psycopg

from app.retrieval.database import ConnectedPolicies
from app.retrieval.store import PolicyRepository, apply_migrations
from evals.dev import postgres
from evals.run_eval import load_jsonl, run_evaluation
from evals.run_variants import _load_scenarios, _run_single_case, _scenario_for_case

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "evals" / "cases.jsonl"
SCENARIOS = ROOT / "evals" / "scenarios.json"
POLICIES = ROOT / "fixtures" / "policies"
MIGRATIONS = ROOT / "migrations"
OUT = ROOT / "evals" / "results" / "mutation-check"
FIXTURE_SCENARIO = "A"
SOURCE_FILE = "beneficios-demo_v1_s2.1_categorias.md"
SOURCE_KEY = ("beneficios-demo", "1", "2.1")
# Piso da linha de base no dev (variante B). Qualquer perda de fonte no corpus ou na busca
# reprova a CI, não só as mutações provocadas. Ajustar exige decisão registrada.
BASELINE_FLOOR = {"financialFidelity": 1.0, "sourceHitAt3": 1.0, "requiredCitationCoverage": 1.0}


def tree_sha256(paths: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in paths:
        files = sorted(p for p in path.rglob("*") if p.is_file()) if path.is_dir() else [path]
        for file in files:
            digest.update(str(file.relative_to(ROOT)).encode())
            digest.update(hashlib.sha256(file.read_bytes()).digest())
    return digest.hexdigest()


def run_phase(work: Path, name: str, scenarios: Path, policies: Path) -> dict[str, Any]:
    dev = [row for row in load_jsonl(CASES) if row["split"] == "dev"]
    cases = work / "dev.jsonl"
    cases.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in dev))
    definitions = _load_scenarios(scenarios, {row["seedScenario"] for row in dev})
    preds = work / f"{name}.jsonl"
    with postgres() as url, psycopg.connect(url) as conn:
        migrations = apply_migrations(conn, MIGRATIONS)
        repo = PolicyRepository(conn)
        repo.ingest_directory(policies)
        rows = [
            asyncio.run(
                _run_single_case(
                    case,
                    variant="B",
                    repo=ConnectedPolicies(repo),
                    model_wrapper=None,
                    timeout_ms=8000,
                    scenario=_scenario_for_case(case, definitions),
                )
            )
            for case in dev
        ]
    preds.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
    summary = run_evaluation(cases, preds, split_filter="dev")
    overall = summary["byVariant"]["B"]["overall"]
    metrics = overall["metrics"]
    errors = overall.get("errorsSample", [])
    pick = ("financialFidelity", "sourceHitAt3", "validCitations", "requiredCitationCoverage")
    return {
        "migrationsAppliedOnCleanDb": len(migrations),
        "blocked": summary["overallBlocked"],
        "metrics": {
            k: {f: metrics[k].get(f) for f in ("numerator", "denominator", "value")}
            for k in pick
            if k in metrics
        },
        "financialFailures": sorted(
            {e["caseId"] for e in errors if e.get("metric") == "financialFidelity"}
        ),
        "sourceMisses": sorted({e["caseId"] for e in errors if e.get("metric") == "sourceHitAt3"}),
    }


def num(phase: dict[str, Any], metric: str) -> int:
    return int(phase["metrics"][metric]["numerator"] or 0)


def main() -> int:
    guarded = [CASES, SCENARIOS, POLICIES, MIGRATIONS]
    before = tree_sha256(guarded)
    dev = [row for row in load_jsonl(CASES) if row["split"] == "dev"]
    fixture_cases = sorted(c["caseId"] for c in dev if c["seedScenario"] == FIXTURE_SCENARIO)
    source_cases = sorted(
        c["caseId"]
        for c in dev
        if any(
            (e.get("document"), e.get("version"), e.get("section")) == SOURCE_KEY
            for e in c["requiredEvidence"]
            if e.get("type") == "POLICY"
        )
    )
    phases: dict[str, Any] = {}
    with TemporaryDirectory(prefix="bi-mutation-") as directory:
        work = Path(directory)
        phases["baseline"] = run_phase(work, "baseline", SCENARIOS, POLICIES)

        payload = json.loads(SCENARIOS.read_text(encoding="utf-8"))
        mutated = copy.deepcopy(payload)
        for attempt in mutated["scenarios"][FIXTURE_SCENARIO]["attempts"]:
            attempt["walletCategory"] = attempt["acceptedCategory"]
            attempt["status"] = "APPROVED"
            attempt["reasonCode"] = None
        mutated_scenarios = work / "scenarios-mutated.json"
        mutated_scenarios.write_text(json.dumps(mutated, ensure_ascii=False))
        phases["fixtureCategory"] = run_phase(work, "fixture", mutated_scenarios, POLICIES)

        corpus = work / "policies"
        shutil.copytree(POLICIES, corpus)
        target = corpus / SOURCE_FILE
        text = target.read_text(encoding="utf-8")
        if 'version: "1"' not in text:
            raise SystemExit(f"Front-matter inesperado em {SOURCE_FILE}.")
        target.write_text(text.replace('version: "1"', 'version: "9"', 1), encoding="utf-8")
        phases["sourceVersion"] = run_phase(work, "source", SCENARIOS, corpus)

        after = tree_sha256(guarded)
        phases["reverted"] = run_phase(work, "reverted", SCENARIOS, POLICIES)

    base, fix, src, rev = (
        phases[k] for k in ("baseline", "fixtureCategory", "sourceVersion", "reverted")
    )
    checks = {
        "baselinePasses": not base["blocked"]
        and all(
            (base["metrics"][k]["value"] or 0.0) >= floor for k, floor in BASELINE_FLOOR.items()
        ),
        "fixtureMutationDetected": fix["blocked"]
        and num(fix, "financialFidelity") < num(base, "financialFidelity")
        and bool(set(fix["financialFailures"]) & set(fixture_cases)),
        "sourceMutationDetected": num(src, "sourceHitAt3") < num(base, "sourceHitAt3")
        and bool(set(src["sourceMisses"]) & set(source_cases)),
        "repositoryUnchanged": before == after,
        "revertedEqualsBaseline": rev == base,
    }
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=False
    ).stdout.strip()
    result = {
        "procedure": "evals/mutation_fixture_check.py (variante B, split dev, Java simulado)",
        "codeCommit": commit or None,
        "guardedFilesSha256": before,
        "mutations": {
            "fixtureCategory": f"cenário {FIXTURE_SCENARIO}: walletCategory := acceptedCategory, "
            "Java simulado registra APPROVED",
            "sourceVersion": f"{SOURCE_FILE}: version 1 -> 9 em cópia do corpus",
        },
        "casesUsingMutatedFixture": fixture_cases,
        "casesRequiringMutatedSource": source_cases,
        "baselineFloor": BASELINE_FLOOR,
        "phases": phases,
        "checks": checks,
        "passed": all(checks.values()),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "summary.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    )
    print(json.dumps(checks, ensure_ascii=False), f"\n{OUT}/summary.json")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
