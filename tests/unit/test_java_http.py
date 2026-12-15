import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest
import yaml

from app.config import Settings
from app.domain.limits import JavaFailure
from app.domain.models import Status
from app.integrations.java import PATH, JavaClient
from app.integrations.java_http import HttpJavaClient
from app.main import app

SPEC = yaml.safe_load(Path("contracts/java-attempts.openapi.yaml").read_text())
DETAIL = PATH + "/{attemptId}"
TOKEN = "fake.eyJ1aWQiOiJhbmEifQ.signature"


def examples(path: str) -> dict[str, Any]:
    content = SPEC["paths"][path]["get"]["responses"]["200"]["content"]
    return {k: v["value"] for k, v in content["application/json"]["examples"].items()}


def adapter(value: object, requests: list[httpx.Request]) -> JavaClient:
    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.method == "GET" and not request.content
        assert request.headers["Authorization"] == "Bearer " + TOKEN
        assert request.url.host == "127.0.0.1"
        return httpx.Response(200, json=value)

    settings = Settings.model_validate({"java_api_base_url": "http://127.0.0.1:8080"})
    return HttpJavaClient(settings, transport=httpx.MockTransport(handle))


@pytest.mark.parametrize("name", examples(DETAIL))
def test_detail(name: str) -> None:
    value = examples(DETAIL)[name]
    key = UUID(value["attemptId"])
    calls: list[httpx.Request] = []
    result = asyncio.run(adapter(value, calls).get_my_attempt(token=TOKEN, attempt_id=key))
    assert len(calls) == 1 and calls[0].url.path == f"{PATH}/{key}"
    assert result.subject == "ana"
    decision = result.value
    assert decision.status == value["status"] and decision.reason_code == value["reasonCode"]
    assert decision.available_cents_at_decision == value["availableCentsAtDecision"]
    if name == "pendenteSemSaldoNaConfirmacao":
        assert decision.status == Status.PENDING_CONFIRMATION
        assert decision.event_id == value["events"][0]["eventId"]
    if name == "expiradaProjetada":
        assert decision.status == Status.EXPIRED


@pytest.mark.parametrize("name", examples(PATH))
def test_page(name: str) -> None:
    value = examples(PATH)[name]
    start = datetime(2026, 12, 15, tzinfo=UTC)
    calls: list[httpx.Request] = []
    page = asyncio.run(
        adapter(value, calls).list_my_attempts(
            token=TOKEN, start=start, end=start + timedelta(days=1), limit=5, cursor="opaque+/="
        )
    ).value
    assert [str(x.attempt_id) for x in page.items] == [v["attemptId"] for v in value["items"]]
    assert len(calls) == 1 and calls[0].url.path == PATH
    assert dict(calls[0].url.params) == {
        "limit": "5",
        "from": start.isoformat(),
        "to": (start + timedelta(days=1)).isoformat(),
        "cursor": "opaque+/=",
    }


@pytest.mark.parametrize(
    ("fault", "status", "count"),
    [
        (401, 401, 1),
        (403, 403, 1),
        (404, 404, 1),
        (503, 503, 2),
        (500, 503, 2),
        ("timeout", 503, 2),
        (307, 503, 1),
        (200, 503, 1),
    ],
)
def test_faults(monkeypatch: pytest.MonkeyPatch, fault: int | str, status: int, count: int) -> None:
    calls: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if fault == "timeout":
            raise httpx.ReadTimeout("private")
        return httpx.Response(
            int(fault),
            headers={"Location": "https://example.invalid"},
            json={"private": "upstream"},
        )

    java = HttpJavaClient(Settings(), transport=httpx.MockTransport(handle))
    monkeypatch.setitem(app.state._state, "java", java)

    async def run() -> httpx.Response:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            return await client.post(
                "/v1/diagnoses",
                headers={"Authorization": "Bearer " + TOKEN},
                json={"question": "Por quê?", "attemptId": str(UUID(int=1))},
            )

    response = asyncio.run(run())
    assert response.status_code == status and response.json()["code"] == status
    assert UUID(response.json()["requestId"])
    assert not any(s in response.text for s in ("private", TOKEN, "DECLINED", "upstream"))
    assert len(calls) == count
    assert all(c.url.host != "example.invalid" and c.method == "GET" for c in calls)


@pytest.mark.parametrize(
    "origin",
    [
        "https://user:pass@example.invalid",
        "http://example.invalid",
        "https://example.invalid/other",
        "https://example.invalid/?redirect=true",
    ],
)
def test_fixed_origin(origin: str) -> None:
    with pytest.raises(ValueError):
        HttpJavaClient(Settings.model_validate({"java_api_base_url": origin}))


def test_mismatched_id() -> None:
    adapter_with_wrong_id = adapter(examples(DETAIL)["recusaSaldo"], [])
    with pytest.raises(JavaFailure):
        asyncio.run(adapter_with_wrong_id.get_my_attempt(token=TOKEN, attempt_id=UUID(int=1)))


@pytest.mark.parametrize(
    ("kind", "reason", "status"),
    [
        ("CONFIRMATION_DECLINED", "INSUFFICIENT_FUNDS", "DECLINED"),
        ("CONFIRMATION_FAILED", "CONFIRMATION_CODE_INVALID", "PENDING_CONFIRMATION"),
    ],
)
def test_confirmation_event(kind: str, reason: str, status: str) -> None:
    from app.domain.rules import explain

    value = examples(DETAIL)["pendenteSemSaldoNaConfirmacao"]
    value["events"][-1].update(type=kind, reasonCode=reason, status=status)
    result = asyncio.run(
        adapter(value, []).get_my_attempt(token=TOKEN, attempt_id=UUID(value["attemptId"]))
    )
    assert result.value.reason_code is None
    body = explain(result.value, "r")
    assert body.status == Status.PENDING_CONFIRMATION and body.reason_code == reason
    assert [e.id for e in body.evidence] == [e["eventId"] for e in value["events"]]
    assert result.value.available_cents_at_decision is None
    assert body.message.count("R$") == 1 and "compra de R$ 250,00" in body.message
    assert "availableCentsAtDecision" not in body.model_dump_json()
    assert "aguarda confirmação" in body.message
    assert ("saldo insuficiente" in body.message) == (kind == "CONFIRMATION_DECLINED")
    assert "código" not in body.message and "OTP" not in body.message


def test_d10_only_last_event_and_no_additional_read() -> None:
    from app.domain.rules import explain

    value = examples(DETAIL)["pendenteSemSaldoNaConfirmacao"]
    value["events"].append(
        dict(
            value["events"][-1],
            type="CONFIRMATION_FAILED",
            reasonCode="CONFIRMATION_CODE_INVALID",
            sequence=3,
            eventId=str(UUID(int=123)),
            status="PENDING_CONFIRMATION",
        )
    )
    value["version"] = 3
    calls: list[httpx.Request] = []
    detail = asyncio.run(
        adapter(value, calls).get_my_attempt(token=TOKEN, attempt_id=UUID(value["attemptId"]))
    )
    answer = explain(detail.value, "r")
    assert len(calls) == 1 and answer.reason_code == "CONFIRMATION_CODE_INVALID"
    assert "saldo" not in answer.message and answer.status == Status.PENDING_CONFIRMATION
    assert answer.evidence[-1].id == str(UUID(int=123))
