import asyncio
import json
import re
import sqlite3
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.api.merchants import router as merchants_router
from app.api.ops import router
from app.api.reports import router as reports_router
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
    assert OPERATIONS.read_text(encoding="utf-8") == schema(
        router, merchants_router, reports_router
    )


def test_panel_announces_errors_as_alert() -> None:
    page = call("/ops", token=None).text
    assert '<p id="status" role="status"' in page
    assert '<p id="error" role="alert">' in page and '<p id="report-error" role="alert">' in page
    script = call("/ops/panel.js", token=None).text
    assert '$("error").textContent = error.message;' in script
    assert '$("status").textContent = error.message' not in script


def test_panel_shows_every_instant_in_sao_paulo() -> None:
    script = call("/ops/panel.js", token=None).text
    assert 'const ZONE = {timeZone: "America/Sao_Paulo"};' in script
    # Data só é formatada nas duas funções que fixam o fuso.
    assert re.findall(r"new Date\([^)]*\)\.toLocale\w+\(.*\)", script) == [
        'new Date(value).toLocaleDateString("pt-BR", ZONE)',
        'new Date(value).toLocaleString("pt-BR", ZONE)',
    ]
    # Nenhum instante do contrato chega à tela como veio (UTC).
    instants = re.findall(r"(\w*\(?)\b\w+(?:\.evidence)?\.(?:\w+Utc|\w+At|at)\b(?!\()", script)
    assert len(instants) == 10 and set(instants) == {"spDay(", "spTime("}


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


REPORTS = "/v1/ops/reports"
REPORT_ID = "REP-M6-0001"
DECIDE = f"{REPORTS}/{REPORT_ID}/reviews"
DECISION = {
    "version": 1,
    "reviewedClass": "terminal",
    "merchantId": None,
    "justification": "Revisão sintética de terminal.",
}


@pytest.fixture
def projection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "review.jsonl"
    monkeypatch.setattr(app.state.settings, "ops_reports_file", path)
    path.write_text(
        json.dumps(
            dict(
                reportId=REPORT_ID,
                alertId=None,
                suggestedClass="outros",
                merchantId=None,
                needsUnitConfirmation=True,
                candidateMerchantIds=list(UNITS)[:2],
            )
        )
    )
    return path


@pytest.mark.parametrize("token", [None, "colaborador", "rh"])
def test_report_auth_first(projection: Path, token: str | None) -> None:
    assert call(REPORTS, token=token).status_code == 401
    assert call(DECIDE, {}, token).status_code == 401


def test_excerpt_allowlist_and_escape(
    projection: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import hashlib

    from app.operations import report_reviews

    excerpt = "<b>Trecho sintético & teste</b>"
    data = json.dumps({REPORT_ID: excerpt}).encode()
    source = projection.with_name("excerpts.json")
    source.write_bytes(data)
    assert call(REPORTS).json()["items"][0]["excerpt"] is None
    monkeypatch.setattr(report_reviews, "EXCERPTS", hashlib.sha256(data).hexdigest())
    original = json.loads(projection.read_text())
    projection.write_text(
        json.dumps(original) + "\n" + json.dumps({**original, "reportId": "REP-M6-9999"})
    )
    response = call(REPORTS)
    allowed, unknown = response.json()["items"]
    assert allowed["excerpt"] == excerpt and unknown["excerpt"] is None
    assert b"<b>" not in response.content and b"&" not in response.content
    assert response.headers["cache-control"] == "no-store"
    script = call("/ops/panel.js", token=None).text
    assert '$("excerpt").textContent' in script and "innerHTML" not in script
    assert call(DECIDE, {**DECISION, "justification": excerpt}).status_code == 422
    assert call(DECIDE, DECISION).status_code == 200
    assert excerpt not in caplog.text
    with ReviewStore(app.state.settings.ops_db_file).connect() as db:
        assert excerpt not in str(
            [tuple(row) for row in db.execute("SELECT * FROM report_reviews")]
        )


def test_class_audit_and_unit_confirmation(projection: Path) -> None:
    baseline = call(BASE).json()
    assert call(DECIDE, {**DECISION, "merchantId": list(UNITS)[2]}).status_code == 422
    first = call(DECIDE, DECISION).json()
    assert first["suggestedClass"] == "outros" and first["needsUnitConfirmation"]
    assert call(DECIDE, DECISION).status_code == 409
    mid = next(iter(UNITS))
    second = call(DECIDE, {**DECISION, "version": 2, "merchantId": mid}).json()
    assert second == call(REPORTS).json()["items"][0]
    assert second["version"] == 3 and not second["needsUnitConfirmation"]
    assert second["suggestedClass"] == "outros"
    assert [r["reviewedClass"] for r in second["reviews"]] == ["terminal", "terminal"]
    assert second["reviews"][-1]["merchantId"] == mid
    assert call(BASE).json() == baseline
    for sql in (
        "UPDATE report_reviews SET reviewed_class='acesso'",
        "DELETE FROM report_reviews",
        "INSERT OR REPLACE INTO report_reviews SELECT * FROM report_reviews",
    ):
        with (
            ReviewStore(app.state.settings.ops_db_file).connect() as db,
            pytest.raises(sqlite3.IntegrityError, match="immutable review"),
        ):
            db.execute(sql)


def test_without_candidates_and_bad_inputs(projection: Path) -> None:
    data = json.loads(projection.read_text())
    projection.write_text(json.dumps({**data, "candidateMerchantIds": []}))
    assert call(DECIDE, {**DECISION, "merchantId": next(iter(UNITS))}).status_code == 422
    for patch in (
        {"reviewedClass": "arbitraria"},
        {"justification": "curta"},
        {"version": "1"},
        {"excerpt": "x"},
    ):
        assert call(DECIDE, {**DECISION, **patch}).status_code == 422
    assert call(DECIDE.replace(REPORT_ID, "x"), DECISION).status_code == 404
    assert call(DECIDE, DECISION).json()["needsUnitConfirmation"]
    projection.write_text(json.dumps({**data, "text": "nao permitido"}))
    assert call(REPORTS).status_code == 503


def test_concurrent_report_reviews(projection: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=6) as pool:
        responses = list(pool.map(lambda _: call(DECIDE, DECISION).status_code, range(6)))
    assert sorted(responses) == [200] + [409] * 5
    assert len(call(REPORTS).json()["items"][0]["reviews"]) == 1
