"""Leituras autorizadas do contrato M1. Sem ativação automática."""

import base64
import json
import logging
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

import httpx
from pydantic import (
    AwareDatetime,
    ConfigDict,
    Field,
    StrictInt,
    StringConstraints,
    TypeAdapter,
    model_validator,
)

from app.config import Settings
from app.domain.limits import JavaFailure
from app.domain.models import Candidate, Cents, Contract, Reason, Status
from app.domain.rules import Decision
from app.integrations.java import (
    BALANCE_PATH,
    PATH,
    STATEMENT_PATH,
    Authorized,
    LedgerEntry,
    Page,
    StatementPage,
    WalletBalance,
)

# Só motivo e categoria aceitam código novo, e apenas no formato das constantes do Java.
# O valor desconhecido nunca sai deste módulo: não vai para resposta, log ou modelo.
type Code = Annotated[str, StringConstraints(max_length=64, pattern=r"^[A-Z][A-Z0-9_]*$")]
type ReasonCode = Annotated[Reason | Code | None, Field(union_mode="left_to_right")]
CATEGORY: dict[str, Literal["alimentação", "refeição"]] = {
    "ALIMENTACAO": "alimentação",
    "REFEICAO": "refeição",
}


def _unrecognized(reason: str | None) -> bool:
    return reason is not None and not isinstance(reason, Reason)


class Upstream(Contract):
    """Leitura do Java. Campo novo é ignorado; campo conhecido ausente ou inválido falha."""

    model_config = ConfigDict(extra="ignore")


class Summary(Upstream):
    attempt_id: UUID
    status: Status
    reason_code: ReasonCode
    occurred_at: AwareDatetime
    amount_cents: Cents
    currency: Literal["BRL"]
    wallet_category: Code
    accepted_category: Code
    merchant_id: UUID
    version: StrictInt = Field(ge=1)

    @model_validator(mode="after")
    def check_summary_reason(self) -> Summary:
        if (
            self.status == Status.PENDING_CONFIRMATION
            and isinstance(self.reason_code, Reason)
            or self.reason_code == Reason.CONFIRMATION_CODE_INVALID
        ):
            raise ValueError("Motivo inválido no resumo de tentativa")
        return self

    def has_unrecognized_code(self) -> bool:
        return _unrecognized(self.reason_code) or not (
            {self.wallet_category, self.accepted_category} <= CATEGORY.keys()
        )


class Listing(Upstream):
    items: list[Summary] = Field(max_length=50)
    as_of: AwareDatetime
    next_cursor: str | None = Field(min_length=1, max_length=200)


class Event(Upstream):
    event_id: UUID
    sequence: StrictInt = Field(ge=1)
    type: Literal[
        "DECIDED",
        "PENDING_CREATED",
        "CONFIRMATION_FAILED",
        "CONFIRMATION_DECLINED",
        "CONFIRMED",
        "EXPIRED",
        "EXHAUSTED",
        "REVERSED",
    ]
    status: Status
    reason_code: ReasonCode
    occurred_at: AwareDatetime
    recorded_at: AwareDatetime


class Detail(Summary):
    as_of: AwareDatetime
    status_source: Literal["RECORDED", "PROJECTED_EXPIRY"]
    rule_version: str | None
    available_cents_at_decision: StrictInt | None = Field(ge=0)
    ledger_entry_id: StrictInt | None
    reversal_ledger_entry_id: StrictInt | None
    pending_expires_at: AwareDatetime | None
    events: list[Event] = Field(min_length=1)

    def has_unrecognized_code(self) -> bool:
        return super().has_unrecognized_code() or any(
            _unrecognized(e.reason_code) for e in self.events
        )

    def decision(self, key: UUID) -> Decision:
        if (
            self.attempt_id != key
            or len(self.events) != self.version
            or any(e.sequence != i for i, e in enumerate(self.events, 1))
        ):
            raise ValueError
        # Falhas de confirmação não são a decisão da tentativa.
        effective = [
            e for e in self.events if e.type not in {"CONFIRMATION_DECLINED", "CONFIRMATION_FAILED"}
        ]
        if not effective:
            raise ValueError
        event = effective[-1]
        if self.status_source == "PROJECTED_EXPIRY":
            if (
                self.status != Status.EXPIRED
                or self.reason_code != Reason.CONFIRMATION_EXPIRED
                or event.status != Status.PENDING_CONFIRMATION
                or not self.pending_expires_at
                or self.pending_expires_at > self.as_of
            ):
                raise ValueError
        elif event.status != self.status or event.reason_code != self.reason_code:
            raise ValueError
        if self.available_cents_at_decision is not None and (
            self.reason_code != Reason.INSUFFICIENT_FUNDS or event.type != "DECIDED"
        ):
            raise ValueError
        last = self.events[-1]
        failure: Reason | None = None
        unrecognized = _unrecognized(self.reason_code)
        if self.status == Status.PENDING_CONFIRMATION and last != event:
            # Se o último evento não é o decisivo, ele é uma das duas falhas filtradas acima.
            failure = {
                "CONFIRMATION_DECLINED": Reason.INSUFFICIENT_FUNDS,
                "CONFIRMATION_FAILED": Reason.CONFIRMATION_CODE_INVALID,
            }[last.type]
            if _unrecognized(last.reason_code):
                failure, unrecognized = None, True
            elif last.reason_code != failure:
                raise ValueError
        return Decision.model_validate(
            {
                "attemptId": key,
                "eventId": str(event.event_id),
                "confirmationEventId": str(last.event_id) if failure else None,
                "confirmationReason": failure,
                "asOf": self.as_of,
                "occurredAt": self.occurred_at,
                "status": self.status,
                "reasonCode": None if unrecognized else self.reason_code,
                "reasonUnrecognized": unrecognized,
                "amountCents": self.amount_cents,
                "walletCategory": CATEGORY.get(self.wallet_category),
                "acceptedCategory": CATEGORY.get(self.accepted_category),
                "availableCentsAtDecision": self.available_cents_at_decision,
                "pendingExpiresAt": self.pending_expires_at,
                "ledgerEntryId": self.ledger_entry_id,
                "reversalLedgerEntryId": self.reversal_ledger_entry_id,
            }
        )


