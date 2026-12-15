import asyncio
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import psycopg
import pytest

from app.api import health
from app.config import Settings
from app.domain.limits import JavaFailure
from app.domain.rules import Decision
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
    key = uuid4()
    attempt = Decision.model_validate({"attemptId": key})
    java: JavaClient = FakeJavaClient({"alice": (attempt,), "bob": ()})
    assert asyncio.run(java.get_my_attempt(token="alice", attempt_id=key)).value == attempt
    for token, target, status in [("bob", key, 404), ("bob", uuid4(), 404), ("invalid", key, 401)]:
        with pytest.raises(JavaFailure) as exc:
            asyncio.run(java.get_my_attempt(token=token, attempt_id=target))
        assert exc.value.status == status


def test_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("API_PORT", "18333")
    assert Settings().api_port == 18333
    monkeypatch.setenv("EXTERNAL_AI_DAILY_BUDGET_USD", "1")
    with pytest.raises(ValueError):
        Settings()
