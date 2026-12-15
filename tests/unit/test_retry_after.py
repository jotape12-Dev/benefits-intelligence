import asyncio
import json
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest

from app.domain.limits import UserLimiter
from app.integrations.java import FakeJavaClient
from app.main import app

DIAGNOSIS = {"question": "?", "attemptId": str(UUID(int=1))}
SEARCH = {"question": "?"}
NEARBY = "/v1/merchants/nearby?category=REFEICAO&neighborhood=x"
ROUTES = [
    ("POST", "/v1/diagnoses", SEARCH),
    ("POST", "/v1/diagnoses/stream", SEARCH),
    ("GET", "/v1/attempts", None),
    ("GET", NEARBY, None),
]


@pytest.fixture
def clock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[float]:
    now = [1000.0]
    fake = FakeJavaClient({"ana": ()}, sessions={"a": "ana"})
    monkeypatch.setitem(app.state._state, "java", fake)
    monkeypatch.setitem(app.state._state, "limiter", UserLimiter(1, lambda: now[0]))
    monkeypatch.setattr(app.state.settings, "enable_streaming", True)
    monkeypatch.setattr(app.state.settings, "enable_merchants", True)
    monkeypatch.setattr(app.state.settings, "ops_db_file", tmp_path / "ops.sqlite3")
    return now


def call(method: str, path: str, body: Any) -> httpx.Response:
    async def run() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.request(
                method, path, headers={"Authorization": "Bearer a"}, json=body
            )

    return asyncio.run(run())


@pytest.mark.parametrize("method,path,body", ROUTES)
def test_retry_after_follows_window(clock: list[float], method: str, path: str, body: Any) -> None:
    assert call(method, path, body).status_code == 200
    ids = set()
    for elapsed, expected in [(0.0, "60"), (20.5, "40"), (59.9, "1")]:
        clock[0] = 1000.0 + elapsed
        response = call(method, path, body)
        assert response.status_code == 429
        assert response.headers["content-type"] == "application/json"
        assert response.headers["retry-after"] == expected
        request_id = UUID(response.json()["requestId"])
        assert request_id.version == 4 and request_id not in ids
        ids.add(request_id)
    clock[0] = 1060.0
    assert call(method, path, body).status_code == 200


@pytest.mark.parametrize("name", ["diagnosis", "operations"])
def test_contracts_declare_header(name: str) -> None:
    contract = json.loads(Path(f"contracts/{name}.openapi.json").read_text(encoding="utf-8"))
    limited = [
        operation["responses"]["429"]
        for path in contract["paths"].values()
        for operation in path.values()
        if "429" in operation["responses"]
    ]
    assert limited and all(r["headers"]["Retry-After"]["required"] for r in limited)


@pytest.mark.parametrize("path", ["/v1/diagnoses", "/v1/diagnoses/stream"])
def test_unexpected_failure_is_structured(
    clock: list[float], monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    class Broken(FakeJavaClient):
        async def get_my_attempt(self, **_: Any) -> Any:
            raise RuntimeError("segredo-interno")

    monkeypatch.setitem(app.state._state, "java", Broken({}))
    response = call("POST", path, DIAGNOSIS)
    assert response.status_code == 503
    assert response.json()["code"] == 503
    assert "segredo-interno" not in response.text
