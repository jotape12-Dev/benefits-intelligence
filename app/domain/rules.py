from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, ConfigDict, Field

from app.domain.input import LOCAL
from app.domain.models import (
    Action,
    Cents,
    Contract,
    DecisionEvidence,
    DiagnosisResponse,
    Outcome,
    PolicyEvidence,
    Reason,
    Reference,
    StatementEvidence,
    Status,
)


class Decision(Contract):
    """Somente fatos de uma leitura autorizada, sem inferências da pergunta."""

    model_config = ConfigDict(frozen=True)
    attempt_id: UUID
    occurred_at: AwareDatetime | None = None
    available_cents_at_decision: int | None = Field(default=None, strict=True, ge=0)
    wallet_category: Literal["alimentação", "refeição"] | None = None
    confirmation_event_id: Reference | None = None
    confirmation_reason: (
        Literal[Reason.INSUFFICIENT_FUNDS, Reason.CONFIRMATION_CODE_INVALID] | None
    ) = None
    event_id: Reference | None = None
    as_of: AwareDatetime | None = None
    status: Status | None = None
    reason_code: Reason | None = None
    # O Java registrou um motivo que este serviço não conhece. Não é o mesmo que motivo ausente.
    reason_unrecognized: bool = False
    amount_cents: Cents | None = None
    accepted_category: Literal["alimentação", "refeição"] | None = None
    pending_expires_at: AwareDatetime | None = None
    ledger_entry_id: int | None = None
    reversal_ledger_entry_id: int | None = None


@dataclass(frozen=True)
class Reversal:
    """Lançamento de estorno lido no extrato e conferido com a compra."""

    at: datetime
    cents: int


def reais(cents: int) -> str:
    if type(cents) is not int or cents < 0:
        raise ValueError("Centavos inteiros não negativos")
    units, remainder = divmod(cents, 100)
    return f"R$ {units:,}".replace(",", ".") + f",{remainder:02d}"


STATUS_RULES = {
    Status.PENDING_CONFIRMATION: (
        "A compra aguarda confirmação.",
        Action.OPEN_OFFICIAL_FLOW,
    ),
    # O Java recusa confirmar nos dois casos: nenhum passo a oferecer.
    Status.EXPIRED: ("A confirmação expirou.", Action.NONE),
    Status.EXHAUSTED: (
        "As tentativas de confirmação se esgotaram.\nEla não pode mais ser confirmada.",
        Action.NONE,
    ),
    Status.APPROVED: ("A compra foi aprovada.", Action.VIEW_RECEIPT),
    Status.REVERSED: ("A compra foi estornada.", Action.VIEW_RECEIPT),
}


CONFIRM_IN_APP = (
    " A confirmação é feita em Minha carteira → Confirmações. O assistente não confirma por você."
)


# No Java, a janela do limite tem a mesma duração do prazo de confirmação.
PENDING_LIMIT = (
    " O limite conta as compras ainda não confirmadas, inclusive com tentativas esgotadas, "
    "até o fim do prazo de confirmação de cada uma."
)


def _day(instant: datetime) -> str:
    return instant.astimezone(LOCAL).strftime("%d/%m/%Y")


def _minute(instant: datetime) -> str:
    # O minuto é truncado, então o texto nunca promete mais prazo do que existe.
    return instant.astimezone(LOCAL).strftime("%d/%m/%Y às %H:%M (horário de São Paulo)")


def _deadline(decision: Decision, now: datetime | None) -> tuple[str, bool, bool]:
    """Frase do prazo, se ela mostra a data e se ele já passou. É exclusivo, como no Java."""
    expires, as_of = decision.pending_expires_at, decision.as_of
    # O app destaca a primeira linha. O estado fica nela, e os detalhes na seguinte.
    unknown = "\nNão foi possível conferir até quando ela vale."
    if decision.status == Status.EXPIRED:
        if expires is None or as_of is None or expires > as_of:
            return "\nNão foi possível conferir quando o prazo terminou.", False, True
        return f"\nO prazo terminou em {_minute(expires)}.", True, True
    if expires is None or as_of is None:
        return unknown, False, False
    if expires <= as_of:
        # O Java já deveria informar EXPIRED: estado e prazo divergem.
        return unknown, False, True
    if now is not None and expires <= now:
        return f"\nO prazo era até {_minute(expires)} e pode já ter terminado.", True, True
    return f"\nEla vale até {_minute(expires)}.", True, False


