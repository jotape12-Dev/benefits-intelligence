import asyncio
import json
import sqlite3
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.api.merchants import router as merchants_router
from app.api.ops import router
from app.export_contract import OPERATIONS, schema
from app.main import app
from app.operations.contract import EXAMPLES, UNITS
from app.operations.queue import ReviewStore, VersionConflict

TOKEN = "operador-sintetico-de-teste-0123456789"
ALERT = json.loads(EXAMPLES.read_text(encoding="utf-8").splitlines()[0])
BASE = "/v1/ops/alerts"
REVIEWS = f"{BASE}/{ALERT['id']}/reviews"
BODY = {"state": "IN_REVIEW", "version": 1, "justification": "Conferir o terminal da unidade."}


@pytest.fixture(autouse=True)
def ops(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "token").write_text(TOKEN)
    for name, value in {
        "enable_merchants": True,
        "ops_token_file": tmp_path / "token",
        "ops_db_file": tmp_path / "ops.sqlite3",
        "ops_alerts_file": EXAMPLES,
    }.items():
        monkeypatch.setattr(app.state.settings, name, value)


def call(path: str, body: Any = None, token: str | None = TOKEN) -> httpx.Response:
    async def run() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            method = "GET" if body is None else "POST"
            return await client.request(method, path, headers=headers, json=body)

    return asyncio.run(run())


@pytest.mark.parametrize("token", [None, "eyJhbGciOiJIUzI1NiJ9.rh.fake", TOKEN + "x"])
def test_requires_operator(token: str | None) -> None:
    for path, body in [(BASE, None), (f"{BASE}/{ALERT['id']}", None), (REVIEWS, BODY)]:
        response = call(path, body, token)
        assert response.status_code == 401
        assert ALERT["merchantId"] not in response.text


@pytest.mark.parametrize(
    "setting,value", [("enable_merchants", False), ("ops_token_file", Path("x"))]
)
def test_unconfigured(monkeypatch: pytest.MonkeyPatch, setting: str, value: object) -> None:
    monkeypatch.setattr(app.state.settings, setting, value)
    assert call(BASE).status_code == 503


def test_review_cycle_with_audit_and_lock() -> None:
    items = call(BASE).json()["items"]
    assert len(items) == 4 and items[0]["displayStatus"] == "UNDER_VERIFICATION"
    assert items[0]["unitName"] == UNITS[items[0]["merchantId"]]["name"]
    updated = call(REVIEWS, BODY).json()
    assert (updated["state"], updated["version"]) == ("IN_REVIEW", 2)
    assert call(REVIEWS, BODY).status_code == 409
    closing = {**BODY, "state": "DISMISSED", "version": 2}
    assert call(REVIEWS, closing).status_code == 200
    trail = call(f"{BASE}/{ALERT['id']}").json()["reviews"]
    assert [(r["from_state"], r["state"], r["version"]) for r in trail] == [
        ("OPEN", "IN_REVIEW", 2),
        ("IN_REVIEW", "DISMISSED", 3),
    ]
    assert all(r["operator"] == "operador-demo" and r["justification"] and r["at"] for r in trail)


@pytest.mark.parametrize(
    "change",
    [
        {"justification": "curta"},
        {"justification": " " * 20},
        {"state": "BLOCKED"},
        {"state": "RESOLVED"},
        {"version": "1"},
        {"merchantId": "x"},
    ],
)
def test_invalid_review(change: dict[str, object]) -> None:
    response = call(REVIEWS, {**BODY, **change})
    assert response.status_code == 422
    assert "curta" not in response.text
    assert call(f"{BASE}/{ALERT['id']}").json()["version"] == 1


def test_unknown_alert_and_broken_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert call(f"{BASE}/nao-existe").status_code == 404
    assert call(f"{BASE}/nao-existe/reviews", BODY).status_code == 404
    bad = tmp_path / "bad.jsonl"
    bad.write_text(json.dumps({**ALERT, "state": "BLOCKED"}) + "\n")
    monkeypatch.setattr(app.state.settings, "ops_alerts_file", bad)
    assert call(BASE).status_code == 503


def test_concurrent_reviews_have_one_winner(tmp_path: Path) -> None:
    store = ReviewStore(tmp_path / "race.sqlite3")

    async def attempt() -> bool:
        try:
            await asyncio.to_thread(
                store.review,
                {"id": "a", "state": "OPEN", "version": 1},
                1,
                "IN_REVIEW",
                "justificativa",
                "op",
            )
        except VersionConflict:
            return False
        return True

    async def run() -> list[bool]:
        return await asyncio.gather(*(attempt() for _ in range(8)))

    assert sum(asyncio.run(run())) == 1
    assert len(store.history("a")) == 1


def test_panel_and_contract() -> None:
    page = call("/ops", token=None)
    assert (
        page.status_code == 200 and "default-src 'self'" in page.headers["content-security-policy"]
    )
    assert not any(unit["name"] in page.text for unit in UNITS.values())
    script = call("/ops/panel.js", token=None).text
    assert "innerHTML" not in script and "localStorage" not in script
    assert OPERATIONS.read_text(encoding="utf-8") == schema(router, merchants_router)


@pytest.mark.parametrize("token,expected", [(None, 401), ("incorreto", 401), (TOKEN, 422)])
@pytest.mark.parametrize("body", [b"{", b"{}", b""])
def test_auth_before_body(token: str | None, expected: int, body: bytes) -> None:
    async def run() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            headers = {"Content-Type": "application/json"}
            if token:
                headers["Authorization"] = "Bearer " + token
            return await client.post(REVIEWS, content=body, headers=headers)

    assert asyncio.run(run()).status_code == expected


def test_immutable_audit(tmp_path: Path) -> None:
    assert call(REVIEWS, BODY).status_code == 200
    store = ReviewStore(tmp_path / "ops.sqlite3")
    original = store.history(ALERT["id"])
    assert len(original) == 1
    for sql in (
        "UPDATE reviews SET state='CONFIRMED'",
        "DELETE FROM reviews",
        "INSERT OR REPLACE INTO reviews (alert_id,version) SELECT alert_id,version FROM reviews",
    ):
        with store.connect() as db, pytest.raises(sqlite3.IntegrityError, match="immutable review"):
            db.execute(sql)
    assert store.history(ALERT["id"]) == original


@pytest.mark.parametrize("display", ["RECENT_ACTIVITY", "INSUFFICIENT_DATA"])
def test_information_is_read_only(display: str) -> None:
    row = next(a for a in call(BASE).json()["items"] if a["displayStatus"] == display)
    assert row["allowedStates"] == []
    path = f"{BASE}/{row['id']}"
    before = call(path).json()
    response = call(path + "/reviews", {**BODY, "version": row["version"]})
    assert response.status_code == 422 and "somente para leitura" in response.json()["message"]
    assert before["allowedStates"] == [] and call(path).json() == before
