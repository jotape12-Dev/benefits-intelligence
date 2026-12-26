import re
from collections.abc import Callable
from datetime import UTC, datetime, time, timedelta
from uuid import UUID

from app.domain.input import LOCAL, guard_model_input, relative_date
from app.domain.limits import JavaFailure, ReadBudget, UserLimiter
from app.domain.models import (
    Action,
    Candidate,
    DiagnosisRequest,
    DiagnosisResponse,
    Outcome,
    SupportDraft,
)
from app.domain.pending import find_open_confirmation
from app.domain.purchase_claims import AmountReading, read_amounts, status_conflicts
from app.domain.reversal import find_reversal
from app.domain.rules import Decision, PolicySection, cite_category_rule, explain
from app.integrations.java import Authorized, JavaClient, Page

OUTSIDE = re.compile(
    r"\b(?:pix|transfira|transferir|pague|cancele|estorne|"
    r"receita|futebol|previsão do tempo|clima|piada|investir)\b",
    re.I,
)

# Datas de eventos posteriores não identificam o instante da compra (D9).
_DATE = re.compile(r"\b(hoje|ontem|\d{4}-\d{2}-\d{2})\b", re.I)
_OTHER_EVENT = re.compile(
    r"\b(?:cancel\w*|estorn\w*|devol\w*|reembols\w*|creditad[ao]|dep[oó]sito|"
    r"recebi (?:um )?cr[eé]dito)\b"
)
_PURCHASE_DATE = re.compile(
    r"\b(?:compras?|tentativa|transa[çc][ãa]o|pagamento)\s+(?:feit[ao]\s+|realizad[ao]\s+|de\s+)"
    r"$|\b(?:comprei|paguei|passei|passou|tentei|gastei|recus\w*|negad[ao])\s*$"
)


def _purchase_dates(text: str) -> list[str]:
    """Na dúvida, pedir confirmação. Excluir só datas ligadas a outro evento."""
    dates = []
    for clause in re.split(r"[;!?]|\.(?!\d)|\b(?:mas|porém|e)\b", text.lower()):
        for match in _DATE.finditer(clause):
            before, after = clause[: match.start()], clause[match.end() :]
            if _PURCHASE_DATE.search(before):
                dates.append(match[0])
                continue
            # A data pode vir depois do evento ou antes de seu verbo.
            prefix = _DATE.split(before)[-1]
            suffix = _DATE.split(after)[0]
            # Só uma ligação curta e explícita permite descartar a data.
            events = list(_OTHER_EVENT.finditer(prefix))
            if events and re.fullmatch(
                r"\s*(?:(?:a|o|da|do|minha|meu) (?:compra|transa[çc][ãa]o|pagamento) )?"
                r"(?:(?:caiu|chegou|foi feit[ao]|ocorreu) )?",
                prefix[events[-1].end() :],
            ):
                continue
            if not before.strip() or re.search(r"\b(?:que|q|foi)\s+$", before):
                event = _OTHER_EVENT.search(suffix)
                if event and re.fullmatch(
                    r"[ ,]*(?:(?:a loja|a compra|o pagamento|a transa[çc][ãa]o|eu) )?"
                    r"(?:(?:foi|pedi|solicitei|recebi) )?(?:(?:o|a|um|para|pra) )?",
                    suffix[: event.start()],
                ):
                    continue
            dates.append(match[0])
    return dates


def contradicts(
    text: str, d: Decision, now: datetime, *, reading: AmountReading | None = None
) -> bool:
    # Sem evento e instante de leitura o estado não tem evidência (como em explain).
    if d.event_id and d.as_of and status_conflicts(text, d.status):
        return True
    reading = reading or read_amounts(text)
    if d.amount_cents is not None and any(cents != d.amount_cents for cents in reading.values):
        return True
    if d.occurred_at:
        local = d.occurred_at.astimezone(LOCAL).date()
        for day in _purchase_dates(text):
            if day in ("hoje", "ontem"):
                if local != relative_date("hoje" if day == "hoje" else "ontem", lambda: now):
                    return True
            elif day != local.isoformat():
                return True
    return False


def selection(
    rid: str,
    items: list[Candidate],
    cursor: str | None = None,
    *,
    message: str | None = None,
) -> DiagnosisResponse:
    if message is None:
        # Só há "demais opções" quando restam páginas: sem cursor, a lista já traz todas.
        others = " ou consulte as demais opções" if cursor else ""
        message = f"Confirme a tentativa{others} antes de continuar."
    return DiagnosisResponse(
        request_id=rid,
        outcome=Outcome.NEEDS_SELECTION,
        next_action=Action.SELECT_ATTEMPT,
        candidates=items,
        candidates_has_more=bool(cursor),
        candidates_next_cursor=cursor,
        message=message,
    )