class Balance(Upstream):
    carteira_id: UUID
    categoria: Code
    saldo_centavos: StrictInt = Field(ge=0)


class Entry(Upstream):
    id: StrictInt
    carteira_id: UUID
    # Tipo novo pode somar ou subtrair, então falha em vez de ser ignorado.
    tipo: Literal["CREDITO", "DEBITO", "ESTORNO"]
    valor_centavos: Cents
    # O Java omite estes dois quando não se aplicam (crédito não tem loja, compra não estorna).
    estabelecimento_id: UUID | None = None
    lancamento_estornado_id: StrictInt | None = None
    criado_em: AwareDatetime


class Statement(Upstream):
    content: list[Entry]
    number: StrictInt
    total_elements: StrictInt = Field(ge=0)


BALANCES = TypeAdapter(list[Balance])
KIND: dict[str, Literal["CREDIT", "PURCHASE", "REVERSAL"]] = {
    "CREDITO": "CREDIT",
    "DEBITO": "PURCHASE",
    "ESTORNO": "REVERSAL",
}


@dataclass(frozen=True)
class ReportedAttempt:
    java_shop: UUID
    occurred_at: datetime
    status: Status | None
    reason: Reason | None


def _warn_unrecognized(items: list[Summary]) -> None:
    """A tolerância não pode esconder a divergência de contrato de quem opera."""
    count = sum(item.has_unrecognized_code() for item in items)
    if count:
        logging.getLogger(__name__).warning(
            "Contrato Java: %d tentativa(s) com motivo ou categoria desconhecidos.", count
        )


def verified_subject(token: str) -> str:
    """Somente após HTTP 200 do Java. uid serve exclusivamente à janela de limite."""
    _, payload, _ = token.split(".")
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    uid = claims.get("uid") if isinstance(claims, dict) else None
    if type(uid) not in (int, str) or not str(uid).strip():
        raise ValueError
    return str(uid)


