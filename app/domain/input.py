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


# Palavras que anunciam um segredo. Sem acento e com acento, PT e EN.
_KEY = (
    r"(?:senha|password|passwd|pass(?:word)?|token|jwt|segredo|secret|credencia(?:l|is)"
    r"|api[_ -]?key|chave(?: (?:de )?(?:acesso|sess[aã]o|api|secreta|privada))?"
    r"|otp|pin|cvv|c[oó]digo"
    r"(?: (?:de )?(?:confirma[cç][aã]o|acesso|verifica[cç][aã]o|seguran[cç]a))?)(?!\w)"
)
# Até três palavras sem dígito entre a palavra-chave e o valor ("do app", "da minha conta").
_FILL = r"(?:\s+[^\W\d]+){0,3}?"
# Conector fraco opcional: é, e, eh, is, vale, seria, fica, igual a.
_WEAK = r"(?:\s+(?:[ée]|eh|is|vale|seria|fica|igual(?: a)?))?"
# Valor com cara de segredo: 4+ caracteres, ao menos um dígito, sem ser número decimal.
_VALUE = r"(?<![\w,./])(?=[^\s]*\d)[\w@#$%&*!+\-]{4,}(?![,./]?\d)"

SECRET = re.compile(
    r"\bbearer\s+[\w.~/+=-]+"
    rf"|\b{_KEY}{_FILL}\s*[:=]\s*\S+"
    rf"|\b{_KEY}{_FILL}{_WEAK}\s+['\"“”‘’]\S+?['\"“”‘’]"
    rf"|\b{_KEY}{_FILL}{_WEAK}\s+{_VALUE}"
    r"|\beyJ[\w-]*\.[\w-]+\.[\w-]+"
    r"|(?<!\d)(?:\d[ .-]?){5,}\d(?!\d)"
    r"|\bsk-[\w-]{8,}",
    re.IGNORECASE,
)
# Formatos legítimos removidos antes da busca: datas, horas, UUIDs e valores em reais.
_LEGIT = re.compile(
    r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b|\b\d{1,2}[:h]\d{2}\b"
    r"|\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"
    r"|R\$\s*\d+(?:\.\d{3})*(?:,\d{1,2})?\b|\b\d+(?:\.\d{3})*(?:,\d{1,2})?\s+reais\b",
    re.IGNORECASE,
)


class SensitiveInput(ValueError):
    pass


def guard_model_input(question: str) -> str:
    """Barreira local antes de qualquer envio. Nunca incorporar a entrada no erro."""
    normalized = unicodedata.normalize("NFKC", question)
    normalized = "".join(ch for ch in normalized if unicodedata.category(ch) != "Cf")
    # Excluir apenas valores, datas, horas e identificadores reconhecíveis.
    normalized = _LEGIT.sub(" ", normalized)
    if SECRET.search(normalized):
        raise SensitiveInput(
            "Não compartilhe senhas, tokens ou códigos. Reformule a pergunta sem esses dados."
        )
    return question
