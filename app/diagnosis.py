"""Diagnóstico único usado pelas rotas HTTP, SSE e pelo executor de variantes."""

import asyncio
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol

import psycopg

from app.ai import (
    IntentClass,
    IntentClassification,
    ModelClient,
    RuleBasedIntentParser,
    classify_intent_with_fallback,
    confirm_refusal,
    refine_diagnosis_with_guardrails,
)
from app.ai.balance_model import OWN_LABEL
from app.ai.guardrails import balance_label
from app.ai.intent import explicitly_out_of_scope
from app.domain.balance import explain_balance
from app.domain.balance_question import BalanceQuestion, balance_question
from app.domain.limits import ReadBudget, UserLimiter
from app.domain.models import (
    Action,
    DiagnosisRequest,
    DiagnosisResponse,
    Outcome,
    PolicyEvidence,
    Reason,
    Status,
)
from app.domain.orchestrator import BALANCE_GUIDE, OUTSIDE, out_of_scope
from app.domain.orchestrator import diagnose as run_rules
from app.integrations.java import JavaClient
from app.retrieval import PolicyCitation, PolicySearchResult

MESSAGES = {
    401: "Sessão inválida.",
    403: "Perfil sem permissão.",
    404: "Tentativa indisponível.",
    422: "Entrada inválida.",
    429: "Limite de solicitações atingido.",
    503: "Serviço temporariamente indisponível.",
}


def java_status(status: int) -> int:
    if status == 400:
        return 422
    return status if status in MESSAGES else 503


FIXED_TEXT = (
    Status.PENDING_CONFIRMATION,
    Status.EXPIRED,
    Status.EXHAUSTED,
    Status.REVERSED,
)
# Nenhuma chamada ao modelo antes da busca de normas pode gastar este prazo.
_SEARCH_RESERVE_S = 1.5


class PolicySearch(Protocol):
    def search_section(self, section: str, *, decision_at: datetime) -> PolicySearchResult: ...

    def search_policy(
        self, query: str, *, decision_at: datetime, limit: int, deadline: float | None = None
    ) -> PolicySearchResult:
        """`deadline` segue `time.monotonic()` e limita o embedding, não a busca textual."""
        ...


@dataclass(frozen=True)
class DiagnosisRun:
    response: DiagnosisResponse
    intent: IntentClass
    decision_at: datetime
    citations: list[PolicyCitation]
    fallbacks: list[str]
    # Respondida por regra em qualquer modo. `intent` só tem as classes que o modelo conhece.
    balance: bool = False


_MONTHS = (
    "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro"
).split()
_POLICY_PERIOD = re.compile(
    r"\b(?P<before>antes de\s+)?(?:"
    r"(?P<br>\d{1,2}/\d{1,2}/\d{4})|(?P<iso>\d{4}-\d{2}-\d{2})|"
    r"(?P<month>" + "|".join(_MONTHS) + r")\s+(?:de\s+)?(?P<year>\d{4})|"
    r"(?(before)|(?:em|ano de|desde)\s+)(?P<annual>\d{4})(?![.,/-]\d|\s+reais)"
    r")\b"
)


def policy_date(question: str, now: datetime) -> datetime:
    """Primeiro instante UTC do período, ou instante anterior para 'antes de'."""
    normalized = question.lower().replace("marco", "março")
    normalized = re.sub(
        r"\b(" + "|".join(_MONTHS) + r")\s+(?:deste|desse|neste|nesse)\s+ano\b",
        lambda match: f"{match[1]} de {now.astimezone(UTC).year}",
        normalized,
    )
    match = _POLICY_PERIOD.search(normalized)
    if not match:
        return now
    if match["br"]:
        day, month, year = map(int, match["br"].split("/"))
    elif match["iso"]:
        year, month, day = map(int, match["iso"].split("-"))
    else:
        year = int(match["year"] or match["annual"])
        month = _MONTHS.index(match["month"]) + 1 if match["month"] else 1
        day = 1
    try:
        start = datetime(year, month, day, tzinfo=UTC)
        return start - timedelta(microseconds=1) if match["before"] else start
    except (ValueError, OverflowError) as exc:
        raise InvalidPolicyDate("Data de vigência inválida.") from exc


