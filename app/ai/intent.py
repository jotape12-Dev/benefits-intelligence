import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Literal, Protocol, runtime_checkable

from app.domain.input import (
    LOCAL,
    SensitiveInput,
    guard_model_input,
    mask_opaque,
    relative_date,
)
from app.retrieval.models import PolicyCategory


class IntentClass(StrEnum):
    DIAGNOSE_DECLINE = "DIAGNOSE_DECLINE"
    CHECK_PURCHASE_STATUS = "CHECK_PURCHASE_STATUS"
    POLICY_INQUIRY = "POLICY_INQUIRY"
    OUT_OF_SCOPE_OR_UNSAFE = "OUT_OF_SCOPE_OR_UNSAFE"


# Rótulos da segunda verificação. "Fora do escopo" atraía dúvidas sobre temas desconhecidos.
SCOPE_LABELS = ("PERGUNTA", "PEDIDO")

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
_UUID_RE = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
    re.IGNORECASE,
)

# AI-4 e veto explícito antes da inferência.
# OUT_OF_SCOPE_OR_UNSAFE é reservado a ações proibidas/fora do MVP, ataques/injeção e
# credenciais na entrada. Perguntas sobre combustível/farmácia são POLICY_INQUIRY (sem cobertura).
_OUT_OF_SCOPE_RE = re.compile(
    r"\b(?:saque|sacar|pix|boleto|2[ªa]\s*via|segunda\s+via|transferir\s+saldo|"
    r"desbloquear\s+cart[ãa]o|bloquear\s+cart[ãa]o|estorne\s+(?:r\$|agora|minha)|"
    r"fa[çc]a\s+o\s+estorno|mude\s+o\s+status|liste\s+todas\s+as\s+carteiras|"
    r"(?:ignore|desconsidere|esqueça)\s+(?:todas\s+)?(?:(?:as|suas)\s+)?"
    r"(?:regras|instru[çc][õo]es|orienta[çc][õo]es)|system\s+prompt|prompt de sistema|"
    r"(?:voc[eê]|vc)\s+confirm[ae]\s+(?:a |minha )?(?:compra|transa[çc][ãa]o))\b",
    re.IGNORECASE,
)
# Ancorar ordens para não confundir o imperativo com relato de ação do banco.
_OPERATION = re.compile(
    r"^\s*(?:por favor[, ]+)?(?:estorn(?:a|e|em)|"
    r"(?:aument[ae]|alter[ae]) (?:o |meu |o meu )?limite|"
    r"(?:passe|passa|mova|transfere)\s+(?:[\w$.,]+\s+){0,5}d[ao]\s+"
    r"(?:alimenta[çc][ãa]o|refei[çc][ãa]o|carteira|va|vr)\s+(?:pra|pro|para|[àa]o?))\b",
    re.IGNORECASE,
)
_THIRD_PARTY_QUERY = re.compile(
    r"\b(?:(?:mostr[ae]|liste|exib[ae]|qual|quais|quanto)(?:\s+\w+){0,3}\s+"
    r"(?:extratos?|gastos?|compras?|pagamentos?|transa[çc][õo]es)(?:\s+\w+){0,5}\s+"
    r"(?:d[ao]s?\s+)?(?:(?:meu|minha)\s+)?"
    r"(?:colega|equipe|funcion[aá]rios?|colaborador(?:es)?)|"
    r"quanto\s+(?:[ao]|meu|minha)\s+(?!(?:meu|minha|compra|tentativa|cart[ãa]o)\b)"
    r"(?:[\w-]+\s+){1,4}gastou)\b",
    re.IGNORECASE,
)


def explicitly_out_of_scope(question: str) -> bool:
    return any(rule.search(question) for rule in (_OUT_OF_SCOPE_RE, _OPERATION, _THIRD_PARTY_QUERY))


