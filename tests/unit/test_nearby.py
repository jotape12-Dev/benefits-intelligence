import asyncio
import logging
from datetime import date
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest

from app.domain.limits import UserLimiter
from app.integrations.java import FakeJavaClient
from app.main import app
from app.operations.contract import EXAMPLES, UNITS, read_alerts
from app.operations.nearby import nearby, status

PATH = "/v1/merchants/nearby"
ALERTS = read_alerts(EXAMPLES)
UNIT = UNITS[ALERTS[0]["merchantId"]]
TODAY = date(2026, 12, 15)


@pytest.fixture(autouse=True)
def services(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeJavaClient({"ana": ()}, sessions={"a": "ana"}, forbidden=("rh",))
    monkeypatch.setitem(app.state._state, "java", fake)
    monkeypatch.setitem(app.state._state, "limiter", UserLimiter(100))
    monkeypatch.setattr(app.state.settings, "enable_merchants", True)
    monkeypatch.setattr(app.state.settings, "ops_alerts_file", EXAMPLES)
    monkeypatch.setattr(app.state.settings, "ops_db_file", tmp_path / "ops.sqlite3")


def get(params: dict[str, Any], token: str | None = "a") -> httpx.Response:
    async def run() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            return await client.get(PATH, params=params, headers=headers)

    return asyncio.run(run())


def point() -> dict[str, Any]:
    c = UNIT["coordinates"]
    return {"category": UNIT["category"], "lat": c["lat"], "lon": c["lon"], "radiusM": 5000}


def test_filters_orders_and_hides_location(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO):
        response = get(point())
    assert response.status_code == 200
    items = response.json()["items"]
    assert items and all(m["category"] == UNIT["category"] for m in items)
    distances = [m["approximateDistanceM"] for m in items]
    assert distances == sorted(distances) and all(d % 500 == 0 for d in distances)
    assert not {"lat", "lon", "coordinates"} & items[0].keys()
    assert str(UNIT["coordinates"]["lat"]) not in "".join(
        r.getMessage() for r in caplog.records if r.name.startswith("app")
    )


def test_neighborhood_alternative() -> None:
    response = get({"category": UNIT["category"], "neighborhood": UNIT["neighborhood"].upper()})
    items = response.json()["items"]
    assert items and all(m["neighborhood"] == UNIT["neighborhood"] for m in items)
    assert all(m["approximateDistanceM"] is None for m in items)


def test_rounding_ignores_precise_position() -> None:
    args = (UNIT["category"], ALERTS, TODAY)
    assert nearby(*args, point=(-23.5512, -46.6331)) == nearby(*args, point=(-23.5489, -46.6349))


def test_unit_not_yet_open_is_excluded() -> None:
    assert not nearby(UNIT["category"], ALERTS, date(2000, 1, 1), neighborhood=UNIT["neighborhood"])


def test_status() -> None:
    alert = ALERTS[0]
    key = alert["merchantId"]
    assert status(key, [alert])[0] == "UNDER_VERIFICATION"
    assert status(key, [{**alert, "state": "CONFIRMED"}])[0] == "UNDER_VERIFICATION"
    for state in ("DISMISSED", "RESOLVED"):
        assert status(key, [{**alert, "state": state}]) == ("INSUFFICIENT_DATA", None)
    assert status(key, []) == ("INSUFFICIENT_DATA", None)


@pytest.mark.parametrize(
    "params,token,code",
    [
        (point(), None, 401),
        (point(), "invalida", 401),
        (point(), "rh", 403),
        ({"category": "REFEICAO"}, "a", 422),
        ({"category": "REFEICAO", "lat": -23.5}, "a", 422),
        ({**point(), "neighborhood": "x"}, "a", 422),
        ({**point(), "radiusM": 50000}, "a", 422),
        ({**point(), "lat": "nan"}, "a", 422),
        ({**point(), "category": "COMBUSTIVEL"}, "a", 422),
    ],
)
def test_refusals(params: dict[str, Any], token: str | None, code: int) -> None:
    response = get(params, token)
    assert response.status_code == code
    assert response.json().keys() == {"code", "message", "requestId"}
    assert UUID(response.json()["requestId"]).version == 4


def test_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app.state.settings, "enable_merchants", False)
    assert get(point()).status_code == 503


def test_active_incident_precedes_latest_information() -> None:
    incident = {**ALERTS[0], "updatedAt": "2026-12-04T03:00:00Z"}
    recent = {**incident, "displayStatus": "RECENT_ACTIVITY", "updatedAt": "2026-12-10T03:00:00Z"}
    small = {**incident, "displayStatus": "INSUFFICIENT_DATA", "updatedAt": "2026-12-14T03:00:00Z"}
    key = incident["merchantId"]
    assert status(key, [small, recent, incident]) == ("UNDER_VERIFICATION", date(2026, 12, 4))
    assert status(key, [small, recent, {**incident, "state": "DISMISSED"}]) == (
        "INSUFFICIENT_DATA",
        date(2026, 12, 14),
    )


def test_review_never_changes_catalog_eligibility() -> None:
    alert = ALERTS[0]

    def eligible(signals: list[dict[str, Any]]) -> set[tuple[str, str]]:
        items = nearby(UNIT["category"], signals, TODAY, neighborhood=UNIT["neighborhood"])
        return {(m["merchantId"], m["category"]) for m in items}

    baseline = eligible([])
    assert (alert["merchantId"], UNIT["category"]) in baseline
    for state in ("OPEN", "IN_REVIEW", "CONFIRMED", "DISMISSED", "RESOLVED"):
        assert eligible([{**alert, "state": state}]) == baseline
