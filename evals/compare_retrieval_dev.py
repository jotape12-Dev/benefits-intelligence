"""Experimento pareado de recuperação em dev. Executar com python -m evals.compare_retrieval_dev."""

import argparse
import asyncio
import json
import os
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
import psycopg

from app.retrieval import (
    DEFAULT_INDEX_VERSION,
    IndexMetadata,
    PolicyCategory,
    PolicyRepository,
    PolicySearchResult,
    apply_migrations,
)
from app.retrieval.database import ConnectedPolicies
from app.retrieval.embedding import LocalEmbedding
from evals.run_eval import run_evaluation
from evals.run_variants import (
    _MIGRATIONS_DIR,
    _POLICIES_DIR,
    _SCENARIOS,
    _load_scenarios,
    _run_single_case,
    _scenario_for_case,
)


class HybridRepository(PolicyRepository):
    """Mantém os critérios de consulta e autorização da variante B durante a comparação."""

    def __init__(self, conn: psycopg.Connection[tuple[object, ...]], client: httpx.Client) -> None:
        super().__init__(conn)
        self.provider = LocalEmbedding(client, query=True)
        tags = client.get("/api/tags").raise_for_status().json()["models"]
        (digest,) = (m["digest"] for m in tags if m["name"] == self.provider.model_name)
        self.version = f"embeddinggemma-{digest[:12]}-v1"
        self.ingest_directory(
            _POLICIES_DIR,
            metadata=IndexMetadata(
                index_version=self.version,
                search_mode="hybrid_rrf",
                embedding_model=self.provider.model_name,
                embedding_dim=self.provider.dimension,
            ),
            embedding_provider=LocalEmbedding(client, query=False),
        )

    def search_policy(
        self,
        query: str,
        *,
        decision_at: datetime,
        category: PolicyCategory | None = None,
        limit: int = 3,
        index_version: str = DEFAULT_INDEX_VERSION,
        min_rank: float = 0.01,
        min_term_coverage: float | None = None,
    ) -> PolicySearchResult:
        return self.search_hybrid(
            query,
            decision_at=decision_at,
            category=category,
            limit=limit,
            index_version=self.version,
            embedding_provider=self.provider,
            min_rank=min_rank,
            min_term_coverage=min_term_coverage,
        )


def compare_policies(path: Path, repo: PolicyRepository) -> None:
    """Mede recuperação isolada em dev-v2. O rótulo só indica o subconjunto a medir."""
    top1 = top3 = covered = empty = uncovered = 0
    with path.open(encoding="utf-8") as source:
        for line in source:
            row = json.loads(line)
            if row["split"] != "dev":
                raise ValueError("O arquivo de calibração deve conter apenas dev")
            if row["expectedIntent"] != "POLICY_INQUIRY":
                continue
            result = repo.search_policy(
                row["question"], decision_at=datetime.fromisoformat(row["asOfUtc"])
            )
            found = [(c.document, c.version, c.section) for c in result.citations]
            target = row["expectedPolicy"]
            if target is None:
                uncovered += 1
                empty += int(not found)
                continue
            key = (target["document"], target["version"], target["section"])
            covered += 1
            top1 += int(key in found[:1])
            top3 += int(key in found[:3])
    print(f"dev-v2 Hit@1 {top1}/{covered}, Hit@3 {top3}/{covered}, sem fonte {empty}/{uncovered}")


async def compare(intent_dev: Path | None) -> None:
    with _SCENARIOS.with_name("cases.jsonl").open(encoding="utf-8") as source:
        cases = [c for c in map(json.loads, source) if c["split"] == "dev"]
    definitions = _load_scenarios(_SCENARIOS, {c["seedScenario"] for c in cases})
    with (
        TemporaryDirectory() as directory,
        psycopg.connect(os.environ["DATABASE_URL"]) as conn,
        httpx.Client(base_url="http://127.0.0.1:11434", trust_env=False, timeout=6) as client,
    ):
        dev = Path(directory) / "dev.jsonl"
        dev.write_text("".join(json.dumps(c) + "\n" for c in cases), encoding="utf-8")
        apply_migrations(conn, _MIGRATIONS_DIR)
        fts = PolicyRepository(conn)
        fts.ingest_directory(_POLICIES_DIR)
        hybrid = HybridRepository(conn, client)
        for name, repo in (("fts", fts), (hybrid.version, hybrid)):
            if intent_dev is not None:
                print(name)
                compare_policies(intent_dev, repo)
            pairs = []
            for case in cases:
                pred = await _run_single_case(
                    case,
                    variant="B",
                    repo=ConnectedPolicies(repo),
                    model_wrapper=None,
                    timeout_ms=8000,
                    scenario=_scenario_for_case(case, definitions),
                )
                pairs.append((case, pred))
            predictions = Path(directory) / "predictions.jsonl"
            predictions.write_text(
                "".join(json.dumps(p) + "\n" for _, p in pairs), encoding="utf-8"
            )
            result = run_evaluation(dev, predictions, split_filter="dev")["byVariant"]["B"][
                "overall"
            ]
            print(name, json.dumps(result["metrics"], ensure_ascii=False))
            print(
                "Desvios de resultado",
                [c["caseId"] for c, p in pairs if c["expectedOutcome"] != p["outcome"]],
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--intent-dev", type=Path, help="Caminho para dev_intent_v2.jsonl")
    asyncio.run(compare(parser.parse_args().intent_dev))
