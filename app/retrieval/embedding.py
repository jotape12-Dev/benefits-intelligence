"""Embedding local de consultas e normas. Só fala com o Ollama autorizado."""

import math
import time

import httpx

from app.ai.intent import sanitize_question_for_intent


class LocalEmbedding:
    """EmbeddingGemma local. Separa a tarefa de consulta da indexação de documentos."""

    model_name = "embeddinggemma:300m"
    dimension = 768

    def __init__(self, client: httpx.Client, *, query: bool, budget_s: float = 30) -> None:
        self.client = client
        self.query = query
        self._deadline = time.monotonic() + budget_s

    def _remaining(self) -> float:
        """Prazo somado de todas as chamadas desta instância."""
        seconds = self._deadline - time.monotonic()
        if seconds <= 0:
            raise httpx.ReadTimeout("Prazo do embedding esgotado.")
        return seconds

    def embed(self, text: str) -> list[float]:
        if self.query:
            value = "task: search result | query: " + sanitize_question_for_intent(text)
        else:
            title, _, content = text.partition("\n\n")
            value = f"title: {title} | text: {content}"
        response = self.client.post(
            "/api/embed",
            timeout=self._remaining(),
            json={"model": self.model_name, "input": value, "truncate": False},
        )
        response.raise_for_status()
        (vector,) = response.json()["embeddings"]
        if len(vector) != self.dimension or not all(math.isfinite(v) for v in vector):
            raise ValueError("Vetor local inválido")
        return list(vector)

    def index_version(self) -> str:
        """O índice muda junto com os pesos do modelo, sem misturar vetores."""
        tags = (
            self.client.get("/api/tags", timeout=self._remaining())
            .raise_for_status()
            .json()["models"]
        )
        (digest,) = (m["digest"] for m in tags if m["name"] == self.model_name)
        return f"embeddinggemma-{digest[:12]}-v1"
