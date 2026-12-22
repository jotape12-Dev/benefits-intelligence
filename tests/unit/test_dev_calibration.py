import json
from pathlib import Path

import httpx
import pytest

from app.domain.input import SensitiveInput
from app.retrieval.embedding import LocalEmbedding
from evals.measure_intent_dev import measure


def test_intent_measurement_rejects_mixed_data_before_inference(tmp_path: Path) -> None:
    path = tmp_path / "mixed.jsonl"
    path.write_text(
        '{"split":"dev","datasetTrack":"dev-intent-v2"}\n{"split":"unknown"}\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="apenas dev-intent-v2"):
        measure(path, live=False)


def test_local_embedding_masks_query_and_blocks_secrets() -> None:
    requests = []

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/embed"
        data = json.loads(request.content)
        requests.append(data["input"])
        assert data["truncate"] is False
        return httpx.Response(200, json={"embeddings": [[0.1] * LocalEmbedding.dimension]})

    with httpx.Client(
        base_url="http://127.0.0.1:11434", transport=httpx.MockTransport(respond)
    ) as client:
        provider = LocalEmbedding(client, query=True)
        with pytest.raises(SensitiveInput):
            provider.embed("Meu OTP 123456")
        assert len(provider.embed("Compra de R$ 31,43 em 2026-12-01")) == 768
    assert len(requests) == 1
    assert "{{AMOUNT}}" in requests[0] and "{{DATE}}" in requests[0]
    assert "31,43" not in requests[0] and "2026-12-01" not in requests[0]


def test_local_embedding_rejects_wrong_dimension() -> None:
    with (
        httpx.Client(
            base_url="http://127.0.0.1:11434",
            transport=httpx.MockTransport(
                lambda request: httpx.Response(200, json={"embeddings": [[0.5]]})
            ),
        ) as client,
        pytest.raises(ValueError, match="Vetor local inválido"),
    ):
        LocalEmbedding(client, query=False).embed("Norma\n\nRegulamento sintético")
