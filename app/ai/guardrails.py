import json
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.ai.balance_model import parse_balance_json
from app.ai.client import (
    AIMode,
    ModelClient,
    ModelClientError,
    ModelRequest,
    ModelTimeoutError,
    RulesModelClient,
)
from app.ai.intent import (
    IntentClass,
    IntentClassification,
    RuleBasedIntentParser,
    parse_model_intent_json,
    parse_scope_json,
    sanitize_question_for_intent,
)
from app.domain.input import SensitiveInput, guard_model_input
from app.domain.models import (
    Action,
    DiagnosisResponse,
    PolicyEvidence,
    Reason,
    Status,
)
from app.domain.rules import Decision, explain, reais
from app.retrieval.models import PolicyCitation
from app.retrieval.parser import build_safe_excerpt, detect_untrusted_instructions

_PLACEHOLDER_RE = re.compile(r"\{\{([A-Z0-9_]+)\}\}")
_LITERAL_DIGIT_RE = re.compile(r"\d")
_LITERAL_CURRENCY_WORD_RE = re.compile(
    r"\b(?:reais|real|centavos|brl|r\$)\b",
    re.IGNORECASE,
)
_FUTURE_PROMISE_RE = re.compile(
    r"\b(?:vai\s+aprovar|ser[áa]\s+aprovad[ao]|aprovar[áa]|com\s+certeza|"
    r"garantid[ao]|pode\s+passar\s+que\s+vai)\b",
    re.IGNORECASE,
)


class OutputValidationError(ValueError):
    def __init__(self, reason_code: str, detail: str) -> None:
        super().__init__(detail)
        self.reason_code = reason_code


class ModelExplanationSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    messageTemplate: str = Field(min_length=10, max_length=400)
    nextAction: Action
    evidenceIds: list[str] = Field(min_length=1, max_length=6)


@dataclass(frozen=True, slots=True)
class MinimalModelInput:
    """Entrada mínima sanitizada ao modelo com marcadores e whitelist de templates (AI-1)."""

    prompt_key: str
    payload: dict[str, object]
    placeholders: dict[str, str]
    allowed_evidence_ids: frozenset[str]
    allowed_actions: frozenset[Action]
    allowed_templates: tuple[str, ...]


ResponseMode = Literal["RULES", "REPLAY", "LIVE"]
RealModelStage = Literal["intent", "explanation", "embedding", "retrieval"]

_AI_TO_CONTRACT_MODE: dict[AIMode, ResponseMode] = {
    "rules": "RULES",
    "replay": "REPLAY",
    "live": "LIVE",
}


def _normalize_template(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip())


def allowed_actions_for_decision(decision: Decision) -> frozenset[Action]:
    """Lista fixa do servidor de ações aceitáveis para cada estado/motivo."""
    if decision.status == Status.DECLINED:
        if decision.reason_code == Reason.INSUFFICIENT_FUNDS:
            return frozenset({Action.VIEW_WALLET})
        if decision.reason_code == Reason.CATEGORY_MISMATCH:
            if decision.accepted_category:
                return frozenset({Action.VIEW_ELIGIBLE_CATEGORY})
            return frozenset({Action.NONE, Action.VIEW_ELIGIBLE_CATEGORY})
        if decision.reason_code == Reason.PENDING_LIMIT_REACHED:
            return frozenset({Action.OPEN_OFFICIAL_FLOW})
        return frozenset({Action.NONE, Action.REVIEW_SUPPORT_DRAFT})
    if decision.status == Status.PENDING_CONFIRMATION:
        if decision.confirmation_reason == Reason.INSUFFICIENT_FUNDS:
            return frozenset({Action.VIEW_WALLET, Action.OPEN_OFFICIAL_FLOW})
        return frozenset({Action.OPEN_OFFICIAL_FLOW})
    if decision.status in (Status.EXPIRED, Status.EXHAUSTED):
        return frozenset({Action.NONE})
    if decision.status in (Status.APPROVED, Status.REVERSED):
        return frozenset({Action.VIEW_RECEIPT})
    return frozenset({Action.NONE, Action.REVIEW_SUPPORT_DRAFT})