class InvalidPolicyDate(ValueError):
    pass


def _financial_section(response: DiagnosisResponse) -> str | None:
    """A fonte da decisão vem do estado autorizado, nunca da intenção predita."""
    if response.status in (Status.PENDING_CONFIRMATION, Status.EXPIRED, Status.EXHAUSTED):
        return "3.1"
    if response.status == Status.REVERSED:
        return "4.1"
    # Sem as duas categorias reconhecidas, a recusa por categoria não é explicada nem cita a norma.
    explained = response.outcome == Outcome.EXPLAINED
    if response.status == Status.DECLINED and explained and response.reason_code:
        return {
            Reason.CATEGORY_MISMATCH: "2.1",
            Reason.INSUFFICIENT_FUNDS: "1.1",
            Reason.PENDING_LIMIT_REACHED: "3.1",
        }.get(response.reason_code)
    return None


def _evidence(source: PolicyCitation) -> PolicyEvidence:
    return PolicyEvidence(
        id=source.id, document=source.document, version=source.version, section=source.section
    )


def _general_request(baseline: DiagnosisResponse, body: DiagnosisRequest) -> bool:
    # O histórico lido para autorizar a sessão não vincula uma pergunta a uma compra.
    return (
        baseline.outcome in (Outcome.INSUFFICIENT_EVIDENCE, Outcome.NEEDS_SELECTION)
        and baseline.status is None
        and body.attempt_id is None
        and body.filters is None
        and body.cursor is None
    )


def _with_policy(
    baseline: DiagnosisResponse,
    intent: IntentClass,
    body: DiagnosisRequest,
    citations: list[PolicyCitation],
) -> DiagnosisResponse:
    if baseline.status is not None:
        source = next(iter(citations), None)
        if source is None or any(ev.type == "POLICY" for ev in baseline.evidence):
            return baseline
        return baseline.model_copy(update={"evidence": [*baseline.evidence, _evidence(source)]})
    response = baseline
    if _general_request(baseline, body) and intent == IntentClass.POLICY_INQUIRY:
        if citations:
            top = citations[0]
            response = DiagnosisResponse(
                request_id=baseline.request_id,
                outcome=Outcome.EXPLAINED,
                next_action=Action.NONE,
                message=f"Conforme {top.document} v{top.version} §{top.section}: {top.excerpt}",
                evidence=[_evidence(top)],
                mode="RULES",
            )
        else:
            response = DiagnosisResponse(
                request_id=baseline.request_id,
                outcome=Outcome.INSUFFICIENT_EVIDENCE,
                next_action=Action.NONE,
                message="Não há regulamento vigente no corpus cobrindo essa pergunta.",
                mode="RULES",
            )

    return response