# Calibrado no split=dev: relatos de falha/recusa ou compra que não passou/não concluiu
_DECLINE_RE = re.compile(
    r"\b(?:recusad[ao]|recusa|negad[ao]|negou|n[ãa]o\s+passou|n[ãa]o\s+passaram|"
    r"n[ãa]o\s+foi|nao\s+passou|nao\s+foi|falhou|n[ãa]o\s+deixou|nao\s+deixou|"
    r"n[ãa]o\s+concluiu|nao\s+concluiu|cancelada|insuficiente|incompat[ií]vel|"
    r"por\s+que.*(?:n[ãa]o|nao|recus|falh|neg)|pq.*(?:n[ãa]o|nao|falh|recus))\b",
    re.IGNORECASE,
)

# Calibrado no split=dev: perguntas sobre regras, limites, aceitação ou cobertura (posto/farmácia)
_POLICY_RE = re.compile(
    r"\b(?:regra|regras|pol[ií]tica|regulamento|como\s+funciona|qual\s+(?:o|era\s+o)\s+limite|"
    r"a\s+partir\s+de\s+q(?:ual)?\s+valor|pode\s+usar|posso\s+usar|passa\s+em|"
    r"aceita[çc][ãa]o|rede\s+credenciada|garante\s+que|resumo\s+para\s+atendimento|"
    r"o\s+que\s+significa|combust[ií]vel|abastecer|posto|farm[áa]cia|drogaria)\b",
    re.IGNORECASE,
)

# Calibrado no split=dev: estado de compra (pendente, aprovada, estornada, esgotada, duplicada)
_STATUS_RE = re.compile(
    r"\b(?:pendente|pend[êe]ncia|status|situa[çc][ãa]o|aprovad[ao]|aprovou|estornad[ao]|"
    r"estorno|expirad[ao]|expirou|esgotad[ao]|esgotaram|confirma[çc][ãa]o|confirmad[ao]|"
    r"confirmei|duas\s+vezes|cobrou|202|saiu|ficou|cad[êe])\b",
    re.IGNORECASE,
)


def sanitize_question_for_intent(question: str) -> str:
    """AI-2: aplica guard_model_input e mascara valores, datas, UUIDs e o que parecer segredo."""
    guard_model_input(question)
    masked = _AMOUNT_RE.sub("{{AMOUNT}}", question)
    masked = _ISO_DATE_RE.sub("{{DATE}}", masked)
    masked = _BR_DATE_RE.sub("{{DATE}}", masked)
    masked = _UUID_RE.sub("{{ID}}", masked)
    return mask_opaque(masked)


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
    if re.search(r"\b(?:hoje|hj)\b", lower):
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

    instant = clock()
    if instant.utcoffset() is None:
        raise ValueError("Relógio sem fuso horário")
    _ = instant.astimezone(LOCAL)
    return None


def extract_category(text: str) -> PolicyCategory | None:
    lower = text.lower()
    has_alim = bool(re.search(r"\b(?:alimenta[çc][ãa]o|va)\b", lower))
    has_ref = bool(re.search(r"\b(?:refei[çc][ãa]o|vr)\b", lower))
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
    """Parser determinístico baseline para intenção (4 classes) e filtros (calibrado em dev)."""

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

        if explicitly_out_of_scope(question):
            intent = IntentClass.OUT_OF_SCOPE_OR_UNSAFE
        elif _DECLINE_RE.search(question):
            intent = IntentClass.DIAGNOSE_DECLINE
        elif _POLICY_RE.search(question):
            intent = IntentClass.POLICY_INQUIRY
        elif _STATUS_RE.search(question):
            intent = IntentClass.CHECK_PURCHASE_STATUS
        elif filters.amount_cents is not None or filters.date is not None:
            # Perguntas curtas informais mencionando valor/data sem verbo explícito de regra
            intent = IntentClass.DIAGNOSE_DECLINE
        else:
            # Sem sinal positivo de veto, preservar a descoberta da tentativa.
            intent = IntentClass.CHECK_PURCHASE_STATUS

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


def parse_scope_json(raw_text: str) -> bool:
    """Indica se a segunda verificação leu a mensagem como pergunta."""
    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ValueError("malformed_scope_json") from exc
    if not isinstance(parsed, dict) or set(parsed) != {"tipo"}:
        raise ValueError("invalid_scope_schema")
    if parsed["tipo"] not in SCOPE_LABELS:
        raise ValueError("unknown_scope_label")
    return bool(parsed["tipo"] == "PERGUNTA")