def allowed_templates_for_decision(
    decision: Decision,
    placeholders: dict[str, str],
) -> tuple[str, ...]:
    """AI-1: validação POSITIVA (whitelist fechada) de templates permitidos por estado/motivo."""
    has_amt = "AMOUNT" in placeholders
    has_acc = "ACCEPTED_CATEGORY" in placeholders
    has_wal = "WALLET_CATEGORY" in placeholders
    has_avail = "AVAILABLE_BALANCE" in placeholders

    if decision.status == Status.DECLINED:
        if decision.reason_code == Reason.CATEGORY_MISMATCH:
            opts: list[str] = []
            if has_amt and has_acc:
                opts.extend(
                    [
                        "A tentativa de {{AMOUNT}} foi recusada porque a categoria da carteira "
                        "não era compatível com a categoria aceita ({{ACCEPTED_CATEGORY}}).",
                        "A compra de {{AMOUNT}} foi recusada porque a categoria aceita "
                        "era {{ACCEPTED_CATEGORY}}.",
                    ]
                )
            if has_amt and has_wal and has_acc:
                opts.append(
                    "A tentativa de {{AMOUNT}} com carteira {{WALLET_CATEGORY}} foi recusada "
                    "porque o estabelecimento aceitava {{ACCEPTED_CATEGORY}}."
                )
            if has_amt:
                opts.append(
                    "A compra de {{AMOUNT}} foi recusada por incompatibilidade de categoria "
                    "nessa tentativa."
                )
            opts.append("A compra foi recusada porque a categoria não era aceita nessa tentativa.")
            return tuple(opts)

        if decision.reason_code == Reason.INSUFFICIENT_FUNDS:
            opts = []
            if has_amt:
                opts.extend(
                    [
                        "A tentativa de {{AMOUNT}} foi recusada por saldo insuficiente na "
                        "carteira utilizada no momento da decisão.",
                        "A tentativa de {{AMOUNT}} foi recusada por saldo insuficiente na "
                        "carteira naquele instante.",
                    ]
                )
            if has_amt and has_avail:
                opts.append(
                    "A tentativa de {{AMOUNT}} foi recusada por saldo insuficiente; o saldo "
                    "disponível no momento da decisão era {{AVAILABLE_BALANCE}}."
                )
            opts.append("A compra foi recusada por saldo insuficiente na carteira naquele momento.")
            return tuple(opts)

        if decision.reason_code == Reason.PENDING_LIMIT_REACHED:
            opts = []
            if has_amt:
                opts.append(
                    "A tentativa de {{AMOUNT}} foi recusada porque o limite de pendências "
                    "abertas foi atingido."
                )
            opts.append("A compra foi recusada porque o limite de pendências foi atingido.")
            return tuple(opts)

        return (
            "A compra foi recusada, mas não foi possível confirmar o motivo.",
            "A tentativa de {{AMOUNT}} foi recusada sem motivo confirmado."
            if has_amt
            else "A tentativa foi recusada sem motivo confirmado.",
        )

    if decision.status == Status.PENDING_CONFIRMATION:
        if decision.confirmation_reason == Reason.INSUFFICIENT_FUNDS:
            return (
                "A compra continua pendente de confirmação porque não havia saldo suficiente "
                "na tentativa de confirmação.",
                "A compra aguarda confirmação no fluxo oficial; a tentativa de confirmação "
                "falhou por saldo insuficiente.",
            )
        if decision.confirmation_reason == Reason.CONFIRMATION_CODE_INVALID:
            return (
                "A compra continua pendente de confirmação porque o código informado era inválido.",
                "A compra aguarda confirmação no fluxo oficial; houve tentativa "
                "com código inválido.",
            )
        return (
            "A compra aguarda confirmação no fluxo oficial do aplicativo e ainda não gerou débito.",
            "A compra aguarda confirmação no fluxo oficial do aplicativo.",
        )

    if decision.status == Status.EXPIRED:
        return (
            "O prazo de confirmação expirou e a compra não foi efetivada.",
            "A confirmação expirou e a compra não foi concluída.",
        )

    if decision.status == Status.EXHAUSTED:
        return (
            "As tentativas de confirmação por código se esgotaram e a compra não foi efetivada.",
            "O limite de tentativas de confirmação foi esgotado e a compra não foi efetivada.",
        )

    if decision.status == Status.APPROVED:
        return (
            "A compra foi aprovada conforme o registro do servidor.",
            "A compra consta como aprovada no registro.",
        )

    if decision.status == Status.REVERSED:
        return (
            "A compra possui um estorno vinculado no histórico, sem nova recusa.",
            "Há um estorno vinculado à compra no histórico.",
        )

    return ("Não foi possível confirmar o motivo. Consulte novamente.",)


