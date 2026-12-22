"""Paridade no dev com PostgreSQL real e Java simulado. Live local somente com opt-in."""

import asyncio
import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal
from unittest.mock import Mock
from uuid import UUID

import httpx
import psycopg
import pytest

from app.ai import build_model_client
from app.ai.intent import explicitly_out_of_scope
from app.api import diagnosis as api
from app.config import Settings
from app.domain.limits import UserLimiter
from app.domain.orchestrator import OUTSIDE
from app.integrations import java as java_module
from app.main import app
from app.retrieval.database import (
    ConnectedPolicies,
    DatabasePolicies,
    build_semantic_index,
    initialize_policies,
)
from evals.run_variants import (
    _SCENARIOS,
    FaultModelClient,
    TelemetryModelClientWrapper,
    _build_java_for_case,
    _load_scenarios,
    _run_single_case,
)

pytestmark = pytest.mark.skipif(not os.getenv("PARITY_DATABASE_URL"), reason="PostgreSQL local")


@pytest.mark.parametrize("history", [None, 0, 1, 3])
@pytest.mark.parametrize("variant", ["B", "C"])
def test_dev_api_parity(
    variant: Literal["B", "C"], history: int | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if variant == "C" and os.getenv("PARITY_OLLAMA") != "1":
        pytest.skip("C exige autorização de Ollama local")
    with _SCENARIOS.with_name("cases.jsonl").open(encoding="utf-8") as source:
        rows = [c for c in map(json.loads, source) if c["split"] == "dev"]
    assert len(rows) == 30
    scenarios = _load_scenarios(_SCENARIOS, {c["seedScenario"] for c in rows})
    if history is not None:
        rows = [c for c in rows if c["expectedIntent"] == "POLICY_INQUIRY"]
        assert len(rows) == 6
    with psycopg.connect(os.environ["PARITY_DATABASE_URL"]) as conn:
        secret = tmp_path / "password"
        secret.write_text(conn.info.password, encoding="utf-8")
        settings = Settings(
            ai_mode="rules" if variant == "B" else "live",
            enable_local_live_model=variant == "C",
            enable_streaming=True,
            live_explanation=False,
            db_host=conn.info.host,
            db_port=conn.info.port,
            db_user=conn.info.user,
            db_name=conn.info.dbname,
            db_password_file=secret,
        )
        repo = ConnectedPolicies(initialize_policies(conn), build_semantic_index(settings))
        monkeypatch.setitem(app.state._state, "settings", settings)
        monkeypatch.setitem(app.state._state, "policy_repo", DatabasePolicies(settings))
        model = (
            TelemetryModelClientWrapper(build_model_client(settings)) if variant == "C" else None
        )
        clock = Mock(wraps=datetime)
        monkeypatch.setattr(api, "datetime", clock)
        monkeypatch.setattr(java_module, "datetime", clock)

        async def compare() -> None:
            async with (
                app.router.lifespan_context(app),
                httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app), base_url="http://test"
                ) as client,
            ):
                for case in rows:
                    cid = case["caseId"]
                    clock.now.return_value = datetime.fromisoformat(case["timestampUtc"])
                    scenario = scenarios[case["seedScenario"]]
                    if history is not None:
                        attempts = [
                            scenarios["A"]
                            .attempts[0]
                            .model_copy(
                                update={
                                    "attemptId": UUID(int=i + 1),
                                    "ownerAlias": scenario.callerAlias,
                                    "occurredAt": clock.now.return_value - timedelta(days=i + 1),
                                }
                            )
                            for i in range(history)
                        ]
                        scenario = scenario.model_copy(update={"attempts": attempts})
                    pred = await _run_single_case(
                        case,
                        variant=variant,
                        repo=repo,
                        model_wrapper=model,
                        timeout_ms=8000,
                        scenario=scenario,
                    )
                    if history is not None:
                        assert pred["outcome"] == case["expectedOutcome"], cid
                        assert not pred["candidates"] and not pred["supportDraft"]
                        assert bool(pred["citations"]) == (pred["outcome"] == "EXPLAINED")
                    java, token, aid = _build_java_for_case(case, scenario)
                    monkeypatch.setitem(app.state._state, "java", java)
                    fault = (
                        FaultModelClient(scenario.modelState)
                        if (variant == "C" and scenario.modelState != "OK")
                        else None
                    )
                    monkeypatch.setitem(app.state._state, "model_client", fault)
                    body = {"question": case["input"]["question"]}
                    filters = case["input"]["semanticFilters"]
                    if aid:
                        body["attemptId"] = str(aid)
                    elif filters and filters["amountCents"] and filters["localDate"]:
                        body["filters"] = filters
                    for suffix in ("", "/stream"):
                        limiter = UserLimiter(10)
                        if scenario.rateLimitExceeded:
                            for _ in range(limiter.limit):
                                limiter.allow(scenario.callerAlias)
                        monkeypatch.setitem(app.state._state, "limiter", limiter)
                        response = await client.post(
                            "/v1/diagnoses" + suffix,
                            json=body,
                            headers={"Authorization": "Bearer " + token} if token else {},
                        )
                        assert response.status_code == pred["httpStatus"], (cid, suffix)
                        if response.status_code != 200:
                            assert response.json()["message"] == pred["message"], cid
                            assert pred["outcome"] is pred["predictedIntent"] is None
                            continue
                        if suffix:
                            assert response.text.count("event: result\n") == 1
                            data = json.loads(response.text.split("event: result\ndata: ")[1])
                        else:
                            data = response.json()
                        for key in (
                            "message",
                            "outcome",
                            "status",
                            "reasonCode",
                            "nextAction",
                            "mode",
                            "realModelStages",
                        ):
                            assert data[key] == pred[key], (cid, suffix, key)
                        assert data["candidates"] == (pred["candidates"] or []), cid
                        for value in (data["supportDraft"], pred["supportDraft"]):
                            if value:
                                value.pop("reference", None)
                        assert data["supportDraft"] == pred["supportDraft"], cid
                        assert [
                            (e["document"], e["version"], e["section"])
                            for e in data["evidence"]
                            if e["type"] == "POLICY"
                        ] == [
                            (e["document"], e["version"], e["section"]) for e in pred["citations"]
                        ], cid
                        if cid == "BI-EVAL-019":
                            assert data["evidence"][0]["section"] == "2.1"
                        if cid == "BI-EVAL-020":
                            assert data["evidence"][0]["version"] == "1"
                            assert "150,00" in data["message"]
                        if variant == "C" and scenario.modelState == "OK":
                            # O veto determinístico responde antes de chamar o modelo.
                            vetoed = OUTSIDE.search(body["question"]) or explicitly_out_of_scope(
                                body["question"]
                            )
                            assert data["realModelStages"] == ([] if vetoed else ["intent"]), cid

        asyncio.run(compare())
