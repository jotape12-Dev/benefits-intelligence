from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal

PolicyCategory = Literal["TODAS", "ALIMENTACAO", "REFEICAO"]
SearchMode = Literal["fts", "semantic", "hybrid_rrf"]

VALID_CATEGORIES: frozenset[str] = frozenset({"TODAS", "ALIMENTACAO", "REFEICAO"})

DEFAULT_INDEX_VERSION = "fts-pt-v1"
DEFAULT_FTS_CONFIG = "portuguese"


@dataclass(frozen=True, slots=True)
class IndexMetadata:
    index_version: str = DEFAULT_INDEX_VERSION
    search_mode: SearchMode = "fts"
    embedding_model: str = "none"
    embedding_dim: int = 0
    fts_config: str = DEFAULT_FTS_CONFIG

    def __post_init__(self) -> None:
        if not self.index_version.strip():
            raise ValueError("index_version não pode ser vazio")
        if self.embedding_dim < 0:
            raise ValueError("embedding_dim deve ser >= 0")
        if self.search_mode in ("semantic", "hybrid_rrf") and self.embedding_dim == 0:
            raise ValueError("embedding_dim deve ser > 0 para busca semântica ou híbrida")


@dataclass(frozen=True, slots=True)
class PolicyDocument:
    chunk_id: str
    document_id: str
    version: str
    section: str
    title: str
    valid_from: datetime
    valid_until: datetime | None
    category: PolicyCategory
    content: str
    content_hash: str
    has_untrusted_instruction: bool = False
    source_path: Path | None = None

    def is_valid_at(self, instant: datetime) -> bool:
        """Vigência em intervalo fechado no início e aberto no fim: [valid_from, valid_until)."""
        if instant < self.valid_from:
            return False
        if self.valid_until is not None and instant >= self.valid_until:
            return False
        return True

    def applies_to_category(self, category: PolicyCategory | None) -> bool:
        if category is None:
            return True
        return self.category == "TODAS" or self.category == category


@dataclass(frozen=True, slots=True)
class IngestionReport:
    index_version: str
    inserted: int
    updated: int
    unchanged: int

    @property
    def total_processed(self) -> int:
        return self.inserted + self.updated + self.unchanged


@dataclass(frozen=True, slots=True)
class PolicyCitation:
    id: str
    document: str
    version: str
    section: str
    title: str
    excerpt: str
    chunk_id: str
    valid_from: datetime
    valid_until: datetime | None
    category: PolicyCategory
    score: float
    type: Literal["POLICY"] = "POLICY"

    def to_spec_evidence(self) -> dict[str, str]:
        """Formato mínimo da SPEC §5 para o array `evidence`."""
        return {
            "id": self.id,
            "type": self.type,
            "document": self.document,
            "version": self.version,
            "section": self.section,
        }

    def to_full_citation(self) -> dict[str, object]:
        """Citação completa gerada pelo servidor (SPEC §6)."""
        return {
            "id": self.id,
            "type": self.type,
            "document": self.document,
            "version": self.version,
            "section": self.section,
            "title": self.title,
            "excerpt": self.excerpt,
            "chunkId": self.chunk_id,
            "validFrom": self.valid_from.isoformat().replace("+00:00", "Z"),
            "validUntil": (
                self.valid_until.isoformat().replace("+00:00", "Z")
                if self.valid_until is not None
                else None
            ),
            "category": self.category,
        }


@dataclass(frozen=True, slots=True)
class PolicySearchResult:
    citations: list[PolicyCitation] = field(default_factory=list)
    conflict_detected: bool = False
    conflict_reason: str | None = None
    conflicting_sources: list[str] = field(default_factory=list)
    requires_human_review: bool = False
    index_version: str = DEFAULT_INDEX_VERSION
    search_mode: SearchMode = "fts"
    # A busca prevista era híbrida, mas o embedding local falhou.
    degraded: bool = False