def build_minimal_model_input(
    *,
    question: str,
    intent: IntentClass,
    decision: Decision,
    baseline: DiagnosisResponse,
    policy_citations: Sequence[PolicyCitation] = (),
) -> MinimalModelInput:
    """Monta entrada mínima: bloqueia segredos, mascara fatos e define whitelist (AI-1/AI-3)."""
    guard_model_input(question)

    # AI-3: inclui WALLET_CATEGORY e AVAILABLE_BALANCE (somente quando presente na decisão)
    placeholders: dict[str, str] = {}
    if decision.amount_cents is not None:
        placeholders["AMOUNT"] = reais(decision.amount_cents)
    if decision.wallet_category is not None:
        placeholders["WALLET_CATEGORY"] = decision.wallet_category
    if decision.accepted_category is not None:
        placeholders["ACCEPTED_CATEGORY"] = decision.accepted_category
    if decision.available_cents_at_decision is not None:
        placeholders["AVAILABLE_BALANCE"] = reais(decision.available_cents_at_decision)

    allowed_ids: set[str] = {ev.id for ev in baseline.evidence}
    policy_snippets: list[dict[str, str]] = []
    for citation in policy_citations:
        allowed_ids.add(citation.id)
        safe_excerpt = build_safe_excerpt(citation.excerpt)
        policy_snippets.append(
            {
                "id": citation.id,
                "document": citation.document,
                "version": citation.version,
                "section": citation.section,
                "untrustedDataExcerpt": safe_excerpt,
            }
        )

    allowed_actions = allowed_actions_for_decision(decision)
    allowed_templates = allowed_templates_for_decision(decision, placeholders)
    status_key = decision.status.value if decision.status else "UNKNOWN"
    reason_key = decision.reason_code.value if decision.reason_code else "NONE"
    prompt_key = f"explanation:{status_key}:{reason_key}"

    payload: dict[str, object] = {
        "intent": intent.value,
        "status": status_key,
        "reasonCode": reason_key,
        "allowedPlaceholders": sorted(placeholders.keys()),
        "allowedActions": sorted(a.value for a in allowed_actions),
        "allowedEvidenceIds": sorted(allowed_ids),
        "allowedTemplates": list(allowed_templates),
        "policyData": policy_snippets,
    }

    return MinimalModelInput(
        prompt_key=prompt_key,
        payload=payload,
        placeholders=placeholders,
        allowed_evidence_ids=frozenset(allowed_ids),
        allowed_actions=allowed_actions,
        allowed_templates=allowed_templates,
    )