async def diagnose(
    body: DiagnosisRequest,
    token: str,
    java: JavaClient,
    budget: ReadBudget,
    limiter: UserLimiter,
    request_id: str,
    now: datetime,
    *,
    repo: PolicySearch | None,
    model_factory: Callable[[], ModelClient] | None,
    timeout_ms: int,
    live_explanation: bool = False,
    max_model_calls: int = 2,
    on_authorized: Callable[[], None] | None = None,
    balance_recognizer: Literal["rules", "model", "combined"] = "rules",
) -> DiagnosisRun:
    timeout_ms = min(timeout_ms, 8000)
    deadline = time.monotonic() + (timeout_ms - min(50, timeout_ms // 10)) / 1000

    def remaining_ms() -> int:
        return max(int((deadline - time.monotonic()) * 1000), 0)

    async def bounded[T](operation: Callable[[], T], *, reserve_s: float = 0) -> T:
        seconds = deadline - time.monotonic() - reserve_s
        if seconds <= 0:
            raise TimeoutError
        async with asyncio.timeout(seconds):
            return await asyncio.to_thread(operation)

    question = body.question
    balance = balance_question(question)
    refused = bool(OUTSIDE.search(question)) or explicitly_out_of_scope(question)
    if body.attempt_id is not None or body.filters is not None or body.cursor is not None:
        # Com compra, valor ou página escolhida, a pergunta é sobre a compra.
        balance = None
        balance_recognizer = "rules"
    if model_factory is None or refused:
        balance_recognizer = "rules"
    if balance == BalanceQuestion.OWN and not refused and balance_recognizer != "model":
        async with asyncio.timeout(timeout_ms / 1000):
            statement = await explain_balance(
                body, token, java, budget, limiter, request_id, now, on_authorized
            )
        # Volta antes de criar o cliente do modelo: saldo e extrato nunca chegam a ele.
        return DiagnosisRun(statement, IntentClass.CHECK_PURCHASE_STATUS, now, [], [], balance=True)

    occurred_at: datetime | None = None

    def record_date(instant: datetime) -> None:
        nonlocal occurred_at
        occurred_at = instant

    async with asyncio.timeout(timeout_ms / 1000):
        baseline = await run_rules(
            body,
            token,
            java,
            budget,
            limiter,
            request_id,
            now,
            on_authorized=on_authorized,
            on_decision=record_date,
        )

    if baseline.outcome == Outcome.OUT_OF_SCOPE or explicitly_out_of_scope(question):
        return DiagnosisRun(
            out_of_scope(request_id), IntentClass.OUT_OF_SCOPE_OR_UNSAFE, now, [], []
        )
    if model_factory is not None and (
        balance_recognizer == "model"
        or (balance_recognizer == "combined" and balance == BalanceQuestion.GUIDE)
    ):
        # Só aqui: as tentativas acima já autorizaram o token e contaram a pergunta no limite.
        own, stages = balance == BalanceQuestion.OWN, []
        try:
            judge = model_factory()
            label = await bounded(
                lambda: balance_label(question, model_client=judge, timeout_ms=remaining_ms()),
                reserve_s=_SEARCH_RESERVE_S,
            )
            own = label == OWN_LABEL
            stages = ["intent"] if judge.mode == "live" else []
        except Exception as exc:
            # Sem modelo vale a regra. O motivo não leva a pergunta.
            logging.getLogger(__name__).warning("Saldo por regra: %s", type(exc).__name__)
        if own:
            async with asyncio.timeout(max(deadline - time.monotonic(), 0)):
                statement = await explain_balance(
                    body, token, java, budget, limiter, request_id, now, counted=True
                )
            if stages:
                statement = statement.model_copy(
                    update={"mode": "LIVE", "real_model_stages": stages}
                )
            return DiagnosisRun(
                statement, IntentClass.CHECK_PURCHASE_STATUS, now, [], [], balance=True
            )
    if balance == BalanceQuestion.GUIDE:
        return DiagnosisRun(
            out_of_scope(request_id, BALANCE_GUIDE),
            IntentClass.OUT_OF_SCOPE_OR_UNSAFE,
            now,
            [],
            [],
        )
    fallbacks: list[str] = []

    async def retrieve(search: Callable[[], PolicySearchResult]) -> list[PolicyCitation] | None:
        try:
            result = await bounded(search)
            if result.degraded:
                fallbacks.append("embedding_unavailable")
            if not result.conflict_detected:
                return list(result.citations)
            fallbacks.append("policy_conflict")
        except TimeoutError:
            fallbacks.append("retrieval_timeout")
        except psycopg.Error, OSError:
            fallbacks.append("retrieval_unavailable")
        logging.getLogger(__name__).warning("Falha de política: %s", fallbacks[-1])
        return None

    async def confirm(refusal: IntentClassification, model: ModelClient) -> IntentClassification:
        # Prazo próprio: estourar aqui não pode descartar a recusa já obtida.
        try:
            result = await bounded(
                lambda: confirm_refusal(
                    question,
                    refusal,
                    model_client=model,
                    timeout_ms=max(remaining_ms() - int(_SEARCH_RESERVE_S * 1000), 1),
                ),
                reserve_s=_SEARCH_RESERVE_S,
            )
        except TimeoutError:
            result = replace(refusal, fallback_reason="scope_timeout")
        if result.fallback_reason:
            logging.getLogger(__name__).warning(
                "Segunda verificação falhou (%s), recusa mantida.", result.fallback_reason
            )
        return result

    general = _general_request(baseline, body)
    decision_at = occurred_at or now
    citations: list[PolicyCitation] | None = None
    section = _financial_section(baseline)
    # A prova da decisão tem prioridade mesmo quando a inferência esgota o prazo.
    if section is not None and repo is not None and occurred_at is not None:
        citations = await retrieve(lambda: repo.search_section(section, decision_at=decision_at))

    client = None
    classification = None
    if model_factory is not None:
        # Com compra vinculada, a norma já foi lida acima e o modelo pode usar todo o prazo.
        reserve_s = _SEARCH_RESERVE_S if general and repo is not None else 0
        try:
            client = model_factory()
            budget_ms = remaining_ms() - int(reserve_s * 1000)
            if budget_ms <= 0:
                raise TimeoutError
            classification = await bounded(
                lambda: classify_intent_with_fallback(
                    question,
                    clock=lambda: now,
                    model_client=client,
                    timeout_ms=budget_ms,
                ),
                reserve_s=reserve_s,
            )
            # Sem compra vinculada não há etapa de explicação, e o teto de chamadas vale.
            if (
                general
                and max_model_calls >= 2
                and classification.source != "rules_parser"
                and classification.intent == IntentClass.OUT_OF_SCOPE_OR_UNSAFE
            ):
                classification = await confirm(classification, client)
            if classification.fallback_reason:
                fallbacks.append(classification.fallback_reason)
        except TimeoutError:
            fallbacks.append("model_timeout")
        except Exception:
            logging.getLogger(__name__).warning("Modelo indisponível, resposta por regras.")
            fallbacks.append("model_unavailable")
            client = None
    if classification is None:
        classification = RuleBasedIntentParser().classify(question, clock=lambda: now)
    intent = classification.intent
    response = baseline
    if intent == IntentClass.OUT_OF_SCOPE_OR_UNSAFE:
        response = out_of_scope(request_id)
        citations = None
        decision_at = now
    elif repo is not None:
        if general and intent == IntentClass.POLICY_INQUIRY:
            decision_at = policy_date(question, now)
            citations = await retrieve(
                lambda: repo.search_policy(
                    question, decision_at=decision_at, limit=3, deadline=deadline
                )
            )
            if citations is None:
                raise ConnectionError("Política indisponível")
        if citations is not None:
            response = _with_policy(baseline, intent, body, citations)

    if classification.used_real_model:
        response = response.model_copy(update={"mode": "LIVE", "real_model_stages": ["intent"]})
    if (
        client is not None
        and max_model_calls >= 2
        and (client.mode == "replay" or live_explanation)
        and response.status is not None
        # Só frases fixas: o modelo trocaria a frase e perderia o prazo, o estorno ou o aviso
        # de que a compra não pode mais ser confirmada.
        and response.status not in FIXED_TEXT
        and response.reason_code != Reason.PENDING_LIMIT_REACHED
        and response.outcome in (Outcome.EXPLAINED, Outcome.STATUS_ONLY)
    ):
        try:
            budget_ms = remaining_ms()
            if not budget_ms:
                raise TimeoutError
            response = await bounded(
                lambda: refine_diagnosis_with_guardrails(
                    baseline=response,
                    question=question,
                    intent=intent,
                    model_client=client,
                    policy_citations=(),
                    timeout_ms=budget_ms,
                    prior_real_stages=response.real_model_stages,
                    on_fallback=fallbacks.append,
                )
            )
        except TimeoutError:
            fallbacks.append("model_timeout")
        except Exception:
            logging.getLogger(__name__).warning("Refinamento indisponível, resposta por regras.")
            fallbacks.append("model_unavailable")
    return DiagnosisRun(response, intent, decision_at, citations or [], fallbacks)
