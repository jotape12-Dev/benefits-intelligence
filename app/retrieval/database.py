"""Índice FTS local da API. Cada busca usa uma transação curta e isolada."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from threading import Lock

import psycopg

from app.config import Settings
from app.retrieval.models import PolicySearchResult
from app.retrieval.store import PolicyRepository, apply_migrations

ROOT = Path(__file__).resolve().parents[2]


def initialize_policies(conn: psycopg.Connection[tuple[object, ...]]) -> PolicyRepository:
    apply_migrations(conn, ROOT / "migrations")
    repo = PolicyRepository(conn)
    repo.ingest_directory(ROOT / "fixtures" / "policies")
    return repo


class DatabasePolicies:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._ready = False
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
            with self._repository():
                pass
        except psycopg.Error, OSError:
            logging.getLogger(__name__).warning(
                "Índice de políticas indisponível na inicialização."
            )

    def search_section(self, section: str, *, decision_at: datetime) -> PolicySearchResult:
        with self._repository() as repo:
            return repo.search_section(section, decision_at=decision_at)

    def search_policy(self, query: str, *, decision_at: datetime, limit: int) -> PolicySearchResult:
        with self._repository() as repo:
            return repo.search_policy(query, decision_at=decision_at, limit=limit)