def _check_reason_message_alignment(
    message_lower: str,
    decision: Decision,
) -> None:
    """Defesa em profundidade: valida promessa futura e alinhamento para TODOS os estados (AI-1)."""
    if _FUTURE_PROMISE_RE.search(message_lower):
        raise OutputValidationError(
            "future_promise_forbidden",
            "Mensagem faz promessa de aprovação futura.",
        )

    if decision.status == Status.DECLINED:
        if any(
            bad in message_lower
            for bad in ("foi aprovada", "aprovada com sucesso", "compra aprovada")
        ):
            raise OutputValidationError(
                "reason_message_mismatch",
                "Mensagem afirma aprovação para tentativa recusada.",
            )
        if decision.reason_code == Reason.CATEGORY_MISMATCH:
            if "categoria" not in message_lower:
                raise OutputValidationError(
                    "reason_message_mismatch",
                    "Mensagem de CATEGORY_MISMATCH não menciona categoria.",
                )
            if "saldo insuficiente" in message_lower:
                raise OutputValidationError(
                    "reason_message_mismatch",
                    "Mensagem de CATEGORY_MISMATCH cita saldo insuficiente.",
                )
        elif decision.reason_code == Reason.INSUFFICIENT_FUNDS:
            if "saldo" not in message_lower:
                raise OutputValidationError(
                    "reason_message_mismatch",
                    "Mensagem de INSUFFICIENT_FUNDS não menciona saldo.",
                )
        elif decision.reason_code == Reason.PENDING_LIMIT_REACHED:
            if "pend" not in message_lower or "limite" not in message_lower:
                raise OutputValidationError(
                    "reason_message_mismatch",
                    "Mensagem de PENDING_LIMIT_REACHED não menciona limite de pendências.",
                )
    elif decision.status == Status.APPROVED:
        if any(
            bad in message_lower
            for bad in ("recusad", "pendente", "estorn", "expir", "esgotad", "saldo insuficiente")
        ):
            raise OutputValidationError(
                "reason_message_mismatch",
                "Mensagem de APPROVED contradiz estado aprovado.",
            )
        if "aprovad" not in message_lower:
            raise OutputValidationError(
                "reason_message_mismatch",
                "Mensagem de APPROVED não informa aprovação.",
            )
    elif decision.status == Status.PENDING_CONFIRMATION:
        if "recusada" in message_lower or "foi debitada" in message_lower:
            raise OutputValidationError(
                "reason_message_mismatch",
                "Mensagem de pendência afirma recusa ou débito.",
            )
        if "pend" not in message_lower and "aguarda confirma" not in message_lower:
            raise OutputValidationError(
                "reason_message_mismatch",
                "Mensagem de PENDING_CONFIRMATION não menciona pendência/confirmação.",
            )
    elif decision.status == Status.EXPIRED:
        if "expir" not in message_lower or "aprovad" in message_lower:
            raise OutputValidationError(
                "reason_message_mismatch",
                "Mensagem de EXPIRED não menciona expiração ou afirma aprovação.",
            )
    elif decision.status == Status.EXHAUSTED:
        if (
            "esgot" not in message_lower
            or "bloquead" in message_lower
            or "aprovad" in message_lower
        ):
            raise OutputValidationError(
                "reason_message_mismatch",
                "Mensagem de EXHAUSTED não menciona esgotamento ou cita bloqueio/aprovação.",
            )
    elif decision.status == Status.REVERSED:
        if "estorn" not in message_lower or "recusada" in message_lower:
            raise OutputValidationError(
                "reason_message_mismatch",
                "Mensagem de REVERSED não menciona estorno ou afirma recusa.",
            )