def explain(
    decision: Decision,
    request_id: str,
    now: datetime | None = None,
    reversal: Reversal | None = None,
    open_confirmation: bool | None = None,
) -> DiagnosisResponse:
    status = decision.status
    reason = decision.reason_code
    confirmation = decision.confirmation_reason
    reasons = {
        Status.DECLINED: {
            Reason.CATEGORY_MISMATCH,
            Reason.INSUFFICIENT_FUNDS,
            Reason.PENDING_LIMIT_REACHED,
        },
        Status.EXPIRED: {Reason.CONFIRMATION_EXPIRED},
        Status.EXHAUSTED: {Reason.CONFIRMATION_ATTEMPTS_EXHAUSTED},
    }
    if (
        not decision.event_id
        or not decision.as_of
        or status in (None, Status.UNKNOWN)
        or (reason is not None and reason not in reasons.get(status, set()))
        # A recusa é um fato e continua informada. Nos demais estados, o motivo novo pode
        # mudar o sentido do estado, então nada é afirmado.
        or (decision.reason_unrecognized and status != Status.DECLINED)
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
            if decision.amount_cents is not None:
                outcome = Outcome.EXPLAINED
            if reason == Reason.INSUFFICIENT_FUNDS:
                message = (
                    f"{subject} foi recusada por saldo insuficiente na carteira naquele momento."
                )
                if decision.available_cents_at_decision is not None:
                    evidence.fields.append("availableCentsAtDecision")
                    message += f" Saldo na decisão: {reais(decision.available_cents_at_decision)}."
                action = Action.VIEW_WALLET
            elif reason == Reason.PENDING_LIMIT_REACHED:
                message = f"{subject} foi recusada porque o limite de pendências foi atingido."
                if open_confirmation:
                    action = Action.OPEN_OFFICIAL_FLOW
                else:
                    message += (
                        "\nAgora nenhuma compra desta carteira aguarda confirmação."
                        if open_confirmation is False
                        else "\nNão foi possível conferir se há compra aguardando confirmação."
                    )
                    message += PENDING_LIMIT
            elif reason == Reason.CATEGORY_MISMATCH:
                message = (
                    f"{subject} foi recusada porque a categoria não era aceita nessa tentativa."
                )
                if not decision.accepted_category or not decision.wallet_category:
                    outcome = Outcome.STATUS_ONLY
                if decision.wallet_category:
                    evidence.fields.append("walletCategory")
                    message += f" A carteira usada era de {decision.wallet_category}."
                if decision.accepted_category:
                    evidence.fields.append("acceptedCategory")
                    message += f" A categoria aceita era {decision.accepted_category}."
                    action = Action.VIEW_ELIGIBLE_CATEGORY
    else:
        message, action = STATUS_RULES[status]
        if reason:
            evidence.fields.append("reasonCode")
        if decision.amount_cents is not None:
            evidence.fields.append("amountCents")
            value = reais(decision.amount_cents)
            if status in {Status.EXHAUSTED, Status.EXPIRED}:
                message = f"Compra de {value}. {message}"
            else:
                message = message.replace("A compra", f"A compra de {value}")
        if status == Status.REVERSED:
            if reversal:
                message += (
                    f"\nO estorno de {_day(reversal.at)} devolveu {reais(reversal.cents)}"
                    " à carteira."
                )
                evidence.fields += ["reversalOccurredAt", "reversalAmountCents"]
            else:
                # Sem o lançamento conferido, nenhum valor: o da compra seria lido como devolvido.
                evidence.fields = ["status"]
                message = (
                    "Há um estorno vinculado à compra.\nNão foi possível conferir a data e o valor "
                    "devolvido. Consulte o extrato em Minha carteira."
                )
        if status == Status.EXPIRED:
            text, dated, _ = _deadline(decision, now)
            message += text + " Ela não pode mais ser confirmada."
            if dated:
                evidence.fields.append("pendingExpiresAt")

    sources: list[DecisionEvidence | PolicyEvidence | StatementEvidence] = [evidence]
    if status == Status.PENDING_CONFIRMATION and confirmation:
        event_id = decision.confirmation_event_id or decision.event_id
        failure = DecisionEvidence(id=event_id, fields=["reasonCode"])
        sources.append(failure)
        if confirmation == Reason.INSUFFICIENT_FUNDS:
            message += " A confirmação falhou por saldo insuficiente naquele momento."
        else:
            message += " A última confirmação não foi validada."
    if status == Status.PENDING_CONFIRMATION:
        text, dated, ended = _deadline(decision, now)
        message += text
        if ended:
            # Mandar confirmar contradiria o prazo, e o Java recusaria.
            message += " Consulte novamente."
            action = Action.NONE
        else:
            message += CONFIRM_IN_APP
        if dated:
            evidence.fields.append("pendingExpiresAt")
    return DiagnosisResponse(
        request_id=request_id,
        attempt_id=decision.attempt_id,
        as_of=decision.as_of,
        status=status,
        reason_code=confirmation if status == Status.PENDING_CONFIRMATION else reason,
        outcome=outcome,
        next_action=action,
        message=message,
        evidence=sources,
    )


@dataclass(frozen=True)
class PolicySection:
    evidence: PolicyEvidence
    start: datetime
    end: datetime
    text: str


def cite_category_rule(
    result: DiagnosisResponse, decision: Decision, sections: tuple[PolicySection, ...]
) -> None:
    """Somente metadados da seção permitida. Texto documental nunca define a saída."""
    when = decision.occurred_at
    if not when or result.reason_code != Reason.CATEGORY_MISMATCH:
        return
    eligible = [
        section.evidence
        for section in sections
        if section.start <= when < section.end
        and section.evidence.document == "beneficios-demo"
        and section.evidence.section == "2.1"
    ]
    if len(eligible) == 1:
        result.evidence.append(eligible[0])
