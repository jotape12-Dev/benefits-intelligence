from typing import Literal

from pydantic import AwareDatetime

from app.domain.models import (
    Action,
    Cents,
    Contract,
    DecisionEvidence,
    DiagnosisResponse,
    Outcome,
    Reason,
    Reference,
    Status,
)


class Decision(Contract):
    """Somente fatos de uma leitura autorizada, sem inferências da pergunta."""

    attempt_id: Reference
    event_id: Reference | None = None
    as_of: AwareDatetime | None = None
    status: Status | None = None
    reason_code: Reason | None = None
    amount_cents: Cents | None = None
    accepted_category: Literal["alimentação", "refeição"] | None = None


def reais(cents: int) -> str:
    if type(cents) is not int or cents < 0:
        raise ValueError("Centavos inteiros não negativos")
    units, remainder = divmod(cents, 100)
    return f"R$ {units:,}".replace(",", ".") + f",{remainder:02d}"


STATUS_RULES = {
    Status.PENDING_CONFIRMATION: (
        "A compra aguarda confirmação. Consulte o fluxo oficial no app.",
        Action.OPEN_OFFICIAL_FLOW,
    ),
    Status.EXPIRED: ("A confirmação expirou. Consulte o app.", Action.OPEN_OFFICIAL_FLOW),
    Status.BLOCKED: ("A confirmação foi bloqueada. Consulte o app.", Action.OPEN_OFFICIAL_FLOW),
    Status.APPROVED: ("A compra foi aprovada.", Action.VIEW_RECEIPT),
    Status.REVERSED: ("Há um estorno vinculado à compra.", Action.VIEW_RECEIPT),
}


def explain(decision: Decision, request_id: str) -> DiagnosisResponse:
    status = decision.status
    reason = decision.reason_code
    if (
        not decision.event_id
        or not decision.as_of
        or status in (None, Status.UNKNOWN)
        or (status != Status.DECLINED and reason is not None)
    ):
        return DiagnosisResponse(
            request_id=request_id,
            attempt_id=decision.attempt_id,
            outcome=Outcome.INSUFFICIENT_EVIDENCE,
            next_action=Action.NONE,
            message="Não foi possível confirmar o motivo. Consulte novamente.",
        )

    evidence = DecisionEvidence(id=decision.event_id, fields=["status"])
    outcome = Outcome.STATUS_ONLY
    if status == Status.DECLINED:
        subject = "A compra"
        if decision.amount_cents is not None:
            subject += f" de {reais(decision.amount_cents)}"
            evidence.fields.append("amountCents")
        message = f"{subject} foi recusada. Não foi possível confirmar o motivo."
        action = Action.NONE
        if reason is not None:
            evidence.fields.append("reasonCode")
            outcome = Outcome.EXPLAINED
            if reason == Reason.INSUFFICIENT_FUNDS:
                message = (
                    f"{subject} foi recusada por saldo insuficiente na carteira naquele momento."
                )
                action = Action.VIEW_WALLET
            elif reason == Reason.CATEGORY_MISMATCH:
                message = (
                    f"{subject} foi recusada porque a categoria não era aceita nessa tentativa."
                )
                if decision.accepted_category:
                    evidence.fields.append("acceptedCategory")
                    message += f" A categoria aceita era {decision.accepted_category}."
                    action = Action.VIEW_ELIGIBLE_CATEGORY
    else:
        message, action = STATUS_RULES[status]

    return DiagnosisResponse(
        request_id=request_id,
        attempt_id=decision.attempt_id,
        as_of=decision.as_of,
        status=status,
        reason_code=reason,
        outcome=outcome,
        next_action=action,
        message=message,
        evidence=[evidence],
    )
