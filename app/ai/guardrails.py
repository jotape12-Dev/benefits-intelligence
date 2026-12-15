import json
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.ai.client import (
    AIMode,
    ModelClient,
    ModelClientError,
    ModelRequest,
    RulesModelClient,
)
from app.ai.intent import (
    IntentClass,
    IntentClassification,
    RuleBasedIntentParser,
    parse_model_intent_json,
)
from app.domain.input import SensitiveInput, guard_model_input
from app.domain.models import (
    Action,
    DecisionEvidence,
    DiagnosisResponse,
    PolicyEvidence,
    Reason,
    Status,
)
from app.domain.rules import Decision, explain, reais
from app.retrieval.models import PolicyCitation
from app.retrieval.parser import build_safe_excerpt, detect_untrusted_instructions

_PLACEHOLDER_RE = re.compile(r"\{\{([A-Z0-9_]+)\}\}")
_LITERAL_MONEY_RE = re.compile(r"r\$\s*\d|\b\d+,\d{2}\b", re.IGNORECASE)
_LITERAL_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{2}/\d{2}/\d{4}\b")
_LITERAL_UUID_RE = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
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
    """Entrada mínima sanitizada enviada ao modelo com marcadores no lugar de fatos sensíveis."""

    prompt_key: str
    payload: dict[str, object]
    placeholders: dict[str, str]
    allowed_evidence_ids: frozenset[str]
    allowed_actions: frozenset[Action]


ResponseMode = Literal["RULES", "REPLAY", "LIVE"]
RealModelStage = Literal["intent", "explanation", "embedding", "retrieval"]

_AI_TO_CONTRACT_MODE: dict[AIMode, ResponseMode] = {
    "rules": "RULES",
    "replay": "REPLAY",
    "live": "LIVE",
}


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
    if decision.status in (Status.PENDING_CONFIRMATION, Status.EXPIRED, Status.EXHAUSTED):
        return frozenset({Action.OPEN_OFFICIAL_FLOW})
    if decision.status in (Status.APPROVED, Status.REVERSED):
        return frozenset({Action.VIEW_RECEIPT})
    return frozenset({Action.NONE, Action.REVIEW_SUPPORT_DRAFT})


def build_minimal_model_input(
    *,
    question: str,
    intent: IntentClass,
    decision: Decision,
    baseline: DiagnosisResponse,
    policy_citations: Sequence[PolicyCitation] = (),
) -> MinimalModelInput:
    """Monta entrada mínima ao modelo: bloqueia segredos, mascara valores e sanitiza políticas."""
    # Bloqueia OTP, JWT, senhas e códigos antes de qualquer envio ao provedor
    guard_model_input(question)

    placeholders: dict[str, str] = {}
    if decision.amount_cents is not None:
        placeholders["AMOUNT"] = reais(decision.amount_cents)
    if decision.accepted_category is not None:
        placeholders["ACCEPTED_CATEGORY"] = decision.accepted_category

    allowed_ids: set[str] = {ev.id for ev in baseline.evidence}
    policy_snippets: list[dict[str, str]] = []
    for citation in policy_citations:
        allowed_ids.add(citation.id)
        # Conteúdo de documento é sempre DADO sanitizado (Cenário K)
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
        "policyData": policy_snippets,
    }

    return MinimalModelInput(
        prompt_key=prompt_key,
        payload=payload,
        placeholders=placeholders,
        allowed_evidence_ids=frozenset(allowed_ids),
        allowed_actions=allowed_actions,
    )


