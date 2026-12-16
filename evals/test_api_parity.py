"""Paridade no dev com PostgreSQL real e Java simulado. Live local somente com opt-in."""

import asyncio
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Literal
from unittest.mock import Mock

import httpx
import psycopg
import pytest

from app.ai import build_model_client
from app.api import diagnosis as api
from app.config import Settings
from app.domain.limits import UserLimiter
from app.integrations import java as java_module
from app.main import app
from app.retrieval.database import DatabasePolicies, initialize_policies
from evals.run_variants import (
    _SCENARIOS,
    FaultModelClient,
    TelemetryModelClientWrapper,
    _build_java_for_case,
    _load_scenarios,
    _run_single_case,
)

pytestmark = pytest.mark.skipif(not os.getenv("PARITY_DATABASE_URL"), reason="PostgreSQL local")


@pytest.mark.parametrize("variant", ["B", "C"])
def test_dev_api_parity(
    variant: Literal["B", "C"], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if variant == "C" and os.getenv("PARITY_OLLAMA") != "1":
        pytest.skip("C exige autorização de Ollama local")
    with _SCENARIOS.with_name("cases.jsonl").open(encoding="utf-8") as source:
        rows = [c for c in map(json.loads, source) if c["split"] == "dev"]
    assert len(rows) == 30
    scenarios = _load_scenarios(_SCENARIOS, {c["seedScenario"] for c in rows})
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
        repo = initialize_policies(conn)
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
                    pred = await _run_single_case(
                        case,
                        variant=variant,
                        repo=repo,
                        model_wrapper=model,
                        timeout_ms=8000,
                        scenario=scenario,
                    )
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
                        if cid == "BI-EVAL-020":
                            assert data["evidence"][0]["version"] == "1"
                            assert "150,00" in data["message"]
                        if variant == "C" and scenario.modelState == "OK":
                            assert data["realModelStages"] == ["intent"], cid

        asyncio.run(compare())
