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


# Regra anterior (a61d6e9), mantida em união: nada que ela bloqueava pode passar,
# exceto o conector "é" seguido de uma continuação da lista curta abaixo.
_LEGACY = re.compile(
    r"\bbearer\s+[\w.~/+=-]+"
    r"|\b(?:senha|password|authorization|token|jwt|segredo|api[_ -]?key)\s*(?:[:=]|é\b)\s*\S+"
    r"|\b(?:otp|pin|c[oó]digo(?: de (?:confirmação|acesso))?)\s*(?:[:=]|é)?\s*"
    r"(?:\d[ .-]?){3,7}\d\b"
    r"|\beyJ[\w-]*\.[\w-]+\.[\w-]+"
    r"|(?<!\d)(?:\d[ .-]?){5,}\d(?!\d)"
    r"|\bsk-[\w-]{8,}",
    re.IGNORECASE,
)
_LEGACY_IS = re.compile(r"^\w+(?:[_ -]\w+)?\s*é\s*(?P<value>\S+)$", re.IGNORECASE)
# Continuações de pergunta legítima após "senha é" / "token é" (não são valores).
_CONTINUATIONS = frozenset(
    "pedida pedido solicitada solicitado enviada enviado segura seguro obrigatória "
    "obrigatório necessária necessário exigida exigido válida válido gerada gerado "
    "mesma mesmo igual diferente nova novo pessoal única único".split()
)
# Artigo após "é" só é continuação se a palavra seguinte também for ("é a mesma").
_ARTICLES = frozenset({"a", "o", "um", "uma"})
_NEXT_WORD = re.compile(r"\s+(\S+)")

# Palavras que anunciam um segredo, PT e EN. "código" e "chave" só qualificados:
# sozinhos são também código de loja, de erro, chave Pix.
_KEY = (
    r"(?:senhas?|passwords?|passwd|authorization|tokens?|jwt|segredos?|secrets?"
    r"|credencia(?:l|is)|api[_ -]?keys?|otp|pin|cvv"
    r"|chave (?:de )?(?:acesso|sess[aã]o|api|secreta|privada)"
    r"|c[oó]digo (?:de )?(?:confirma[cç][aã]o|acesso|verifica[cç][aã]o|seguran[cç]a))(?!\w)"
)
_ADJ = r"(?:\s+(?:nov[ao]|atual|antig[ao]|provis[oó]ri[ao]|tempor[aá]ri[ao]|new|current))?"
# Complemento curto: "do app", "da minha conta", "for the app". Verbos não entram,
# para "o token expira em 5min" e "pin da compra de 2026" não serem lidos como valor.
_OF = r"(?:\s+(?:d[oae]s?|de|of|for)(?:\s+(?:meu|minha|my|the|o|a))?\s+[^\W\d]+)?"
_FILL = rf"{_ADJ}{_OF}{_ADJ}"
# Conector fraco opcional, com artigo opcional: é, e, eh, is, vale, seria, fica, igual a.
_WEAK = r"(?:\s+(?:[ée]|eh|is|vale|seria|fica|igual(?: a)?))?(?:\s+(?:a|o|um|uma|the))?"
# Valor com cara de segredo: 4+ caracteres, ao menos um dígito, sem ser decimal nem duração.
_DURATION = r"\d+(?:[.,]\d+)?(?:s|seg|segundos?|min|mins|minutos?|h|hs|horas?|d|dias?)\b"
_VALUE = rf"(?<![\w,./])(?!{_DURATION})(?=[^\s]*\d)[\w@#$%&*!+.\-]{{4,}}(?<![.])(?![,./]?\d)"

_KEYED = re.compile(
    r"\bbearer\s+[\w.~/+=-]+"
    rf"|\b{_KEY}{_FILL}\s*[:=]\s*\S+"
    rf"|\b{_KEY}{_FILL}{_WEAK}\s+['\"“”‘’]\S+?['\"“”‘’]"
    rf"|\b{_KEY}{_FILL}{_WEAK}\s+{_VALUE}"
    rf"|\b{_KEY}{_FILL}\s*[,;]\s*{_VALUE}"
    rf"|{_VALUE}\s+(?:[ée]|eh|is)\s+(?:(?:a|o|the)\s+)?(?:(?:minha|meu|my)\s+)?{_KEY}"
    r"|\beyJ[\w-]*\.[\w-]+\.[\w-]+"
    r"|\bsk[-_][\w-]{8,}",
    re.IGNORECASE,
)
_DIGITS = re.compile(r"(?<!\d)(?:\d[ .-]?){5,}\d(?!\d)")
# Formatos legítimos removidos só antes da regra de sequência de dígitos.
_LEGIT = re.compile(
    r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b|\b\d{1,2}[:h]\d{2}\b"
    r"|\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"
    r"|R\$\s*\d+(?:\.\d{3})*(?:,\d{1,2})?\b|\b\d+(?:\.\d{3})*(?:,\d{1,2})?\s+reais\b",
    re.IGNORECASE,
)


def _legacy_normalize(text: str) -> str:
    text = re.sub(r"\b\d{4}-\d{2}-\d{2}\b", " ", text)
    return re.sub(
        r"R\$\s*\d+(?:\.\d{3})*(?:,\d{1,2})?\b|\b\d+(?:\.\d{3})*(?:,\d{1,2})?\s+reais\b",
        " ",
        text,
        flags=re.I,
    )


def _clean(word: str) -> str:
    return word.rstrip("?!.,;:").lower()


def _legacy_blocks(text: str) -> bool:
    text = _legacy_normalize(text)
    for match in _LEGACY.finditer(text):
        is_form = _LEGACY_IS.match(match.group(0))
        value = _clean(is_form.group("value")) if is_form else None
        if value in _ARTICLES:
            after = _NEXT_WORD.match(text, match.end())
            value = _clean(after.group(1)) if after else None
        if value not in _CONTINUATIONS:
            return True
    return False


def is_secret(normalized: str) -> bool:
    return (
        _legacy_blocks(normalized)
        or bool(_KEYED.search(normalized))
        or bool(_DIGITS.search(_LEGIT.sub(" ", normalized)))
    )


class SensitiveInput(ValueError):
    pass


def guard_model_input(question: str) -> str:
    """Barreira local antes de qualquer envio. Nunca incorporar a entrada no erro."""
    normalized = unicodedata.normalize("NFKC", question)
    normalized = "".join(ch for ch in normalized if unicodedata.category(ch) != "Cf")
    if is_secret(normalized):
        raise SensitiveInput(
            "Não compartilhe senhas, tokens ou códigos. Reformule a pergunta sem esses dados."
        )
    return question
