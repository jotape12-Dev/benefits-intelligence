"""Leituras autorizadas do contrato M1. Sem ativação automática."""

import base64
import json
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

import httpx
from pydantic import AwareDatetime, Field, StrictInt, model_validator

from app.config import Settings
from app.domain.limits import JavaFailure
from app.domain.models import Candidate, Cents, Contract, Reason, Status
from app.domain.rules import Decision
from app.integrations.java import PATH, Authorized, Page

type Category = Literal["ALIMENTACAO", "REFEICAO"]
CATEGORY = {"ALIMENTACAO": "alimentação", "REFEICAO": "refeição"}


class Summary(Contract):
    attempt_id: UUID
    status: Status
    reason_code: Reason | None
    occurred_at: AwareDatetime
    amount_cents: Cents
    currency: Literal["BRL"]
    wallet_category: Category
    accepted_category: Category
    merchant_id: UUID
    version: StrictInt = Field(ge=1)

    @model_validator(mode="after")
    def check_summary_reason(self) -> Summary:
        if (
            self.status == Status.PENDING_CONFIRMATION
            and self.reason_code is not None
            or self.reason_code == Reason.CONFIRMATION_CODE_INVALID
        ):
            raise ValueError("Motivo inválido no resumo de tentativa")
        return self


class Listing(Contract):
    items: list[Summary] = Field(max_length=50)
    as_of: AwareDatetime
    next_cursor: str | None = Field(min_length=1, max_length=200)


class Event(Contract):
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
    reason_code: Reason | None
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
        failure = None
        if self.status == Status.PENDING_CONFIRMATION and last != event:
            failure = {
                "CONFIRMATION_DECLINED": Reason.INSUFFICIENT_FUNDS,
                "CONFIRMATION_FAILED": Reason.CONFIRMATION_CODE_INVALID,
            }.get(last.type)
            if not failure or last.reason_code != failure:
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
                "reasonCode": self.reason_code,
                "amountCents": self.amount_cents,
                "walletCategory": CATEGORY[self.wallet_category],
                "acceptedCategory": CATEGORY[self.accepted_category],
                "availableCentsAtDecision": self.available_cents_at_decision,
            }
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

    async def _get(self, token: str, key: UUID | None, params: dict[str, str]) -> tuple[str, bytes]:
        if not token or not token.isascii() or not token.isprintable() or " " in token:
            raise JavaFailure(401)
        url = self._origin + PATH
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
            raise JavaFailure(
                status if status in {400, 401, 403, 404} else (503 if status >= 500 else 500)
            )
        try:
            return verified_subject(token), response.content
        except ValueError:
            raise JavaFailure(500) from None

    async def get_my_attempt(self, *, token: str, attempt_id: UUID) -> Authorized[Decision]:
        subject, raw = await self._get(token, attempt_id, {})
        try:
            return Authorized(subject, Detail.model_validate_json(raw).decision(attempt_id))
        except ValueError:
            raise JavaFailure(500) from None

    async def list_my_attempts(
        self, *, token: str, start: datetime, end: datetime, cursor: str | None, limit: int
    ) -> Authorized[Page]:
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
            return Authorized(subject, Page(items, listing.as_of, listing.next_cursor))
        except ValueError:
            raise JavaFailure(500) from None
