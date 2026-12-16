import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import httpx
import pytest

from app.ai import (
    LiveModelClient,
    ModelRequest,
    ModelResponse,
    ModelUnavailableError,
    OllamaLocalTransport,
    ReplayModelClient,
    RulesModelClient,
    build_model_client,
)
from app.api import health
from app.config import Settings
from app.domain.limits import UserLimiter
from app.domain.models import Reason, Status
from app.domain.rules import Decision
from app.integrations.java import FakeJavaClient
from app.main import app

REPLAY_FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "replay" / "explanations.json"
ATTEMPT_ID = UUID("da4e19b8-e402-4a47-9888-87ae06ec3435")


class _FailingClient:
    mode = "live"

    def call(self, request: ModelRequest) -> ModelResponse:
        raise ModelUnavailableError("modelo fora do ar")


class _ValidLiveStub:
    mode = "live"

    def call(self, request: ModelRequest) -> ModelResponse:
        return ModelResponse(
            raw_text=json.dumps(
                {
                    "messageTemplate": (
                        "A tentativa de {{AMOUNT}} foi recusada por saldo insuficiente "
                        "na carteira naquele instante."
                    ),
                    "nextAction": "VIEW_WALLET",
                    "evidenceIds": ["evt-1"],
                }
            ),
            mode="live",
            used_real_model=True,
            model_name="qwen2.5:7b-instruct",
            model_version="845dbda0ea48:Q4_K_M",
            hardware="Darwin-arm64",
            latency_ms=42.0,
        )


def _setup_app(settings: Settings, model_client: object) -> None:
    decision = Decision.model_validate(
        {
            "attemptId": ATTEMPT_ID,
            "eventId": "evt-1",
            "occurredAt": datetime(2026, 12, 15, 15, 30, 0, tzinfo=UTC),
            "asOf": datetime(2026, 12, 15, 15, 30, 0, tzinfo=UTC),
            "status": Status.DECLINED,
            "reasonCode": Reason.INSUFFICIENT_FUNDS,
            "amountCents": 8200,
            "availableCentsAtDecision": 2400,
            "walletCategory": "refeição",
        }
    )
    java = FakeJavaClient({"ana": (decision,)}, sessions={"tok-ana": "ana"})
    app.state.java = java
    app.state.settings = settings
    app.state.limiter = UserLimiter(20)
    app.state.model_client = model_client


def test_ollama_transport_rejects_non_local_urls() -> None:
    with pytest.raises(ValueError, match="apenas http://127.0.0.1 ou localhost"):
        OllamaLocalTransport(base_url="https://api.openai.com")
    with pytest.raises(ValueError, match="apenas http://127.0.0.1 ou localhost"):
        OllamaLocalTransport(base_url="http://10.0.0.1:11434")


def test_build_model_client_enforces_explicit_local_live_flag() -> None:
    assert isinstance(build_model_client(Settings(ai_mode="rules")), RulesModelClient)
    assert isinstance(
        build_model_client(Settings(ai_mode="replay", replay_fixture_path=REPLAY_FIXTURE)),
        ReplayModelClient,
    )
    unauth_live = build_model_client(Settings(ai_mode="live", enable_local_live_model=False))
    assert isinstance(unauth_live, LiveModelClient)
    with pytest.raises(ModelUnavailableError):
        unauth_live.call(ModelRequest(stage="intent", prompt_key="x", payload={}))

    auth_live = build_model_client(Settings(ai_mode="live", enable_local_live_model=True))
    assert isinstance(auth_live, LiveModelClient)
    assert auth_live.local_authorized is True


def test_docker_host_requires_explicit_permission(monkeypatch: pytest.MonkeyPatch) -> None:
    url = "http://host.docker.internal:11434"
    monkeypatch.setenv("OLLAMA_BASE_URL", url)
    monkeypatch.setenv("ALLOW_OLLAMA_DOCKER_HOST", "false")
    with pytest.raises(ValueError, match="autorização"):
        build_model_client(Settings(ai_mode="live", enable_local_live_model=True))
    monkeypatch.setenv("ALLOW_OLLAMA_DOCKER_HOST", "true")
    assert isinstance(
        build_model_client(Settings(ai_mode="live", enable_local_live_model=True)), LiveModelClient
    )
    for invalid in (
        "http://host.docker.internal.invalid:11434",
        "http://host.docker.internal:8080",
        "http://user:secret@host.docker.internal:11434",
        url + "/proxy",
        "http://10.0.0.1:11434",
    ):
        with pytest.raises(ValueError, match="autorização"):
            OllamaLocalTransport(base_url=invalid, allow_docker_host=True)


def test_diagnosis_api_wire_modes_and_automatic_fallback(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def available(settings: Settings) -> bool:
        return True

    async def last_result() -> str:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get("/health/ready")
            assert response.status_code == 200
            return str(response.json()["lastModelResult"])

    monkeypatch.setattr(health, "database_ready", lambda config: True)
    monkeypatch.setattr(health, "java_ready", available)
    monkeypatch.setattr(app.state, "last_model_result", "unknown")
    prev = (
        app.state.java,
        app.state.settings,
        app.state.limiter,
        app.state.model_client,
    )

    async def _post() -> dict[str, object]:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/v1/diagnoses",
                headers={"Authorization": "Bearer tok-ana"},
                json={
                    "attemptId": str(ATTEMPT_ID),
                    "question": "Por que minha compra de R$ 82 não passou?",
                    "locale": "pt-BR",
                },
            )
            assert resp.status_code == 200
            return resp.json()  # type: ignore[no-any-return]

    try:
        # 1. AI_MODE=rules
        _setup_app(Settings(ai_mode="rules"), None)
        data_rules = asyncio.run(_post())
        assert data_rules["mode"] == "RULES"
        assert data_rules["realModelStages"] == []
        assert data_rules["reasonCode"] == "INSUFFICIENT_FUNDS"

        # 2. AI_MODE=replay
        _setup_app(Settings(ai_mode="replay", replay_fixture_path=REPLAY_FIXTURE), None)
        data_replay = asyncio.run(_post())
        assert data_replay["mode"] == "REPLAY"
        assert data_replay["realModelStages"] == []
        assert "R$ 82,00" in str(data_replay["message"])

        # 3. AI_MODE=live com modelo indisponível => fallback automático para RULES
        _setup_app(Settings(ai_mode="live", enable_local_live_model=True), _FailingClient())
        assert asyncio.run(last_result()) == "unknown"
        data_fb = asyncio.run(_post())
        assert data_fb["mode"] == "RULES"
        assert data_fb["realModelStages"] == []
        assert data_fb["reasonCode"] == "INSUFFICIENT_FUNDS"

        assert asyncio.run(last_result()) == "fallback_rules"
        assert "Contingência live para RULES (model_unavailable)" in caplog.text
        for private in ("modelo fora do ar", "tok-ana", "minha compra"):
            assert private not in caplog.text

        # 4. AI_MODE=live com resposta válida => LIVE + realModelStages=["explanation"]
        _setup_app(
            Settings(ai_mode="live", enable_local_live_model=True, live_explanation=True),
            _ValidLiveStub(),
        )
        data_live = asyncio.run(_post())
        assert asyncio.run(last_result()) == "live"
        assert data_live["mode"] == "LIVE"
        assert data_live["realModelStages"] == ["explanation"]
        assert "R$ 82,00" in str(data_live["message"])
    finally:
        (
            app.state.java,
            app.state.settings,
            app.state.limiter,
            app.state.model_client,
        ) = prev
