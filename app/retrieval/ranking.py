from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from app.retrieval.models import PolicyDocument


@runtime_checkable
class EmbeddingProvider(Protocol):
    @property
    def model_name(self) -> str: ...

    @property
    def dimension(self) -> int: ...

    def embed(self, text: str) -> list[float]: ...


@dataclass(frozen=True, slots=True)
class DisabledEmbeddingProvider:
    """Provedor padrão offline (baseline B): nunca chama serviço externo."""

    model_name: str = "none"
    dimension: int = 0

    def embed(self, text: str) -> list[float]:
        raise RuntimeError(
            "Embeddings externos desabilitados "
            "(EXTERNAL_AI_DAILY_BUDGET_USD=0 / modo FTS baseline B)."
        )


def reciprocal_rank_fusion(
    *rankings: Sequence[str],
    k: int = 60,
) -> list[tuple[str, float]]:
    """Combina listas ranqueadas de `chunk_id` via Reciprocal Rank Fusion (RRF).

    Ordem determinística: maior score RRF primeiro; empate desfeito por `chunk_id`.
    """
    if k <= 0:
        raise ValueError("k do RRF deve ser positivo")

    scores: dict[str, float] = {}
    for ranking in rankings:
        seen_in_list: set[str] = set()
        for rank, chunk_id in enumerate(ranking, start=1):
            if chunk_id in seen_in_list:
                continue
            seen_in_list.add(chunk_id)
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (k + rank)

    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))


def detect_source_conflicts(
    documents: Sequence[PolicyDocument],
) -> tuple[bool, str | None, list[str]]:
    """Detecta fontes divergentes vigentes simultaneamente (SPEC §6 item 4).

    Critérios objetivos:
    1. Mais de uma versão vigente para o mesmo par `(document_id, section)`.
    2. Documento com conteúdo divergente (`content_hash` diferente) no mesmo
       par `(document_id, section)`.
    """
    by_section: dict[tuple[str, str], list[PolicyDocument]] = {}
    for doc in documents:
        by_section.setdefault((doc.document_id, doc.section), []).append(doc)

    conflicting_sources: list[str] = []
    reasons: list[str] = []

    for (document_id, section), docs in sorted(by_section.items()):
        distinct_versions = sorted({d.version for d in docs})
        distinct_hashes = {d.content_hash for d in docs}
        if len(distinct_versions) > 1 or len(distinct_hashes) > 1:
            labels = [f"{document_id} v{v} §{section}" for v in distinct_versions]
            conflicting_sources.extend(labels)
            reasons.append(
                f"Versões vigentes divergentes para {document_id} §{section}: "
                + ", ".join(f"v{v}" for v in distinct_versions)
            )

    if conflicting_sources:
        return True, "; ".join(reasons), conflicting_sources
    return False, None, []
