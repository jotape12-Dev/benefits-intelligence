import asyncio
import json
from typing import Any
from uuid import UUID

import httpx
import pytest

from app.domain.limits import UserLimiter
from app.domain.rules import Decision
from app.integrations.java import Authorized, FakeJavaClient
from app.main import app

PATH = "/v1/diagnoses/stream"
ATTEMPT = Decision.model_validate(
    {
        "attemptId": UUID(int=1),
        "eventId": str(UUID(int=101)),
        "occurredAt": "2026-12-15T15:10:00Z",
        "asOf": "2026-12-15T15:15:00Z",
        "amountCents": 8200,
        "status": "DECLINED",
        "reasonCode": "CATEGORY_MISMATCH",
        "walletCategory": "alimentação",
        "acceptedCategory": "refeição",
    }
)


class Java(FakeJavaClient):
    """Falso com falha ou bloqueio na leitura de detalhe, depois da autorização pela lista."""

    failure: Exception | None = None
    block = False
    cancelled = False

    async def get_my_attempt(self, *, token: str, attempt_id: UUID) -> Authorized[Decision]:
        if self.failure:
            raise self.failure
        if self.block:
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                self.cancelled = True
                raise
        return await super().get_my_attempt(token=token, attempt_id=attempt_id)


@pytest.fixture
def java(monkeypatch: pytest.MonkeyPatch) -> Java:
    fake = Java({"ana": (ATTEMPT,)}, sessions={"a": "ana"}, forbidden=("rh",))
    monkeypatch.setitem(app.state._state, "java", fake)
    monkeypatch.setitem(app.state._state, "limiter", UserLimiter(10))
    monkeypatch.setattr(app.state.settings, "enable_streaming", True)
    return fake


# Sem attemptId e com filtro: a lista autoriza e o detalhe roda depois do `progress`.
SEARCH = {
    "question": "Por que não passou?",
    "filters": {"date": "2026-12-15", "amountCents": 8200},
}
DIRECT = {"question": "Por que os R$ 82 não passaram?", "attemptId": str(UUID(int=1))}


def post(body: dict[str, Any], token: str | None = "a", path: str = PATH) -> httpx.Response:
    async def run() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            return await client.post(path, headers=headers, json=body)

    return asyncio.run(run())


def events(response: httpx.Response) -> list[tuple[str, dict[str, Any]]]:
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-store"
    parsed = []
    for block in response.text.removesuffix("\n\n").split("\n\n"):
        name, data = block.split("\n")
        parsed.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return parsed


@pytest.mark.parametrize("body", [DIRECT, SEARCH])
def test_result_matches_plain_route(java: Java, body: dict[str, Any]) -> None:
    (first, progress), (second, result) = events(post(body))
    assert (first, second) == ("progress", "result")
    assert progress == {"requestId": result["requestId"], "stage": "CHECKING"}
    plain = post(body, path="/v1/diagnoses").json()
    assert {**result, "requestId": ""} == {**plain, "requestId": ""}
    assert result["outcome"] == "EXPLAINED"


@pytest.mark.parametrize(
    "token,body,status",
    [
        (None, DIRECT, 401),
        ("invalida", DIRECT, 401),
        ("rh", DIRECT, 403),
        ("a", {**DIRECT, "attemptId": str(UUID(int=9))}, 404),
        ("a", {**DIRECT, "question": ""}, 422),
        ("a", {**DIRECT, "question": "meu código é 928174"}, 422),
    ],
)
def test_refusal_before_stream(
    java: Java, token: str | None, body: dict[str, Any], status: int
) -> None:
    response = post(body, token)
    assert response.status_code == status
    assert response.headers["content-type"] == "application/json"
    assert response.json()["code"] == status