async def diagnose(
    body: DiagnosisRequest,
    token: str,
    java: JavaClient,
    budget: ReadBudget,
    limiter: UserLimiter,
    request_id: str,
    now: datetime,
    sections: tuple[PolicySection, ...] = (),
    on_authorized: Callable[[], None] | None = None,
    on_decision: Callable[[datetime], None] | None = None,
) -> DiagnosisResponse:
    filters = body.filters
    end = now
    start = end - timedelta(days=30)
    if filters:
        start = datetime.combine(filters.local_date, time.min, LOCAL).astimezone(UTC)
        end = datetime.combine(filters.local_date + timedelta(days=1), time.min, LOCAL).astimezone(
            UTC
        )

    async def detail(key: UUID) -> tuple[str, Decision]:
        read = await budget.read(lambda: java.get_my_attempt(token=token, attempt_id=key))
        if read.value.attempt_id != key:
            raise JavaFailure(500)
        return read.subject, read.value

    async def page(cursor: str | None, limit: int) -> Authorized[Page]:
        return await budget.read(
            lambda: java.list_my_attempts(
                token=token, start=start, end=end, cursor=cursor, limit=limit
            )
        )

    first = None
    if body.attempt_id:
        subject, decision = await detail(body.attempt_id)
    else:
        first = await page(body.cursor, 5)
        subject = first.subject
    if not limiter.allow(subject):
        raise JavaFailure(429, limiter.retry_after(subject))
    question = guard_model_input(body.question)
    if on_authorized:
        on_authorized()
    if OUTSIDE.search(question):
        return out_of_scope(request_id)
    if first:
        items: list[Candidate] = []
        current = first
        while True:
            if current.subject != subject:
                raise JavaFailure(500)
            items.extend(
                x
                for x in current.value.items
                if start <= x.occurred_at < end
                and (not filters or x.amount_cents == filters.amount_cents)
            )
            cursor = current.value.cursor
            if not cursor or len(items) >= 5 or budget.used >= 3:
                break
            current = await page(cursor, 5 - len(items))
        if cursor and not items:
            return DiagnosisResponse(
                request_id=request_id,
                outcome=Outcome.INSUFFICIENT_EVIDENCE,
                next_action=Action.NONE,
                candidates_has_more=True,
                candidates_next_cursor=cursor,
                message="Restam páginas. Continue a busca para confirmar a tentativa.",
            )
        if cursor or (items and (len(items) > 1 or not filters or body.cursor or budget.used >= 3)):
            return selection(request_id, items, cursor)
        if not items:
            fact = "Nenhuma tentativa correspondente foi encontrada na consulta."
            return DiagnosisResponse(
                request_id=request_id,
                outcome=Outcome.INSUFFICIENT_EVIDENCE,
                next_action=Action.REVIEW_SUPPORT_DRAFT,
                message=fact,
                as_of=current.value.as_of,
                support_draft=SupportDraft.model_validate(
                    {
                        "reference": request_id,
                        "occurredAt": current.value.as_of,
                        "facts": [fact],
                        "gap": "Não há evidência para confirmar o motivo.",
                        "question": "O atendimento pode verificar a tentativa relatada?",
                    }
                ),
            )
        owner, decision = await detail(items[0].attempt_id)
        if (
            owner != subject
            or decision.amount_cents != items[0].amount_cents
            or decision.occurred_at != items[0].occurred_at
        ):
            raise JavaFailure(500)
    reading = read_amounts(question)
    unreadable = body.attempt_id is not None and reading.unreadable_money
    if unreadable or contradicts(question, decision, now, reading=reading):
        if decision.occurred_at is None or decision.amount_cents is None:
            return DiagnosisResponse(
                request_id=request_id,
                outcome=Outcome.INSUFFICIENT_EVIDENCE,
                next_action=Action.NONE,
                message="Faltam dados para confirmar a tentativa.",
            )
        return selection(
            request_id,
            [
                Candidate.model_validate(
                    {
                        "attemptId": decision.attempt_id,
                        "occurredAt": decision.occurred_at,
                        "amountCents": decision.amount_cents,
                    }
                )
            ],
            message=(
                "Não consegui interpretar o valor informado. Confirme a tentativa."
                if unreadable
                else "Os dados informados divergem do registro. "
                "Confirme a tentativa antes de continuar."
            ),
        )
    if on_decision and decision.occurred_at:
        on_decision(decision.occurred_at)
    reversal = await find_reversal(decision, subject, token, java, budget)
    open_confirmation = await find_open_confirmation(decision, subject, token, java, budget, now)
    result = explain(decision, request_id, now, reversal, open_confirmation)
    cite_category_rule(result, decision, sections)
    return result


BALANCE_GUIDE = (
    "Só explico o saldo do seu próprio benefício, que aparece em Minha carteira. "
    "Se ele mudou, pergunte: por que meu saldo mudou?"
)


def out_of_scope(
    request_id: str, message: str = "Posso ajudar a entender uma tentativa de compra."
) -> DiagnosisResponse:
    return DiagnosisResponse(
        request_id=request_id,
        outcome=Outcome.OUT_OF_SCOPE,
        next_action=Action.NONE,
        message=message,
    )