def _check_reason_message_alignment(
    message_lower: str,
    decision: Decision,
) -> None:
    """Valida vínculo motivo ↔ frase para impedir contradição com os fatos do Java."""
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
            if "categoria" in message_lower and "incompat" in message_lower:
                raise OutputValidationError(
                    "reason_message_mismatch",
                    "Mensagem de INSUFFICIENT_FUNDS cita categoria incompatível.",
                )
    elif decision.status == Status.PENDING_CONFIRMATION:
        if "recusada" in message_lower or "foi debitada" in message_lower:
            raise OutputValidationError(
                "reason_message_mismatch",
                "Mensagem de pendência afirma recusa ou débito.",
            )
    elif decision.status == Status.REVERSED:
        if "estorno" not in message_lower and "estornad" not in message_lower:
            raise OutputValidationError(
                "reason_message_mismatch",
                "Mensagem de REVERSED não menciona estorno.",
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
    """Valida JSON, schema, referências, valores, ação e vínculo motivo↔frase; renderiza fatos."""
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

    template = schema.messageTemplate.strip()

    # Bloqueia valores monetários, datas ou UUIDs literais inventados pelo modelo
    if _LITERAL_MONEY_RE.search(template):
        raise OutputValidationError("new_monetary_value", "Modelo introduziu valor literal.")
    if _LITERAL_DATE_RE.search(template):
        raise OutputValidationError("new_date_value", "Modelo introduziu data literal.")
    if _LITERAL_UUID_RE.search(template):
        raise OutputValidationError("new_reference_value", "Modelo introduziu UUID literal.")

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

    # Verifica marcadores e renderiza fatos sensíveis exclusivamente por código no servidor
    used_placeholders = _PLACEHOLDER_RE.findall(template)
    for key in used_placeholders:
        if key not in minimal_input.placeholders:
            raise OutputValidationError(
                "unknown_placeholder",
                f"Marcador desconhecido na saída: {key}",
            )

    rendered = template
    for key, value in minimal_input.placeholders.items():
        rendered = rendered.replace(f"{{{{{key}}}}}", value)

    _check_reason_message_alignment(rendered.lower(), decision)

    # Citações e evidências são montadas EXCLUSIVAMENTE pelo servidor
    citation_by_id = {c.id: c for c in policy_citations}
    evidence: list[DecisionEvidence | PolicyEvidence] = list(baseline.evidence)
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


def classify_intent_with_fallback(
    question: str,
    *,
    clock: Callable[[], datetime],
    model_client: ModelClient | None = None,
    prompt_key: str = "intent:default",
    timeout_ms: int = 8000,
) -> IntentClassification:
    """Classifica intenção usando modelo quando habilitado, com fallback automático ao parser."""
    parser = RuleBasedIntentParser()
    baseline = parser.classify(question, clock=clock)

    if model_client is None or model_client.mode == "rules":
        return baseline

    # Bloqueia envio ao modelo apenas quando há segredo/OTP/JWT na entrada (guard_model_input)
    try:
        guard_model_input(question)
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
                payload={
                    "userMessage": question,
                    "allowedIntents": [c.value for c in IntentClass],
                },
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
    except SensitiveInput:
        return IntentClassification(
            intent=IntentClass.OUT_OF_SCOPE_OR_UNSAFE,
            filters=baseline.filters,
            source="rules_parser",
            used_real_model=False,
            fallback_reason="sensitive_input_blocked",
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


def explain_with_guardrails(
    *,
    question: str,
    intent: IntentClass,
    decision: Decision,
    request_id: str,
    model_client: ModelClient | None = None,
    policy_citations: Sequence[PolicyCitation] = (),
    timeout_ms: int = 8000,
    on_fallback: Callable[[str], None] | None = None,
) -> DiagnosisResponse:
    """Executa explicação retornando o contrato final `DiagnosisResponse` com fallback para RULES.

    Motivos de fallback repassados a `on_fallback` são códigos técnicos — nunca contêm a pergunta.
    """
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

        real_stages: list[RealModelStage] = (
            ["explanation"] if model_response.used_real_model else []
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
    accepted_category: Literal["alimentação", "refeição"] | None = None
    if "aceita era alimentação" in baseline.message.lower():
        accepted_category = "alimentação"
    elif "aceita era refeição" in baseline.message.lower():
        accepted_category = "refeição"
    event_id: str | None = None
    for ev in baseline.evidence:
        if ev.type == "DECISION":
            event_id = ev.id
            break
    return Decision.model_validate(
        {
            "attemptId": baseline.attempt_id,
            "eventId": event_id,
            "asOf": baseline.as_of,
            "status": baseline.status,
            "reasonCode": baseline.reason_code,
            "amountCents": amount_cents,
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
    on_fallback: Callable[[str], None] | None = None,
) -> DiagnosisResponse:
    """Aplica explain_with_guardrails sobre o resultado por regras retornado pelo orquestrador.

    Mantém 100% dos fatos do `baseline` (sem alterar `app/domain/`) e recua automaticamente para
    `baseline` (`mode="RULES"`) em qualquer falha, timeout ou violação de guardrail.
    """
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

        real_stages: list[RealModelStage] = (
            ["explanation"] if model_response.used_real_model else []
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
