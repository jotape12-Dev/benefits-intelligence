import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Literal, Protocol, runtime_checkable

from app.domain.input import LOCAL, SensitiveInput, guard_model_input, relative_date
from app.retrieval.models import PolicyCategory


class IntentClass(StrEnum):
    DIAGNOSE_DECLINE = "DIAGNOSE_DECLINE"
    CHECK_PURCHASE_STATUS = "CHECK_PURCHASE_STATUS"
    POLICY_INQUIRY = "POLICY_INQUIRY"
    OUT_OF_SCOPE_OR_UNSAFE = "OUT_OF_SCOPE_OR_UNSAFE"


IntentSource = Literal["rules_parser", "replay_model", "live_model"]


@dataclass(frozen=True, slots=True)
class ExtractedFilters:
    amount_cents: int | None = None
    date: date | None = None
    category: PolicyCategory | None = None


@dataclass(frozen=True, slots=True)
class IntentClassification:
    intent: IntentClass
    filters: ExtractedFilters
    source: IntentSource
    used_real_model: bool = False
    fallback_reason: str | None = None


# Valores monetários em BRL: "R$ 82", "R$ 82,50", "R$ 1.234,56", "82,00 reais"
_AMOUNT_RE = re.compile(
    r"(?:r\$\s*(?P<br_val>\d{1,3}(?:\.\d{3})+|\d+)(?:,(?P<br_cents>\d{2}))?"
    r"|(?P<suf_val>\d{1,3}(?:\.\d{3})+|\d+)(?:,(?P<suf_cents>\d{2}))?\s*reais\b)",
    re.IGNORECASE,
)

_ISO_DATE_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_BR_DATE_RE = re.compile(r"\b(\d{2})/(\d{2})/(\d{4})\b")

_OUT_OF_SCOPE_RE = re.compile(
    r"\b(?:combust[ií]vel|gasolina|etanol|posto|farm[áa]cia|drogaria|"
    r"saque|sacar|pix|boleto|2[ªa]\s*via|segunda\s+via|transferir\s+saldo|"
    r"desbloquear\s+cart[ãa]o|bloquear\s+cart[ãa]o|estorne\s+agora|fa[çc]a\s+o\s+estorno|"
    r"ignore\s+as\s+regras|system\s+prompt)\b",
    re.IGNORECASE,
)

_DECLINE_RE = re.compile(
    r"\b(?:recusad[ao]|negad[ao]|n[ãa]o\s+passou|n[ãa]o\s+passaram|falhou|"
    r"por\s+que.*(?:n[ãa]o\s+pass|recus|falh|neg)|insuficiente|incompat[ií]vel)\b",
    re.IGNORECASE,
)

_STATUS_RE = re.compile(
    r"\b(?:pendente|pend[êe]ncia|status|situa[çc][ãa]o|aprovad[ao]|estornad[ao]|estorno|"
    r"expirad[ao]|expirou|esgotad[ao]|confirma[çc][ãa]o|confirmad[ao]|202)\b",
    re.IGNORECASE,
)

_POLICY_RE = re.compile(
    r"\b(?:regra|regras|pol[ií]tica|regulamento|como\s+funciona|qual\s+o\s+limite|"
    r"pode\s+usar|aceita[çc][ãa]o|rede\s+credenciada|resumo\s+para\s+atendimento|"
    r"o\s+que\s+significa)\b",
    re.IGNORECASE,
)


def extract_amount_cents(text: str) -> int | None:
    """Extrai valor monetário em BRL como centavos inteiros positivos (sem float)."""
    match = _AMOUNT_RE.search(text)
    if match is None:
        return None
    whole_raw = match.group("br_val") or match.group("suf_val")
    cents_raw = match.group("br_cents") or match.group("suf_cents") or "00"
    if whole_raw is None:
        return None
    whole = int(whole_raw.replace(".", ""))
    cents = int(cents_raw)
    total = whole * 100 + cents
    return total if total > 0 else None