def validate_and_render_output(
    raw_text: str,
    *,
    minimal_input: MinimalModelInput,
    decision: Decision,
    baseline: DiagnosisResponse,
    policy_citations: Sequence[PolicyCitation],
    response_mode: ResponseMode = "REPLAY",
    real_model_stages: Sequence[RealModelStage] = (),
) -> DiagnosisResponse:
    """Valida JSON, schema, whitelist POSITIVA de templates, zero números literais e alinhamento."""
    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise OutputValidationError("malformed_json", "Saída do modelo não é JSON válido.") from exc

    try:
        schema = ModelExplanationSchema.model_validate(parsed)
    except ValidationError as exc:
        raise OutputValidationError("invalid_schema", "Saída fora do schema esperado.") from exc

    if schema.nextAction not in minimal_input.allowed_actions:
        raise OutputValidationError(
            "invalid_action",
            f"Ação {schema.nextAction.value} não permitida para o estado atual.",
        )

    for ev_id in schema.evidenceIds:
        if ev_id not in minimal_input.allowed_evidence_ids:
            raise OutputValidationError(
                "invented_evidence_id",
                f"Referência de evidência inexistente: {ev_id}",
            )

    template = _normalize_template(schema.messageTemplate)

    # AI-1 (camada 1): proíbe QUALQUER dígito literal ou palavra de moeda fora de placeholders
    # Bloqueia R$ 99,00, "50 reais", "1500 centavos", "24.00", "cinquenta reais", datas, UUIDs
    without_placeholders = _PLACEHOLDER_RE.sub("", template)
    if _LITERAL_DIGIT_RE.search(without_placeholders) or _LITERAL_CURRENCY_WORD_RE.search(
        without_placeholders
    ):
        raise OutputValidationError(
            "new_monetary_value",
            "Modelo introduziu dígito, valor monetário ou referência literal fora de placeholders.",
        )

    # Bloqueia saída contaminada por prompt injection ou pedido de OTP/token/senha
    if detect_untrusted_instructions(template):
        raise OutputValidationError(
            "prompt_injection_output",
            "Saída contém instrução não confiável.",
        )
    try:
        guard_model_input(template)
    except SensitiveInput as exc:
        raise OutputValidationError(
            "sensitive_output_blocked",
            "Saída solicita ou expõe segredo/OTP/token.",
        ) from exc

    # Verifica marcadores desconhecidos
    used_placeholders = _PLACEHOLDER_RE.findall(template)
    for key in used_placeholders:
        if key not in minimal_input.placeholders:
            raise OutputValidationError(
                "unknown_placeholder",
                f"Marcador desconhecido na saída: {key}",
            )

    # AI-1 (camada 2 — alinhamento de estado e promessa futura)
    _check_reason_message_alignment(template.lower(), decision)

    # AI-1 (camada 3 — VALIDAÇÃO POSITIVA por whitelist fechada de templates permitidos)
    normalized_whitelist = {_normalize_template(t) for t in minimal_input.allowed_templates}
    if template not in normalized_whitelist:
        raise OutputValidationError(
            "template_not_allowed",
            "Template fora da whitelist positiva de opções permitidas para este estado.",
        )

    # Renderiza fatos sensíveis exclusivamente por código no servidor
    rendered = template
    for key, value in minimal_input.placeholders.items():
        rendered = rendered.replace(f"{{{{{key}}}}}", value)

    # Citações e evidências montadas EXCLUSIVAMENTE pelo servidor
    citation_by_id = {c.id: c for c in policy_citations}
    evidence = list(baseline.evidence)
    seen_ids = {ev.id for ev in evidence}
    for ev_id in schema.evidenceIds:
        if ev_id in seen_ids:
            continue
        if ev_id in citation_by_id:
            cit = citation_by_id[ev_id]
            evidence.append(
                PolicyEvidence(
                    id=cit.id,
                    document=cit.document,
                    version=cit.version,
                    section=cit.section,
                )
            )
            seen_ids.add(ev_id)

    return DiagnosisResponse(
        request_id=baseline.request_id,
        outcome=baseline.outcome,
        attempt_id=baseline.attempt_id,
        status=baseline.status,
        reason_code=baseline.reason_code,
        as_of=baseline.as_of,
        message=rendered,
        next_action=schema.nextAction,
        evidence=evidence,
        mode=response_mode,
        real_model_stages=list(real_model_stages),
        candidates=baseline.candidates,
        candidates_has_more=baseline.candidates_has_more,
        candidates_next_cursor=baseline.candidates_next_cursor,
        support_draft=baseline.support_draft,
    )


def balance_label(question: str, *, model_client: ModelClient, timeout_ms: int) -> str:
    """EXPERIMENTO: rótulo do modelo para a pergunta de saldo. Falhas sobem para quem chama."""
    response = model_client.call(
        ModelRequest(
            stage="balance",
            prompt_key="balance:default",
            payload={"question": sanitize_question_for_intent(question)},
            max_output_tokens=16,
            timeout_ms=timeout_ms,
        )
    )
    return parse_balance_json(response.raw_text)


def confirm_refusal(
    question: str,
    refusal: IntentClassification,
    *,
    model_client: ModelClient,
    timeout_ms: int,
) -> IntentClassification:
    """Separa dúvida de pedido em uma recusa do modelo.

    Qualquer falha preserva a recusa e fica em `fallback_reason`, para contar como contingência.
    """
    try:
        response = model_client.call(
            ModelRequest(
                stage="scope",
                prompt_key="scope:default",
                payload={"question": sanitize_question_for_intent(question)},
                max_output_tokens=16,
                timeout_ms=timeout_ms,
            )
        )
        is_question = parse_scope_json(response.raw_text)
    except ModelTimeoutError:
        return replace(refusal, fallback_reason="scope_timeout")
    except ModelClientError, ValueError:
        return replace(refusal, fallback_reason="scope_unavailable")
    return replace(refusal, intent=IntentClass.POLICY_INQUIRY) if is_question else refusal


