from datetime import date as Date
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import (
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
    BLOCKED = "BLOCKED"
    APPROVED = "APPROVED"
    REVERSED = "REVERSED"
    UNKNOWN = "UNKNOWN"


class Reason(StrEnum):
    INSUFFICIENT_FUNDS = "INSUFFICIENT_FUNDS"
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
    date: Date
    amount_cents: Cents

    @field_validator("date", mode="before")
    @classmethod
    def local_date(cls, value: object) -> Date:
        if isinstance(value, str) and len(value) == 10:
            parsed = Date.fromisoformat(value)
            if parsed.isoformat() == value:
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
    attempt_id: Reference | None = None
    filters: Filters | None = None

    @model_validator(mode="after")
    def alternative_selection(self) -> Self:
        if self.attempt_id is not None and self.filters is not None:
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
        ]
    ] = Field(min_length=1)


class PolicyEvidence(Contract):
    id: Reference
    type: Literal["POLICY"] = "POLICY"
    document: str
    version: str
    section: str


class Candidate(Contract):
    attempt_id: Reference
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
    attempt_id: Reference | None = None
    status: Status | None = None
    reason_code: Reason | None = None
    as_of: AwareDatetime | None = None
    message: str
    next_action: Action
    evidence: list[DecisionEvidence | PolicyEvidence] = Field(default_factory=list)
    mode: Literal["RULES"] = "RULES"
    candidates: list[Candidate] = Field(default_factory=list, max_length=5)
    next_cursor: Reference | None = None
    support_draft: SupportDraft | None = None


class ErrorResponse(Contract):
    request_id: Reference
    code: Literal[401, 403, 404, 422, 429, 503]
    message: str
