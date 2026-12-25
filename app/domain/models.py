from datetime import date as Date
from enum import StrEnum
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AliasChoices,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)
from pydantic.alias_generators import to_camel

type Reference = Annotated[str, StringConstraints(min_length=1, pattern=r"^\S+$")]
type Cents = Annotated[int, Field(strict=True, gt=0)]


class Status(StrEnum):
    DECLINED = "DECLINED"
    PENDING_CONFIRMATION = "PENDING_CONFIRMATION"
    EXPIRED = "EXPIRED"
    EXHAUSTED = "EXHAUSTED"
    APPROVED = "APPROVED"
    REVERSED = "REVERSED"
    UNKNOWN = "UNKNOWN"


class Reason(StrEnum):
    CONFIRMATION_CODE_INVALID = "CONFIRMATION_CODE_INVALID"
    CONFIRMATION_EXPIRED = "CONFIRMATION_EXPIRED"
    CONFIRMATION_ATTEMPTS_EXHAUSTED = "CONFIRMATION_ATTEMPTS_EXHAUSTED"
    INSUFFICIENT_FUNDS = "INSUFFICIENT_FUNDS"
    PENDING_LIMIT_REACHED = "PENDING_LIMIT_REACHED"
    CATEGORY_MISMATCH = "CATEGORY_MISMATCH"


class Outcome(StrEnum):
    EXPLAINED = "EXPLAINED"
    NEEDS_SELECTION = "NEEDS_SELECTION"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    STATUS_ONLY = "STATUS_ONLY"
    OUT_OF_SCOPE = "OUT_OF_SCOPE"


class Action(StrEnum):
    VIEW_WALLET = "VIEW_WALLET"
    VIEW_ELIGIBLE_CATEGORY = "VIEW_ELIGIBLE_CATEGORY"
    OPEN_OFFICIAL_FLOW = "OPEN_OFFICIAL_FLOW"
    VIEW_RECEIPT = "VIEW_RECEIPT"
    SELECT_ATTEMPT = "SELECT_ATTEMPT"
    REVIEW_SUPPORT_DRAFT = "REVIEW_SUPPORT_DRAFT"
    NONE = "NONE"


class Contract(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, extra="forbid", hide_input_in_errors=True)


class Filters(Contract):
    local_date: Date = Field(
        validation_alias=AliasChoices("localDate", "date"),
        description=(
            "Dia civil (AAAA-MM-DD) no fuso America/Sao_Paulo, fixo no servidor, "
            "independentemente do fuso do cliente."
        ),
    )
    amount_cents: Cents

    @field_validator("local_date", mode="before")
    @classmethod
    def parse_date(cls, value: object) -> Date:
        if isinstance(value, str) and len(value) == 10:
            parsed = Date.fromisoformat(value)
            if parsed.isoformat() == value and parsed != Date.max:
                return parsed
        raise ValueError("Use AAAA-MM-DD")


class DiagnosisRequest(Contract):
    model_config = ConfigDict(
        json_schema_extra={
            "not": {
                "required": ["attemptId", "filters"],
                "properties": {"attemptId": {"type": "string"}, "filters": {"type": "object"}},
            }
        }
    )
    question: str = Field(min_length=1, max_length=500, pattern=r"\S", repr=False)
    locale: Literal["pt-BR"] = "pt-BR"
    attempt_id: UUID | None = None
    cursor: Reference | None = Field(default=None, max_length=200)
    filters: Filters | None = None

    @model_validator(mode="after")
    def alternative_selection(self) -> Self:
        if self.attempt_id is not None and (self.filters is not None or self.cursor is not None):
            raise ValueError("Escolha attemptId ou filters")
        return self


class DecisionEvidence(Contract):
    id: Reference
    type: Literal["DECISION"] = "DECISION"
    fields: list[
        Literal[
            "status",
            "amountCents",
            "walletCategory",
            "acceptedCategory",
            "reasonCode",
            "availableCentsAtDecision",
            "occurredAt",
            "pendingExpiresAt",
            "reversalOccurredAt",
            "reversalAmountCents",
        ]
    ] = Field(min_length=1)


class PolicyEvidence(Contract):
    id: Reference
    type: Literal["POLICY"] = "POLICY"
    document: str
    version: str
    section: str


class Movement(Contract):
    model_config = ConfigDict(validate_by_name=True)
    entry_id: int
    kind: Literal["CREDIT", "PURCHASE", "REVERSAL"]
    amount_cents: Cents
    occurred_at: AwareDatetime
    demo_shop_name: str | None = Field(
        description="Nome do catálogo fictício. O Java só tem identificador e categoria da loja."
    )
    reversed_entry_id: int | None
    reversed_occurred_at: AwareDatetime | None = Field(
        description="Instante da compra estornada, quando ela está no trecho lido do extrato."
    )


class WalletStatement(Contract):
    model_config = ConfigDict(validate_by_name=True)
    wallet_category: Literal["alimentação", "refeição"] | None
    opening_cents: int | None = Field(ge=0, description="Nulo quando a lista está incompleta.")
    current_cents: int = Field(ge=0)
    movements: list[Movement]


class StatementEvidence(Contract):
    """Saldo e extrato do titular, lidos agora. Não são gravados nem enviados ao modelo."""

    model_config = ConfigDict(validate_by_name=True)
    id: Reference
    type: Literal["STATEMENT"] = "STATEMENT"
    since: AwareDatetime
    complete: bool
    wallets: list[WalletStatement]


class Candidate(Contract):
    reason_code: None = None
    attempt_id: UUID
    occurred_at: AwareDatetime
    amount_cents: Cents


class SupportDraft(Contract):
    reference: Reference
    occurred_at: AwareDatetime
    facts: list[str]
    gap: str
    question: str


class DiagnosisResponse(Contract):
    model_config = ConfigDict(validate_by_name=True)
    request_id: Reference
    outcome: Outcome
    attempt_id: UUID | None = None
    status: Status | None = None
    reason_code: Reason | None = None
    as_of: AwareDatetime | None = None
    message: str
    next_action: Action
    evidence: list[DecisionEvidence | PolicyEvidence | StatementEvidence] = Field(
        default_factory=list
    )
    mode: Literal["RULES", "REPLAY", "LIVE"] = "RULES"
    real_model_stages: list[Literal["intent", "explanation", "embedding", "retrieval"]] = Field(
        default_factory=list
    )
    candidates: list[Candidate] = Field(default_factory=list, max_length=5)
    candidates_has_more: bool = False
    candidates_next_cursor: Reference | None = None
    support_draft: SupportDraft | None = None

    @model_validator(mode="after")
    def consistent_selection(self) -> Self:
        if self.candidates_has_more != bool(self.candidates_next_cursor):
            raise ValueError("Paginação inconsistente")
        if (self.outcome == Outcome.NEEDS_SELECTION) != bool(self.candidates):
            raise ValueError("Seleção exige candidatos")
        return self


class ErrorResponse(Contract):
    request_id: Reference
    code: Literal[401, 403, 404, 422, 429, 503]
    message: str


class ProgressEvent(Contract):
    request_id: str = Field(min_length=1)
    stage: Literal["CHECKING"]


class AttemptsPage(Contract):
    as_of: AwareDatetime
    items: list[Candidate] = Field(max_length=50)
    next_cursor: Reference | None
