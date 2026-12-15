import asyncio
from pathlib import Path
from uuid import UUID

import httpx
import psycopg
import pytest

from app.api import health
from app.config import Settings
from app.integrations.java import FakeJavaClient, JavaClient
from app.main import app


def test_health(monkeypatch: pytest.MonkeyPatch) -> None:
    asyncio.run(check_health(monkeypatch))


async def check_health(monkeypatch: pytest.MonkeyPatch) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        monkeypatch.setattr(health, "database_ready", lambda: False)
        assert (await client.get("/health/live")).json() == {"status": "ok"}
        failed = await client.get("/health/ready")
        assert failed.status_code == 503
        assert failed.json() == {
            "status": "unavailable",
            "requestId": str(UUID(failed.json()["requestId"])),
        }
        monkeypatch.setattr(health, "database_ready", lambda: True)
        ready = await client.get("/health/ready")
        assert ready.status_code == 200
        assert ready.json() == {"status": "ready"}


def test_database_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(**kwargs: object) -> None:
        raise psycopg.OperationalError("erro interno")

    monkeypatch.setattr(Path, "read_text", lambda self: "fake")
    monkeypatch.setattr(psycopg, "connect", fail)
    assert not health.database_ready()


def test_fake_isolation() -> None:
    attempt = {"attemptId": "id-1"}
    java: JavaClient = FakeJavaClient({"alice": {"id-1": attempt}, "bob": {}})
    assert asyncio.run(java.list_my_attempts(token="alice")) == [attempt]
    assert asyncio.run(java.get_my_attempt(token="alice", attempt_id="id-1")) == attempt
    assert asyncio.run(java.list_my_attempts(token="bob")) == []
    for key in ("id-1", "absent"):
        assert asyncio.run(java.get_my_attempt(token="bob", attempt_id=key)) is None
    with pytest.raises(PermissionError):
        asyncio.run(java.list_my_attempts(token="invalid"))


def test_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("API_PORT", "18333")
    assert Settings().api_port == 18333
    monkeypatch.setenv("EXTERNAL_AI_DAILY_BUDGET_USD", "1")
    with pytest.raises(ValueError):
        Settings()