class HttpJavaClient:
    def __init__(
        self, settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        url = settings.java_api_base_url
        if (
            url.username
            or url.password
            or url.query
            or url.fragment
            or url.path != "/"
            or (
                url.scheme != "https"
                and (
                    settings.app_env != "local"
                    or url.host not in {"localhost", "127.0.0.1", "[::1]", "beneficios-api"}
                )
            )
        ):
            raise ValueError("Origem Java inválida")
        self._origin = str(url).rstrip("/")
        self._transport = transport

    async def _get(
        self, token: str, key: UUID | None, params: dict[str, str], path: str = PATH
    ) -> tuple[str, bytes]:
        if not token or not token.isascii() or not token.isprintable() or " " in token:
            raise JavaFailure(401)
        url = self._origin + path
        if key is not None:
            url += "/" + str(UUID(str(key)))
        try:
            async with httpx.AsyncClient(
                trust_env=False, follow_redirects=False, transport=self._transport, timeout=2.0
            ) as client:
                response = await client.get(
                    url, headers={"Authorization": "Bearer " + token}, params=params
                )
        except httpx.TransportError:
            raise JavaFailure(503) from None
        if response.status_code != 200:
            status = response.status_code
            subject = None
            if status in {403, 404}:
                with suppress(ValueError):
                    subject = verified_subject(token)
            raise JavaFailure(
                status if status in {400, 401, 403, 404} else (503 if status >= 500 else 500),
                subject=subject,
            )
        try:
            return verified_subject(token), response.content
        except ValueError:
            raise JavaFailure(500) from None

    async def get_my_attempt(self, *, token: str, attempt_id: UUID) -> Authorized[Decision]:
        subject, raw = await self._get(token, attempt_id, {})
        try:
            detail = Detail.model_validate_json(raw)
            decision = detail.decision(attempt_id)
            _warn_unrecognized([detail])
            return Authorized(subject, decision)
        except ValueError:
            raise JavaFailure(500) from None

    async def get_reported_attempt(
        self, *, token: str, attempt_id: UUID
    ) -> Authorized[ReportedAttempt]:
        """Loja e motivo como o Java registrou, só para tentativa do titular do token."""
        subject, raw = await self._get(token, attempt_id, {})
        try:
            detail = Detail.model_validate_json(raw)
            decision = detail.decision(attempt_id)
        except ValueError:
            raise JavaFailure(500) from None
        return Authorized(
            subject,
            ReportedAttempt(
                detail.merchant_id, detail.occurred_at, decision.status, decision.reason_code
            ),
        )

    async def _list(
        self, token: str, start: datetime, end: datetime, cursor: str | None, limit: int
    ) -> Authorized[Listing]:
        if (
            start.utcoffset() is None
            or end.utcoffset() is None
            or not timedelta(0) < end - start <= timedelta(days=30)
            or not 1 <= limit <= 50
            or (cursor is not None and not 1 <= len(cursor) <= 200)
        ):
            raise JavaFailure(400)
        params = {
            "from": start.astimezone(UTC).isoformat(),
            "to": end.astimezone(UTC).isoformat(),
            "limit": str(limit),
        }
        if cursor:
            params["cursor"] = cursor
        subject, raw = await self._get(token, None, params)
        try:
            listing = Listing.model_validate_json(raw)
            if len(listing.items) > limit:
                raise ValueError
        except ValueError:
            raise JavaFailure(500) from None
        return Authorized(subject, listing)

    async def has_open_confirmation(
        self,
        *,
        token: str,
        category: Literal["alimentação", "refeição"],
        start: datetime,
        end: datetime,
    ) -> Authorized[bool | None]:
        read = await self._list(token, start, end, None, 50)
        listing = read.value
        # O Java aplica o vencimento na leitura: pendente aqui ainda pode ser confirmada.
        pending = [i for i in listing.items if i.status == Status.PENDING_CONFIRMATION]
        if any(CATEGORY.get(i.wallet_category) == category for i in pending):
            return Authorized(read.subject, True)
        unknown = listing.next_cursor or any(i.wallet_category not in CATEGORY for i in pending)
        return Authorized(read.subject, None if unknown else False)

    async def list_my_attempts(
        self, *, token: str, start: datetime, end: datetime, cursor: str | None, limit: int
    ) -> Authorized[Page]:
        read = await self._list(token, start, end, cursor, limit)
        listing = read.value
        try:
            items = tuple(
                Candidate.model_validate(
                    {
                        "attemptId": i.attempt_id,
                        "amountCents": i.amount_cents,
                        "occurredAt": i.occurred_at,
                    }
                )
                for i in listing.items
            )
            _warn_unrecognized(listing.items)
            return Authorized(read.subject, Page(items, listing.as_of, listing.next_cursor))
        except ValueError:
            raise JavaFailure(500) from None

    async def get_my_balances(self, *, token: str) -> Authorized[tuple[WalletBalance, ...]]:
        subject, raw = await self._get(token, None, {}, BALANCE_PATH)
        try:
            rows = BALANCES.validate_json(raw)
            if len({r.carteira_id for r in rows}) != len(rows):
                raise ValueError
        except ValueError:
            raise JavaFailure(500) from None
        return Authorized(
            subject,
            tuple(
                WalletBalance(r.carteira_id, CATEGORY.get(r.categoria), r.saldo_centavos)
                for r in rows
            ),
        )

    async def get_my_statement(
        self, *, token: str, page: int, size: int
    ) -> Authorized[StatementPage]:
        params = {"page": str(page), "size": str(size)}
        subject, raw = await self._get(token, None, params, STATEMENT_PATH)
        try:
            statement = Statement.model_validate_json(raw)
            order = [(e.criado_em, e.id) for e in statement.content]
            # A janela para de paginar no primeiro lançamento antigo, então a ordem importa.
            if (
                statement.number != page
                or len(order) > size
                or order != sorted(set(order), reverse=True)
            ):
                raise ValueError
        except ValueError:
            raise JavaFailure(500) from None
        return Authorized(
            subject,
            StatementPage(
                tuple(
                    LedgerEntry(
                        e.id,
                        e.carteira_id,
                        KIND[e.tipo],
                        e.valor_centavos,
                        e.criado_em,
                        e.estabelecimento_id,
                        e.lancamento_estornado_id,
                    )
                    for e in statement.content
                ),
                statement.total_elements,
            ),
        )
