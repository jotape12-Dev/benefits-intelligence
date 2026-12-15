"""Fila operacional: revisões somente por inserção, sem tocar em cadastro ou elegibilidade."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from app.operations.contract import Alert

TRANSITIONS = {
    "OPEN": ("IN_REVIEW", "DISMISSED"),
    "IN_REVIEW": ("OPEN", "CONFIRMED", "DISMISSED"),
    "CONFIRMED": ("IN_REVIEW", "RESOLVED"),
    "DISMISSED": ("IN_REVIEW",),
    "RESOLVED": ("IN_REVIEW",),
}


class VersionConflict(Exception):
    pass


class InvalidTransition(Exception):
    pass


class ReviewStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            db.execute(
                "CREATE TABLE IF NOT EXISTS reviews (alert_id TEXT, version INTEGER, "
                "from_state TEXT, state TEXT, justification TEXT, operator TEXT, at TEXT, "
                "PRIMARY KEY (alert_id, version))"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS report_reviews (report_id TEXT NOT NULL, "
                "version INTEGER NOT NULL, suggested_class TEXT, reviewed_class TEXT, "
                "merchant_id TEXT, justification TEXT, operator TEXT, at TEXT, "
                "PRIMARY KEY (report_id, version))"
            )
            for table, key in (("reviews", "alert_id"), ("report_reviews", "report_id")):
                for operation in ("UPDATE", "DELETE"):
                    db.execute(
                        f"CREATE TRIGGER IF NOT EXISTS {table}_no_{operation} "
                        f"BEFORE {operation} ON {table} "
                        "BEGIN SELECT RAISE(ABORT, 'immutable review'); END"
                    )
                # REPLACE pode remover a versão anterior sem disparar BEFORE DELETE.
                db.execute(
                    f"CREATE TRIGGER IF NOT EXISTS {table}_no_replace BEFORE INSERT ON {table} "
                    f"WHEN EXISTS (SELECT 1 FROM {table} WHERE {key} = NEW.{key} "
                    "AND version = NEW.version) "
                    "BEGIN SELECT RAISE(ABORT, 'immutable review'); END"
                )
            with db:
                yield db
        finally:
            db.close()

    def history(self, alert_id: str) -> list[dict[str, object]]:
        with self.connect() as db:
            rows = db.execute(
                "SELECT version, from_state, state, justification, operator, at "
                "FROM reviews WHERE alert_id = ? ORDER BY version",
                (alert_id,),
            )
            return [dict(row) for row in rows]

    def apply(self, alerts: list[Alert]) -> list[Alert]:
        """O arquivo dá o estado inicial; revisões da fila prevalecem sobre ele."""
        with self.connect() as db:
            latest = {
                row["alert_id"]: {"state": row["state"], "version": row["version"]}
                for row in db.execute(
                    "SELECT alert_id, state, version FROM reviews ORDER BY version"
                )
            }
        return [{**alert, **latest.get(alert["id"], {})} for alert in alerts]

    def review(
        self, alert: Alert, version: int, state: str, justification: str, operator: str
    ) -> None:
        with self.connect() as db:
            row = db.execute(
                "SELECT state, version FROM reviews WHERE alert_id = ? "
                "ORDER BY version DESC LIMIT 1",
                (alert["id"],),
            ).fetchone()
            current, number = (
                (row["state"], row["version"])
                if row
                else (
                    alert["state"],
                    alert["version"],
                )
            )
            if version != number:
                raise VersionConflict
            if state not in TRANSITIONS[current]:
                raise InvalidTransition
            try:
                # A chave primária decide entre revisões simultâneas da mesma versão.
                db.execute(
                    "INSERT INTO reviews VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        alert["id"],
                        number + 1,
                        current,
                        state,
                        justification,
                        operator,
                        datetime.now(UTC).isoformat(),
                    ),
                )
            except sqlite3.IntegrityError:
                raise VersionConflict from None