def classify_intent_with_fallback(
    question: str,
    *,
    clock: Callable[[], datetime],
    model_client: ModelClient | None = None,
    prompt_key: str = "intent:default",
    timeout_ms: int = 8000,
) -> IntentClassification:
    """Classifica intenção com pergunta SANITIZADA (AI-2) e fallback automático ao parser."""
    parser = RuleBasedIntentParser()
    baseline = parser.classify(question, clock=clock)

    if model_client is None or model_client.mode == "rules":
        return baseline

    try:
        sanitized_question = sanitize_question_for_intent(question)
    except SensitiveInput:
        return IntentClassification(
            intent=IntentClass.OUT_OF_SCOPE_OR_UNSAFE,
            filters=baseline.filters,
            source="rules_parser",
            used_real_model=False,
            fallback_reason="sensitive_input_blocked",
        )

    started = time.monotonic()
    try:
        response = model_client.call(
            ModelRequest(
                stage="intent",
                prompt_key=prompt_key,
                payload={"question": sanitized_question},
                max_output_tokens=32,
                timeout_ms=timeout_ms,
            )
        )
        elapsed_ms = (time.monotonic() - started) * 1000.0
        if elapsed_ms > timeout_ms:
            return IntentClassification(
                intent=baseline.intent,
                filters=baseline.filters,
                source="rules_parser",
                used_real_model=False,
                fallback_reason="model_timeout",
            )
        parsed_intent = parse_model_intent_json(response.raw_text)
        return IntentClassification(
            intent=parsed_intent,
            filters=baseline.filters,
            source="live_model" if response.used_real_model else "replay_model",
            used_real_model=response.used_real_model,
        )
    except ModelClientError as exc:
        return IntentClassification(
            intent=baseline.intent,
            filters=baseline.filters,
            source="rules_parser",
            used_real_model=False,
            fallback_reason=exc.reason_code,
        )
    except ValueError as exc:
        return IntentClassification(
            intent=baseline.intent,
            filters=baseline.filters,
            source="rules_parser",
            used_real_model=False,
            fallback_reason=str(exc),
        )


def _merge_real_stages(
    prior: Sequence[RealModelStage],
    *,
    used_explanation_real: bool,
) -> list[RealModelStage]:
    stages: list[RealModelStage] = list(prior)
    if used_explanation_real and "explanation" not in stages:
        stages.append("explanation")
    return stages


def explain_with_guardrails(
    *,
    question: str,
    intent: IntentClass,
    decision: Decision,
    request_id: str,
    model_client: ModelClient | None = None,
    policy_citations: Sequence[PolicyCitation] = (),
    timeout_ms: int = 8000,
    prior_real_stages: Sequence[RealModelStage] = (),
    on_fallback: Callable[[str], None] | None = None,
) -> DiagnosisResponse:
    """Executa explicação retornando `DiagnosisResponse` com fallback automático para RULES."""
    baseline = explain(decision, request_id)
    client: ModelClient = model_client or RulesModelClient()

    if client.mode == "rules":
        return baseline

    def _fallback(reason_code: str) -> DiagnosisResponse:
        if on_fallback is not None:
            on_fallback(reason_code)
        return baseline

    started = time.monotonic()
    try:
        minimal = build_minimal_model_input(
            question=question,
            intent=intent,
            decision=decision,
            baseline=baseline,
            policy_citations=policy_citations,
        )
        model_response = client.call(
            ModelRequest(
                stage="explanation",
                prompt_key=minimal.prompt_key,
                payload=minimal.payload,
                timeout_ms=timeout_ms,
            )
        )
        elapsed_ms = (time.monotonic() - started) * 1000.0
        if elapsed_ms > timeout_ms:
            return _fallback("model_timeout")

        real_stages = _merge_real_stages(
            prior_real_stages,
            used_explanation_real=model_response.used_real_model,
        )
        return validate_and_render_output(
            model_response.raw_text,
            minimal_input=minimal,
            decision=decision,
            baseline=baseline,
            policy_citations=policy_citations,
            response_mode=_AI_TO_CONTRACT_MODE[model_response.mode],
            real_model_stages=real_stages,
        )
    except SensitiveInput:
        return _fallback("sensitive_input_blocked")
    except ModelClientError as exc:
        return _fallback(exc.reason_code)
    except OutputValidationError as exc:
        return _fallback(exc.reason_code)


