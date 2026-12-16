"""Índice FTS local da API. Cada busca usa uma transação curta e isolada."""

import logging
from datetime import datetime
from pathlib import Path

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

    def initialize(self) -> None:
        try:
            with self._connect() as conn:
                initialize_policies(conn)
        except psycopg.Error, OSError:
            logging.getLogger(__name__).warning(
                "Índice de políticas indisponível na inicialização."
            )

    def search_section(self, section: str, *, decision_at: datetime) -> PolicySearchResult:
        with self._connect() as conn:
            return PolicyRepository(conn).search_section(section, decision_at=decision_at)

    def search_policy(self, query: str, *, decision_at: datetime, limit: int) -> PolicySearchResult:
        with self._connect() as conn:
            return PolicyRepository(conn).search_policy(query, decision_at=decision_at, limit=limit)
