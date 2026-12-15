import asyncio
import json
import logging
from uuid import UUID

import httpx
import pytest
from pydantic import ValidationError

from app.api.diagnosis import MESSAGES, error
from app.domain.models import DiagnosisRequest, DiagnosisResponse, ErrorResponse
from app.export_contract import OUTPUT, schema
from app.integrations.java import FakeJavaClient
from app.main import app

PATH = "/v1/diagnoses"
FILTERS = {"date": "2026-12-15", "amountCents": 8200}


def test_schema_is_current() -> None:
    assert OUTPUT.read_text(encoding="utf-8") == schema()
    contract = json.loads(schema())
    stream = contract["paths"][PATH + "/stream"]
    assert stream == app.openapi()["paths"][PATH + "/stream"]
    content = stream["post"]["responses"]["200"]["content"]
    assert set(content["text/event-stream"]["x-sse-events"]) == {"progress", "result", "error"}
    assert "$defs" not in json.dumps(content)
    assert contract["paths"][PATH] == app.openapi()["paths"][PATH]
    post = contract["paths"][PATH]["post"]
    assert post["security"] == [{"HTTPBearer": []}]
    assert set(post["responses"]) == {"200", "401", "403", "404", "422", "429", "503"}
    for code in MESSAGES:
        response = error(code, 0)
        assert response.status_code == code
        assert ErrorResponse.model_validate_json(bytes(response.body)).code == code
        ref = post["responses"][str(code)]["content"]["application/json"]["schema"]["$ref"]
        assert ref == "#/components/schemas/ErrorResponse"


@pytest.mark.parametrize(
    "invalid",
    [
        {"question": ""},
        {"question": "   "},
        {"question": "a" * 501},
        {"locale": "en"},
        {"ownerId": "x"},
        {"attemptId": " "},
        {"attemptId": "00000000-0000-4000-8000-000000000001", "filters": FILTERS},
        {"filters": {**FILTERS, "date": "2026-02-29"}},
        {"filters": {**FILTERS, "date": 0}},
        *[{"filters": {**FILTERS, "amountCents": v}} for v in [True, 0, -1, "10", 1.0, 1.5]],
    ],
)
def test_invalid(invalid: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        DiagnosisRequest.model_validate({"question": "?", **invalid})


def test_valid() -> None:
    assert DiagnosisRequest.model_validate({"question": "?", "filters": FILTERS}).filters
    assert DiagnosisRequest.model_validate(
        {"question": "a" * 500, "attemptId": "00000000-0000-4000-8000-000000000001"}
    ).attempt_id == UUID("00000000-0000-4000-8000-000000000001")
    assert DiagnosisRequest(question="?").locale == "pt-BR"


def test_response_constraints() -> None:
    candidate = {
        "attemptId": "00000000-0000-4000-8000-000000000001",
        "occurredAt": "2026-12-15T13:00:00Z",
        "amountCents": 100,
    }
    selection = {
        "requestId": "a",
        "outcome": "NEEDS_SELECTION",
        "message": "Selecione.",
        "nextAction": "SELECT_ATTEMPT",
        "candidates": [candidate] * 5,
        "candidatesNextCursor": "more",
        "candidatesHasMore": True,
    }
    assert len(DiagnosisResponse.model_validate(selection).candidates) == 5
    invalid: list[dict[str, object]] = [
        {"nextAction": "PAY"},
        {"outcome": "FAKE"},
        {"candidates": [candidate] * 6},
    ]
    for override in invalid:
        with pytest.raises(ValidationError):
            DiagnosisResponse.model_validate({**selection, **override})


def test_logs_and_responses(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJkZW1vIn0.fake"
    monkeypatch.setitem(app.state._state, "java", FakeJavaClient({"a": ()}, sessions={jwt: "a"}))
    headers = {"Authorization": f"Bearer {jwt}", "X-Custom": "cabecalho-privado"}
    question = "minha pergunta privada"
    otp = "928174"

    async def run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            ids = set()
            for code, body, auth in [
                (401, {"question": question}, {}),
                (401, {"question": question}, {"Authorization": "Bearer invalid"}),
                (422, {"question": question + " " + otp}, headers),
                (422, {"question": question, "token": jwt}, headers),
            ]:
                response = await client.post(PATH, headers=auth, json=body)
                assert response.status_code == code
                parsed = ErrorResponse.model_validate(response.json())
                assert parsed.code == code
                ids.add(UUID(parsed.request_id))
                if otp in body["question"]:
                    assert "Não compartilhe" in parsed.message
                assert not any(value in response.text for value in (jwt, otp, question))
            assert len(ids) == 4

    with caplog.at_level(logging.INFO):
        asyncio.run(run())
    events = [json.loads(r.message) for r in caplog.records if r.name == "app.telemetry"]
    assert len(events) == 4
    assert all(set(e) == {"requestId", "durationMs", "mode", "result", "javaReads"} for e in events)
    for private in [jwt, otp, question, "Authorization", "Bearer", "X-Custom", "cabecalho-privado"]:
        assert private not in caplog.text


@pytest.mark.parametrize("mode", ["RULES", "REPLAY", "LIVE"])
def test_model_stages(mode: str) -> None:
    stages = ["intent", "explanation"] if mode == "LIVE" else []
    body = DiagnosisResponse.model_validate(
        {
            "requestId": "test",
            "outcome": "OUT_OF_SCOPE",
            "message": "Teste",
            "nextAction": "NONE",
            "mode": mode,
            "realModelStages": stages,
        }
    )
    assert body.mode == mode and body.model_dump(by_alias=True)["realModelStages"] == stages
