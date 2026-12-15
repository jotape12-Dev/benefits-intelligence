import re
import unicodedata
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

LOCAL = ZoneInfo("America/Sao_Paulo")


def relative_date(day: Literal["hoje", "ontem"], clock: Callable[[], datetime]) -> date:
    instant = clock()
    if instant.utcoffset() is None:
        raise ValueError("Relógio sem fuso horário")
    return instant.astimezone(LOCAL).date() - timedelta(days={"hoje": 0, "ontem": 1}[day])


SECRET = re.compile(
    r"\b(?:bearer|authorization|senha|password|token|jwt|otp|pin|segredo|api[_ -]?key)\b"
    r"|\bc[oó]digo\s*(?:de\s+)?(?:confirmação|verificação|acesso|[:=]|\d)"
    r"|\b[A-Za-z_][A-Za-z0-9_-]*\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b"
    r"|(?<!\d)(?:\d[ .-]?){3,}\d(?!\d)"
    r"|\bsk-[\w-]{8,}",
    re.IGNORECASE,
)


class SensitiveInput(ValueError):
    pass


def guard_model_input(question: str) -> str:
    """Barreira local antes de qualquer envio. Nunca incorporar a entrada no erro."""
    normalized = unicodedata.normalize("NFKC", question)
    normalized = "".join(ch for ch in normalized if unicodedata.category(ch) != "Cf")
    # Datas ISO e reais com centavos explícitos são frequentes nas perguntas.
    normalized = re.sub(r"\b\d{4}-\d{2}-\d{2}\b", " ", normalized)
    normalized = re.sub(r"R\$\s*(?:\d{1,3}(?:\.\d{3})+|\d+),\d{2}\b", " ", normalized, flags=re.I)
    if SECRET.search(normalized):
        raise SensitiveInput(
            "Não compartilhe senhas, tokens ou códigos. Reformule a pergunta sem esses dados."
        )
    return question
