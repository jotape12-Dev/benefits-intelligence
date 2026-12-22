"""Índice local de normas. Cada busca usa uma transação curta e isolada."""

import logging
import math
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from threading import Lock

import httpx
import psycopg

from app.ai.client import local_ollama_url
from app.config import Settings
from app.retrieval.embedding import LocalEmbedding
from app.retrieval.models import IndexMetadata, PolicySearchResult
from app.retrieval.store import PolicyRepository, apply_migrations

ROOT = Path(__file__).resolve().parents[2]


def initialize_policies(conn: psycopg.Connection[tuple[object, ...]]) -> PolicyRepository:
    apply_migrations(conn, ROOT / "migrations")
    repo = PolicyRepository(conn)
    repo.ingest_directory(ROOT / "fixtures" / "policies")
    return repo


def embedding_client(settings: Settings) -> httpx.Client | None:
    """Embedding só acompanha o modo live local. Regras e replay seguem sem Ollama."""
    if not (
        settings.ai_mode == "live"
        and settings.enable_local_live_model
        and settings.enable_semantic_search
    ):
        return None
    return httpx.Client(
        base_url=local_ollama_url(
            str(settings.ollama_base_url), allow_docker_host=settings.allow_ollama_docker_host
        ),
        trust_env=False,
    )


_STARTUP_INDEX_S = 30.0
# Tetos na requisição. O prazo restante dela pode reduzi-los.
_REQUEST_INDEX_S = 2.5
_QUERY_S = 2.0
# Fica fora do alcance do embedding, para a queda em FTS ainda caber na requisição.
_FTS_RESERVE_S = 0.5
_RETRY_INDEX_S = 60.0
_EMBEDDING_ERRORS = (httpx.HTTPError, ValueError, KeyError, TypeError)


class SemanticIndex:
    """Busca híbrida com queda explícita para FTS quando o embedding local falha."""

    def __init__(self, client: httpx.Client) -> None:
        self._client = client
        self._version: str | None = None
        self._retry_at = 0.0
        self._lock = Lock()

    def prepare(self, repo: PolicyRepository, *, budget_s: float = _STARTUP_INDEX_S) -> bool:
        """Indexa uma vez. Após falha, uma requisição por minuto tenta de novo."""
        if self._version is not None:
            return True
        # Quem encontra a indexação em curso responde por FTS em vez de esperar.
        if time.monotonic() < self._retry_at or not self._lock.acquire(blocking=False):
            return False
        try:
            provider = LocalEmbedding(self._client, query=False, budget_s=budget_s)
            version = provider.index_version()
            repo.ingest_directory(
                ROOT / "fixtures" / "policies",
                metadata=IndexMetadata(
                    index_version=version,
                    search_mode="hybrid_rrf",
                    embedding_model=provider.model_name,
                    embedding_dim=provider.dimension,
                ),
                embedding_provider=provider,
            )
            self._version = version
            return True
        except _EMBEDDING_ERRORS as exc:
            self._retry_at = time.monotonic() + _RETRY_INDEX_S
            _log_embedding_failure(exc)
            return False
        except psycopg.Error:
            # A transação já falhou. As próximas requisições seguem por FTS até a nova tentativa.
            self._retry_at = time.monotonic() + _RETRY_INDEX_S
            raise
        finally:
            self._lock.release()

    def search(
        self,
        repo: PolicyRepository,
        query: str,
        *,
        decision_at: datetime,
        limit: int,
        deadline: float | None = None,
    ) -> PolicySearchResult:
        def available() -> float:
            if deadline is None:
                return math.inf
            return deadline - time.monotonic() - _FTS_RESERVE_S

        # Sem prazo para indexar e consultar, não gasta a tentativa que é uma por minuto.
        if self._version is None and available() >= _REQUEST_INDEX_S + _QUERY_S:
            self.prepare(repo, budget_s=_REQUEST_INDEX_S)
        if self._version is not None:
            try:
                return repo.search_hybrid(
                    query,
                    decision_at=decision_at,
                    limit=limit,
                    index_version=self._version,
                    embedding_provider=LocalEmbedding(
                        self._client, query=True, budget_s=min(_QUERY_S, available())
                    ),
                )
            except _EMBEDDING_ERRORS as exc:
                _log_embedding_failure(exc)
        result = repo.search_policy(query, decision_at=decision_at, limit=limit)
        return replace(result, degraded=True)


def _log_embedding_failure(exc: Exception) -> None:
    # Só o tipo: a mensagem pode carregar trecho da consulta.
    logging.getLogger(__name__).warning(
        "Busca semântica indisponível (%s), usando FTS.", type(exc).__name__
    )


def build_semantic_index(settings: Settings) -> SemanticIndex | None:
    try:
        client = embedding_client(settings)
    except ValueError as exc:
        # Endereço recusado não derruba a API. O classificador já reporta model_unavailable.
        _log_embedding_failure(exc)
        return None
    return SemanticIndex(client) if client is not None else None


@dataclass(frozen=True)
class ConnectedPolicies:
    """Normas em uma conexão já aberta, com a mesma busca da API."""

    repo: PolicyRepository
    semantic: SemanticIndex | None = None

    def search_section(self, section: str, *, decision_at: datetime) -> PolicySearchResult:
        return self.repo.search_section(section, decision_at=decision_at)

    def search_policy(
        self, query: str, *, decision_at: datetime, limit: int, deadline: float | None = None
    ) -> PolicySearchResult:
        if self.semantic is None:
            return self.repo.search_policy(query, decision_at=decision_at, limit=limit)
        return self.semantic.search(
            self.repo, query, decision_at=decision_at, limit=limit, deadline=deadline
        )


class DatabasePolicies:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._ready = False
        self._semantic = build_semantic_index(settings)
        self._init_lock = Lock()

    def _connect(self) -> psycopg.Connection[tuple[object, ...]]:
        settings = self.settings
        return psycopg.connect(
            host=settings.db_host,
            port=settings.db_port,
            dbname=settings.db_name,
            user=settings.db_user,
            password=settings.db_password_file.read_text().strip(),
            connect_timeout=2,
            options="-c statement_timeout=1500",
        )

    @contextmanager
    def _repository(self) -> Iterator[PolicyRepository]:
        with self._connect() as conn:
            # Após uma falha no startup, a primeira conexão útil recupera o índice.
            with self._init_lock:
                if not self._ready:
                    initialize_policies(conn)
                    conn.commit()
                    self._ready = True
            yield PolicyRepository(conn)

    def initialize(self) -> None:
        try:
            with self._repository() as repo:
                if self._semantic is not None:
                    self._semantic.prepare(repo)
        except psycopg.Error, OSError:
            logging.getLogger(__name__).warning(
                "Índice de políticas indisponível na inicialização."
            )

    def search_section(self, section: str, *, decision_at: datetime) -> PolicySearchResult:
        with self._repository() as repo:
            return repo.search_section(section, decision_at=decision_at)

    def search_policy(
        self, query: str, *, decision_at: datetime, limit: int, deadline: float | None = None
    ) -> PolicySearchResult:
        with self._repository() as repo:
            return ConnectedPolicies(repo, self._semantic).search_policy(
                query, decision_at=decision_at, limit=limit, deadline=deadline
            )