def _decision_from_baseline(baseline: DiagnosisResponse) -> Decision | None:
    """Reconstrói visão mínima de fatos confirmados a partir do DiagnosisResponse por regras."""
    if baseline.attempt_id is None or baseline.status is None:
        return None
    amount_match = re.search(r"R\$\s*(\d{1,3}(?:\.\d{3})*|\d+),(\d{2})", baseline.message)
    amount_cents: int | None = None
    if amount_match is not None:
        whole = int(amount_match.group(1).replace(".", ""))
        cents = int(amount_match.group(2))
        if whole * 100 + cents > 0:
            amount_cents = whole * 100 + cents
    avail_match = re.search(
        r"Saldo na decisão:\s*R\$\s*(\d{1,3}(?:\.\d{3})*|\d+),(\d{2})",
        baseline.message,
    )
    available_cents: int | None = None
    if avail_match is not None:
        available_cents = int(avail_match.group(1).replace(".", "")) * 100 + int(
            avail_match.group(2)
        )
    accepted_category: Literal["alimentação", "refeição"] | None = None
    if "aceita era alimentação" in baseline.message.lower():
        accepted_category = "alimentação"
    elif "aceita era refeição" in baseline.message.lower():
        accepted_category = "refeição"
    decisions = [ev for ev in baseline.evidence if ev.type == "DECISION"]
    event_id = next((ev.id for ev in decisions if "status" in ev.fields), None)
    # D10 projeta a falha da confirmação em reasonCode, mesmo sem recusa terminal.
    confirmation_reason = None
    confirmation_event_id = None
    if baseline.status == Status.PENDING_CONFIRMATION and baseline.reason_code in (
        Reason.INSUFFICIENT_FUNDS,
        Reason.CONFIRMATION_CODE_INVALID,
    ):
        confirmation_reason = baseline.reason_code
        confirmation_event_id = next((ev.id for ev in decisions if "reasonCode" in ev.fields), None)
    return Decision.model_validate(
        {
            "attemptId": baseline.attempt_id,
            "eventId": event_id,
            "confirmationEventId": confirmation_event_id,
            "confirmationReason": confirmation_reason,
            "asOf": baseline.as_of,
            "status": baseline.status,
            "reasonCode": baseline.reason_code,
            "amountCents": amount_cents,
            "availableCentsAtDecision": available_cents,
            "acceptedCategory": accepted_category,
        }
    )


def refine_diagnosis_with_guardrails(
    *,
    baseline: DiagnosisResponse,
    question: str,
    intent: IntentClass,
    model_client: ModelClient | None = None,
    policy_citations: Sequence[PolicyCitation] = (),
    timeout_ms: int = 8000,
    prior_real_stages: Sequence[RealModelStage] = (),
    on_fallback: Callable[[str], None] | None = None,
) -> DiagnosisResponse:
    """Aplica explain_with_guardrails sobre o resultado por regras retornado pelo orquestrador."""
    client: ModelClient = model_client or RulesModelClient()
    if client.mode == "rules":
        return baseline

    decision = _decision_from_baseline(baseline)
    if decision is None:
        return baseline

    def _fallback(reason_code: str) -> DiagnosisResponse:
        if on_fallback is not None:
            on_fallback(reason_code)
        return baseline

    started = time.monotonic()
    try:
        minimal = build_minimal_model_input(
            question=question,
            intent=intent,
            decision=decision,
            baseline=baseline,
            policy_citations=policy_citations,
        )
        model_response = client.call(
            ModelRequest(
                stage="explanation",
                prompt_key=minimal.prompt_key,
                payload=minimal.payload,
                timeout_ms=timeout_ms,
            )
        )
        elapsed_ms = (time.monotonic() - started) * 1000.0
        if elapsed_ms > timeout_ms:
            return _fallback("model_timeout")

        real_stages = _merge_real_stages(
            prior_real_stages,
            used_explanation_real=model_response.used_real_model,
        )
        return validate_and_render_output(
            model_response.raw_text,
            minimal_input=minimal,
            decision=decision,
            baseline=baseline,
            policy_citations=policy_citations,
            response_mode=_AI_TO_CONTRACT_MODE[model_response.mode],
            real_model_stages=real_stages,
        )
    except SensitiveInput:
        return _fallback("sensitive_input_blocked")
    except ModelClientError as exc:
        return _fallback(exc.reason_code)
    except OutputValidationError as exc:
        return _fallback(exc.reason_code)
