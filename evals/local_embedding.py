import math

import httpx

from app.ai import sanitize_question_for_intent


class LocalEmbedding:
    """EmbeddingGemma local. Separa a tarefa de consulta da indexação de documentos."""

    model_name = "embeddinggemma:300m"
    dimension = 768

    def __init__(self, client: httpx.Client, *, query: bool) -> None:
        self.client = client
        self.query = query

    def embed(self, text: str) -> list[float]:
        if self.query:
            value = "task: search result | query: " + sanitize_question_for_intent(text)
        else:
            title, _, content = text.partition("\n\n")
            value = f"title: {title} | text: {content}"
        response = self.client.post(
            "/api/embed",
            timeout=6 if self.query else 60,
            json={"model": self.model_name, "input": value, "truncate": False},
        )
        response.raise_for_status()
        (vector,) = response.json()["embeddings"]
        if len(vector) != self.dimension or not all(math.isfinite(v) for v in vector):
            raise ValueError("Vetor local inválido")
        return list(vector)