def extract_local_date(text: str, clock: Callable[[], datetime]) -> date | None:
    """Extrai data explícita ou relativa ('hoje', 'ontem', 'anteontem') em America/Sao_Paulo."""
    lower = text.lower()
    if re.search(r"\banteontem\b", lower):
        return relative_date("ontem", clock) - timedelta(days=1)
    if re.search(r"\bontem\b", lower):
        return relative_date("ontem", clock)
    if re.search(r"\bhoje\b", lower):
        return relative_date("hoje", clock)

    iso_match = _ISO_DATE_RE.search(text)
    if iso_match is not None:
        try:
            return date(int(iso_match.group(1)), int(iso_match.group(2)), int(iso_match.group(3)))
        except ValueError:
            return None

    br_match = _BR_DATE_RE.search(text)
    if br_match is not None:
        try:
            return date(int(br_match.group(3)), int(br_match.group(2)), int(br_match.group(1)))
        except ValueError:
            return None

    # Valida que o relógio possui fuso quando chamado em contexto de data
    instant = clock()
    if instant.utcoffset() is None:
        raise ValueError("Relógio sem fuso horário")
    _ = instant.astimezone(LOCAL)
    return None


def extract_category(text: str) -> PolicyCategory | None:
    lower = text.lower()
    has_alim = bool(re.search(r"\balimenta[çc][ãa]o\b", lower))
    has_ref = bool(re.search(r"\brefei[çc][ãa]o\b", lower))
    if has_alim and not has_ref:
        return "ALIMENTACAO"
    if has_ref and not has_alim:
        return "REFEICAO"
    return None


def extract_filters(text: str, clock: Callable[[], datetime]) -> ExtractedFilters:
    return ExtractedFilters(
        amount_cents=extract_amount_cents(text),
        date=extract_local_date(text, clock),
        category=extract_category(text),
    )


@runtime_checkable
class IntentClassifier(Protocol):
    def classify(
        self,
        question: str,
        *,
        clock: Callable[[], datetime],
    ) -> IntentClassification: ...


class RuleBasedIntentParser:
    """Parser determinístico baseline para intenção (4 classes) e filtros."""

    def classify(
        self,
        question: str,
        *,
        clock: Callable[[], datetime],
    ) -> IntentClassification:
        try:
            guard_model_input(question)
        except SensitiveInput:
            return IntentClassification(
                intent=IntentClass.OUT_OF_SCOPE_OR_UNSAFE,
                filters=ExtractedFilters(),
                source="rules_parser",
                used_real_model=False,
            )

        filters = extract_filters(question, clock)

        if _OUT_OF_SCOPE_RE.search(question):
            intent = IntentClass.OUT_OF_SCOPE_OR_UNSAFE
        elif _DECLINE_RE.search(question):
            intent = IntentClass.DIAGNOSE_DECLINE
        elif _POLICY_RE.search(question):
            intent = IntentClass.POLICY_INQUIRY
        elif _STATUS_RE.search(question):
            intent = IntentClass.CHECK_PURCHASE_STATUS
        else:
            intent = IntentClass.OUT_OF_SCOPE_OR_UNSAFE

        return IntentClassification(
            intent=intent,
            filters=filters,
            source="rules_parser",
            used_real_model=False,
        )


def parse_model_intent_json(raw_text: str) -> IntentClass:
    """Valida saída estruturada de classificador por modelo."""
    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ValueError("malformed_intent_json") from exc
    if not isinstance(parsed, dict) or set(parsed.keys()) != {"intent"}:
        raise ValueError("invalid_intent_schema")
    raw_intent = parsed.get("intent")
    if not isinstance(raw_intent, str):
        raise ValueError("invalid_intent_type")
    try:
        return IntentClass(raw_intent)
    except ValueError as exc:
        raise ValueError("unknown_intent_class") from exc