def test_rate_limit_shared_with_plain_route(java: Java, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(app.state._state, "limiter", UserLimiter(1))
    assert post(DIRECT, path="/v1/diagnoses").status_code == 200
    assert post(DIRECT).status_code == 429


def test_disabled(java: Java, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app.state.settings, "enable_streaming", False)
    assert post(DIRECT).status_code == 503


@pytest.mark.parametrize("failure", [ConnectionError(), RuntimeError("segredo-interno")])
def test_error_event(java: Java, failure: Exception) -> None:
    java.failure = failure
    response = post(SEARCH)
    (first, progress), (second, error) = events(response)
    assert (first, second) == ("progress", "error")
    assert error == {
        "requestId": progress["requestId"],
        "code": 503,
        "message": "Serviço temporariamente indisponível.",
    }
    assert "segredo-interno" not in response.text


def test_disconnect_midway(java: Java) -> None:
    java.block = True
    sent: list[bytes] = []

    async def run() -> None:
        started = asyncio.Event()
        request = [{"type": "http.request", "body": json.dumps(SEARCH).encode()}]

        async def receive() -> dict[str, Any]:
            if request:
                return request.pop()
            await started.wait()
            return {"type": "http.disconnect"}

        async def send(message: Any) -> None:
            if message["type"] == "http.response.body" and message["body"]:
                sent.append(message["body"])
                started.set()

        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": PATH,
            "raw_path": PATH.encode(),
            "query_string": b"",
            "root_path": "",
            "headers": [(b"authorization", b"Bearer a"), (b"content-type", b"application/json")],
            "client": ("test", 1),
            "server": ("test", 80),
        }
        # Bem abaixo do prazo de 8 s: quem encerra é a desconexão, não o timeout.
        async with asyncio.timeout(2):
            await app(scope, receive, send)
            while not java.cancelled:
                await asyncio.sleep(0)

    asyncio.run(run())
    assert len(sent) == 1 and sent[0].startswith(b"event: progress")
    assert java.cancelled


@pytest.mark.parametrize("path", ["/v1/diagnoses", PATH])
def test_merged_refinement_runs_after_authorization(
    java: Java, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    from app import diagnosis
    from app.domain.models import DiagnosisResponse

    calls = []

    def refine(**kwargs: Any) -> DiagnosisResponse:
        baseline: DiagnosisResponse = kwargs["baseline"]
        calls.append(baseline.request_id)
        assert kwargs["timeout_ms"] > 0
        return baseline.model_copy(update={"message": "Resultado validado da etapa de IA."})

    monkeypatch.setattr(app.state.settings, "ai_mode", "replay")
    monkeypatch.setattr(diagnosis, "refine_diagnosis_with_guardrails", refine)
    assert post(DIRECT, token="invalida", path=path).status_code == 401
    assert not calls
    response = post(DIRECT, path=path)
    result = events(response)[-1][1] if path == PATH else response.json()
    assert result["message"] == "Resultado validado da etapa de IA."
    assert len(calls) == 1 and str(calls[0]) == result["requestId"]


@pytest.mark.parametrize("path", ["/v1/diagnoses", PATH])
@pytest.mark.parametrize("stage", ["client", "refinement"])
def test_unexpected_refinement_failure_returns_rules(
    java: Java,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    path: str,
    stage: str,
) -> None:
    from app import diagnosis
    from app.api import diagnosis as api_diagnosis

    monkeypatch.setattr(app.state.settings, "ai_mode", "rules")
    baseline = post(DIRECT, path="/v1/diagnoses").json()
    monkeypatch.setattr(app.state.settings, "ai_mode", "replay")

    def broken(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("segredo-modelo: " + DIRECT["question"])

    monkeypatch.setattr(
        api_diagnosis if stage == "client" else diagnosis,
        "build_model_client" if stage == "client" else "refine_diagnosis_with_guardrails",
        broken,
    )
    response = post(DIRECT, path=path)
    if path == PATH:
        parsed = events(response)
        assert [name for name, _ in parsed] == ["progress", "result"]
        assert parsed[0][1]["requestId"] == parsed[1][1]["requestId"]
        result = parsed[1][1]
    else:
        assert response.status_code == 200
        result = response.json()
    assert {**result, "requestId": ""} == {**baseline, "requestId": ""}
    assert result["mode"] == "RULES"
    assert "segredo-modelo" not in response.text + caplog.text
    assert DIRECT["question"] not in caplog.text
    assert "resposta por regras" in caplog.text


def test_policy_failure_is_reported_without_secrets(
    java: Java, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from unittest.mock import Mock

    import psycopg

    repo = Mock()
    repo.search_policy.side_effect = psycopg.OperationalError("segredo-do-banco")
    repo.search_section.side_effect = repo.search_policy.side_effect
    monkeypatch.setitem(app.state._state, "policy_repo", repo)
    monkeypatch.setattr(app.state.settings, "ai_mode", "rules")
    question = {"question": "Qual a regra de confirmação por código?"}
    plain = post(question, path="/v1/diagnoses")
    assert plain.status_code == 503
    (_, progress), (name, error) = events(post(question))
    assert name == "error" and error["code"] == 503
    assert progress["requestId"] == error["requestId"]
    assert "retrieval_unavailable" in caplog.text
    assert "segredo-do-banco" not in caplog.text + plain.text + str(error)
    assert post(DIRECT, path="/v1/diagnoses").json()["reasonCode"] == "CATEGORY_MISMATCH"
