from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from secrets import token_urlsafe
from typing import Literal, Protocol
from uuid import UUID

from app.domain.limits import JavaFailure
from app.domain.models import Candidate, Status
from app.domain.rules import Decision

PATH = "/carteiras/me/tentativas"
BALANCE_PATH = "/carteiras/me/saldo"
STATEMENT_PATH = "/carteiras/me/extrato"


@dataclass(frozen=True)
class Page:
    items: tuple[Candidate, ...]
    as_of: datetime
    cursor: str | None = None


@dataclass(frozen=True)
class WalletBalance:
    wallet_id: UUID
    category: Literal["alimentação", "refeição"] | None
    cents: int


@dataclass(frozen=True)
class LedgerEntry:
    id: int
    wallet_id: UUID
    kind: Literal["CREDIT", "PURCHASE", "REVERSAL"]
    cents: int
    at: datetime
    shop: UUID | None = None
    reversed_id: int | None = None

    @property
    def signed(self) -> int:
        return -self.cents if self.kind == "PURCHASE" else self.cents


@dataclass(frozen=True)
class StatementPage:
    """Do mais novo para o mais antigo. `total` conta todos os lançamentos do titular."""

    entries: tuple[LedgerEntry, ...]
    total: int


@dataclass(frozen=True)
class Authorized[T]:
    subject: str
    value: T


class JavaClient(Protocol):
    async def get_my_attempt(self, *, token: str, attempt_id: UUID) -> Authorized[Decision]: ...

    async def list_my_attempts(
        self, *, token: str, start: datetime, end: datetime, cursor: str | None, limit: int
    ) -> Authorized[Page]: ...

    async def has_open_confirmation(
        self,
        *,
        token: str,
        category: Literal["alimentação", "refeição"],
        start: datetime,
        end: datetime,
    ) -> Authorized[bool | None]:
        """None quando as tentativas mais recentes não bastam para negar."""
        ...

    async def get_my_balances(self, *, token: str) -> Authorized[tuple[WalletBalance, ...]]: ...

    async def get_my_statement(
        self, *, token: str, page: int, size: int
    ) -> Authorized[StatementPage]: ...


class FakeJavaClient:
    """Fixtures sintéticas indexadas por perfil. Sem validação JWT real."""

    def __init__(
        self,
        fixtures: Mapping[str, tuple[Decision, ...]],
        *,
        sessions: Mapping[str, str] | None = None,
        forbidden: tuple[str, ...] = (),
        unavailable: bool = False,
        wallets: Mapping[str, Mapping[UUID, Literal["alimentação", "refeição"]]] | None = None,
        ledger: Mapping[str, list[LedgerEntry]] | None = None,
    ) -> None:
        self.fixtures = fixtures
        self.sessions = sessions if sessions is not None else {s: s for s in fixtures}
        self.forbidden = forbidden
        self.unavailable = unavailable
        self.wallets = wallets or {}
        self.ledger = ledger or {}
        self.calls: list[tuple[str, str]] = []
        self._keys: dict[str, tuple[str, datetime, UUID]] = {}

    def _authorize(self, token: str, path: str) -> str:
        self.calls.append(("GET", path))
        if self.unavailable:
            raise JavaFailure(503)
        if token in self.forbidden:
            raise JavaFailure(403)
        if not token or token not in self.sessions:
            raise JavaFailure(401)
        return self.sessions[token]

    async def get_my_attempt(self, *, token: str, attempt_id: UUID) -> Authorized[Decision]:
        subject = self._authorize(token, f"{PATH}/{attempt_id}")
        for item in self.fixtures[subject]:
            if item.attempt_id == attempt_id:
                return Authorized(subject, item)
        raise JavaFailure(404)

    async def list_my_attempts(
        self, *, token: str, start: datetime, end: datetime, cursor: str | None, limit: int
    ) -> Authorized[Page]:
        subject = self._authorize(token, PATH)
        key = self._keys.get(cursor) if cursor else None
        if cursor and (not key or key[0] != subject):
            raise JavaFailure(400)
        rows = [
            Candidate.model_validate(
                {
                    "attemptId": d.attempt_id,
                    "amountCents": d.amount_cents,
                    "occurredAt": d.occurred_at,
                }
            )
            for d in self.fixtures[subject]
            if d.occurred_at
            and start <= d.occurred_at < end
            and (not key or (d.occurred_at, d.attempt_id) < key[1:])
        ]
        rows.sort(key=lambda x: (x.occurred_at, x.attempt_id), reverse=True)
        more = None
        if len(rows) > limit:
            last = rows[limit - 1]
            more = token_urlsafe(24)
            self._keys[more] = (subject, last.occurred_at, last.attempt_id)
        return Authorized(subject, Page(tuple(rows[:limit]), datetime.now(UTC), more))

    async def has_open_confirmation(
        self,
        *,
        token: str,
        category: Literal["alimentação", "refeição"],
        start: datetime,
        end: datetime,
    ) -> Authorized[bool | None]:
        subject = self._authorize(token, PATH)
        return Authorized(
            subject,
            any(
                d.status == Status.PENDING_CONFIRMATION
                and d.wallet_category == category
                and d.occurred_at
                and start <= d.occurred_at < end
                for d in self.fixtures[subject]
            ),
        )

    async def get_my_balances(self, *, token: str) -> Authorized[tuple[WalletBalance, ...]]:
        subject = self._authorize(token, BALANCE_PATH)
        rows = self.ledger.get(subject, [])
        return Authorized(
            subject,
            tuple(
                WalletBalance(key, category, sum(e.signed for e in rows if e.wallet_id == key))
                for key, category in self.wallets.get(subject, {}).items()
            ),
        )

    async def get_my_statement(
        self, *, token: str, page: int, size: int
    ) -> Authorized[StatementPage]:
        subject = self._authorize(token, STATEMENT_PATH)
        rows = sorted(self.ledger.get(subject, []), key=lambda e: (e.at, e.id), reverse=True)
        return Authorized(
            subject, StatementPage(tuple(rows[page * size : (page + 1) * size]), len(rows))
        )
