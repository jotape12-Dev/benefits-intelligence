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
        monkeypatch.setattr(health, "database_ready", lambda config: False)
        assert (await client.get("/health/live")).json() == {"status": "ok"}
        failed = await client.get("/health/ready")
        assert failed.status_code == 503
        assert failed.json() == {
            "status": "unavailable",
            "requestId": str(UUID(failed.json()["requestId"])),
        }
        monkeypatch.setattr(health, "database_ready", lambda config: True)

        async def available(settings: Settings) -> bool:
            return True

        monkeypatch.setattr(health, "java_ready", available)
        ready = await client.get("/health/ready")
        assert ready.status_code == 200
        assert ready.json() == {"status": "ready"}


def test_database_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(**kwargs: object) -> None:
        raise psycopg.OperationalError("erro interno")

    monkeypatch.setattr(Path, "read_text", lambda self: "fake")
    monkeypatch.setattr(psycopg, "connect", fail)
    assert not health.database_ready(Settings())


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


def test_database_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    secret = tmp_path / "password"
    secret.write_text("fake\n")
    for name, value in {
        "HOST": "127.0.0.1",
        "PORT": "55432",
        "NAME": "test",
        "USER": "tester",
        "PASSWORD_FILE": str(secret),
    }.items():
        monkeypatch.setenv("DB_" + name, value)
    observed: dict[str, object] = {}

    def connect(**kwargs: object) -> None:
        observed.update(kwargs)
        raise psycopg.OperationalError()

    monkeypatch.setattr(psycopg, "connect", connect)
    assert not health.database_ready(Settings())
    assert (
        observed.items()
        >= {
            "host": "127.0.0.1",
            "port": 55432,
            "dbname": "test",
            "user": "tester",
            "password": "fake",
        }.items()
    )


def test_doctor_ios_optional(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from app import doctor

    monkeypatch.setenv("IOS_CLONE", str(tmp_path / "absent"))
    monkeypatch.setenv("JAVA_API_CLONE", str(tmp_path))
    monkeypatch.setattr(doctor, "tool_version", lambda *args: "17.0.1")
    monkeypatch.setattr(doctor, "port_free", lambda port: True)
    assert doctor.main() == 1
    (tmp_path / "mvnw").touch()
    assert doctor.main() == 0
    assert "IOS_CLONE [opcional M7] ausente" in capsys.readouterr().out


@pytest.mark.parametrize("status", [200, 302, 503])
def test_java_probe(status: int) -> None:
    calls = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        assert request.method == "GET" and request.url.path == "/v3/api-docs"
        assert "authorization" not in request.headers and "cookie" not in request.headers
        return httpx.Response(status, headers={"location": "https://example.invalid"})

    settings = Settings(java_enabled=True)
    assert asyncio.run(health.java_ready(settings, httpx.MockTransport(handle))) == (status == 200)
    assert len(calls) == 1


def test_java_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    def offline(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("java offline")

    assert not asyncio.run(
        health.java_ready(Settings(java_enabled=True), httpx.MockTransport(offline))
    )
    monkeypatch.setattr(health, "database_ready", lambda config: True)
    monkeypatch.setitem(app.state._state, "settings", Settings(java_enabled=False))

    async def check() -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as api:
            assert (await api.get("/health/ready")).status_code == 503
            assert (await api.get("/health/live")).status_code == 200

    asyncio.run(check())
