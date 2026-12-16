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
from app.domain.rules import Decision, PolicySection, cite_category_rule, explain
from app.integrations.java import Authorized, JavaClient, Page

OUTSIDE = re.compile(
    r"\b(?:pix|transfira|transferir|pague|cancele|estorne|"
    r"receita|futebol|previsão do tempo|clima|piada|investir)\b",
    re.I,
)
MONEY = re.compile(
    r"(?:R\$\s*|\b(?=\d[\d.,]*\s*reais\b)|(?<=compra de )|(?<=tentativa de ))"
    r"(\d+(?:\.\d{3})*)(?:,(\d{1,2}))?(?![\d.,]\d|\d)",
    re.I,
)
PURCHASE = re.compile(
    r"\b(?:compra|tentativa|pagamento|transação|recusa|paguei|passei|passar|cobraram|gastei)"
    r"\s*(?:(?:de|dos|no valor de|foi de|era de)\s*)?$",
    re.I,
)
BALANCE = re.compile(
    r"\b(?:saldo|tinha|tenho|sobraram|disponível|disponivel|crédito|credito|limite)"
    r"\s*(?:(?:de|era|é|atual|agora|ainda|só|mais|apenas)\s*)*[:=]?\s*$",
    re.I,
)


# Datas de eventos posteriores não identificam o instante da compra (D9).
_DATE = re.compile(r"\b(hoje|ontem|\d{4}-\d{2}-\d{2})\b", re.I)
_EVENT = re.compile(
    r"\b(?P<purchase>compras?|comprei|comprou|compramos|tentativa|transa[çc][ãa]o|pagamento|paguei|passei|"
    r"passou|tentei|gastei|recus\w*|negad[ao])\b"
    r"|\b(?:cancel\w*|estorn\w*|devol\w*|reembols\w*|solicitei|pedi|saldo|cr[eé]dito)\b",
    re.I,
)


def _purchase_dates(text: str) -> list[str]:
    """Vincula cada data ao evento anterior da oração ou ao seguinte se vier no início."""
    dates: list[str] = []
    for clause in re.split(r"[;!?]|\.(?!\d)|\b(?:mas|porém|e)\b", text.lower()):
        events = list(_EVENT.finditer(clause))
        for match in _DATE.finditer(clause):
            previous = [event for event in events if event.end() <= match.start()]
            event = previous[-1] if previous else next(iter(events), None)
            if event is None:
                # Preserva a checagem de datas explícitas mesmo sem verbo de compra.
                if match[0] != "ontem":
                    dates.append(match[0])
                continue
            # Em uma oração relativa com data antecipada, o próximo verbo rege a data.
            following = events[len(previous) :]
            if (
                following
                and not following[0]["purchase"]
                and re.search(r"\b(?:que|q)\s*$", clause[: match.start()])
            ):
                continue
            if not previous and len(events) > 1 and not events[1]["purchase"]:
                # Data inicial seguida de sujeito e verbo de estorno na voz passiva.
                if re.match(r"\s+(?:foi|era|estava)\s+", clause[event.end() :]):
                    continue
            if not event["purchase"]:
                continue
            # Em "cancelou a compra ontem" a data modifica o cancelamento.
            # "cancelou a compra de ontem" identifica a compra.
            if (
                len(previous) > 1
                and not previous[-2]["purchase"]
                and event[0] in ("compra", "tentativa", "pagamento", "transação", "transacao")
                and not clause[event.end() : match.start()].strip()
            ):
                continue
            dates.append(match[0])
    return dates


def contradicts(text: str, d: Decision, now: datetime) -> bool:
    amounts = list(MONEY.finditer(text))
    for match in amounts:
        before, after = text[: match.start()], text[match.end() :]
        if BALANCE.search(before) or re.match(
            r"\s*(?:reais\s*)?(?:de\s+)?(?:saldo|disponíveis|disponiveis|na carteira)\b",
            after,
            re.I,
        ):
            continue
        if (
            len(amounts) > 1
            and not PURCHASE.search(before)
            and not re.match(
                r"\s*(?:reais\s*)?(?:da compra|da tentativa|não pass|nao pass|foram recus)",
                after,
                re.I,
            )
        ):
            continue
        cents = int(match[1].replace(".", "")) * 100 + int((match[2] or "").ljust(2, "0"))
        if d.amount_cents is not None and cents != d.amount_cents:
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


def selection(rid: str, items: list[Candidate], cursor: str | None = None) -> DiagnosisResponse:
    return DiagnosisResponse(
        request_id=rid,
        outcome=Outcome.NEEDS_SELECTION,
        next_action=Action.SELECT_ATTEMPT,
        candidates=items,
        candidates_has_more=bool(cursor),
        candidates_next_cursor=cursor,
        message="Confirme a tentativa ou consulte as demais opções antes de continuar.",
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
        return DiagnosisResponse(
            request_id=request_id,
            outcome=Outcome.OUT_OF_SCOPE,
            next_action=Action.NONE,
            message="Posso ajudar a entender uma tentativa de compra.",
        )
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
    if contradicts(question, decision, now):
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
        )
    if on_decision and decision.occurred_at:
        on_decision(decision.occurred_at)
    result = explain(decision, request_id)
    cite_category_rule(result, decision, sections)
    return result
