import re
import unicodedata
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from app.domain.spoken_digits import digit_runs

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
# Depois de "é": artigo opcional, continuação da lista e, no resto da frase, só "?" ou um
# complemento com preposição ou "quando" terminado em "?", sem pontuação interna e sem
# palavra que misture letras e dígitos ("é nova gatinho", "é única: k9x7m2" bloqueiam).
_CONTINUATION_TAIL = re.compile(
    r"(?:(?:a|o|um|uma)\s+)?(?P<word>[^\W\d_]+)"
    r"(?P<rest>\s*\?|\s+(?:d[oae]s?|n[oae]s?|em|por|pel[oa]s?|para|pra|com|a[os]?|à|sem"
    r"|quando)\s[^:;,.!?]*\?)\s*$",
    re.IGNORECASE,
)
_MIXED = re.compile(r"\b(?=\w*\d)(?=\w*[^\W\d_])\w+")


# Palavras que anunciam um segredo, PT e EN. "código" e "chave" só qualificados:
# sozinhos são também código de loja, de erro, chave Pix.
_KEY = (
    r"(?:senhas?|passwords?|passwd|pswd|pwd|psw|passphrase|passcode|palavra[ -]passe"
    r"|authorization|tokens?|jwt|segredos?|secrets?"
    r"|credencia(?:l|is)|(?:api|access|secret|private)[_ -]?keys?|otp|pin|cvv"
    r"|chave (?:de )?(?:acesso|sess[aã]o|api|secreta|privada)"
    r"|c[oó]d(?:igo|\.)? (?:d[eo] )?(?:confirma[cç][aã]o|acesso|verifica[cç][aã]o|seguran[cç]a"
    r"|ativa[cç][aã]o|autoriza[cç][aã]o|login|sms))(?!\w)"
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

# Finalidade curta antes de atribuição explícita. Não atravessar pontuação
# nem ampliar conectores fracos de perguntas sobre o uso da credencial.
_PURPOSE = r"(?:\s+(?:para|pra)(?:\s+[^\W\d_]+){1,4})?"
_KEYED = re.compile(
    r"\bbearer\s+[\w.~/+=-]+"
    rf"|\b{_KEY}{_FILL}{_PURPOSE}\s*[:=]\s*\S+"
    rf"|\b{_KEY}{_FILL}{_WEAK}\s+['\"“”‘’]\S+?['\"“”‘’]"
    rf"|\b{_KEY}{_FILL}{_WEAK}\s+{_VALUE}"
    rf"|\b{_KEY}{_FILL}\s*[,;]\s*{_VALUE}"
    rf"|{_VALUE}\s+(?:[ée]|eh|is)\s+(?:(?:a|o|the)\s+)?(?:(?:minha|meu|my)\s+)?{_KEY}"
    r"|\beyJ[\w-]*\.[\w-]+\.[\w-]+"
    r"|\bsk[-_][\w-]{8,}",
    re.IGNORECASE,
)
# Só com valor que tem cara de segredo: "minha senha continua x", "o código que recebi foi x".
_KEYED_VALUE = re.compile(
    rf"\b{_KEY}{_FILL}\s*[-–—→>|/(\[]{{1,2}}\s*{_VALUE}(?!\s*reais)"
    rf"|\b{_KEY}{_FILL}\s+(?:foi|era|continua|segue|est[aá]|t[aá])\s+{_VALUE}"
    rf"|\b(?:{_KEY}|c[oó]digo)\s+que(?:\s+[^\W\d_]+){{1,3}}\s+(?:[ée]|eh|foi|era|is)\s+{_VALUE}",
    re.IGNORECASE,
)
# Atribuição em nome composto: access_token=, "password":, clientSecret:. Com ":" o nome precisa
# estar separado, para "resenha:" não virar senha.
_ASSIGNED = re.compile(
    rf"(?:\b|_)(?:{_KEY}|\w*(?:password|passwd|pwd))[\"']?\s*[:=]\s*\S"
    # Nomes curtos também abrem pergunta ("2FA: é obrigatória?"): com ":" exigem valor com dígito.
    rf"|(?:\b|_)(?:pass|pw|2fa|mfa)[\"']?\s*(?:=\s*\S|:\s*[\"']?{_VALUE})"
    r"|(?:password|passwd|pwd|pass|secret|senha|token|api_?key)\d*[\"']?\s*=\s*\S"
    r"|(?-i:[a-z](?:Password|Secret|Token|Senha|(?:Api|Access|Private)Key))[\"']?\s*:\s*\S",
    re.IGNORECASE,
)
# Formatos públicos que são credencial mesmo sem anúncio.
_KNOWN_FORMAT = re.compile(
    r"://[^\s/:@]+:[^\s/@]+@"
    r"|\b(?:gh[pousr]_|github_pat_|glpat-|xox[abps]-|AKIA|AIza)[\w-]{8,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY"
    r"|\bbasic\s+(?=\S*[\d=])[\w+/]{12,}={0,2}",
    re.IGNORECASE,
)
# Quem dita um código costuma dizer só "código". O de loja, erro ou produto não é credencial.
_MENTION = re.compile(
    rf"\b(?:{_KEY}|2fa|mfa|(?:c[oó]digo|code)(?!\w)(?!\s+d[aeo]s?\s+(?:loja|erro|produto|barras|compra"
    r"|pedido|cliente|estabelecimento|categoria|rastreio|mercado|restaurante|posto)))",
    re.IGNORECASE,
)
_ANNOUNCED = re.compile(rf"\b(?:{_KEY}|c[oó]digo){_FILL}{_WEAK}\s*[:=,-]?\s*$", re.IGNORECASE)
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


def _is_continuation(text: str, start: int) -> bool:
    tail = _CONTINUATION_TAIL.match(text, start)
    return (
        tail is not None
        and tail.group("word").lower() in _CONTINUATIONS
        and not _MIXED.search(tail.group("rest"))
    )


def _legacy_blocks(text: str) -> bool:
    text = _legacy_normalize(text)
    for match in _LEGACY.finditer(text):
        is_form = _LEGACY_IS.match(match.group(0))
        if not is_form or not _is_continuation(text, match.start() + is_form.start("value")):
            return True
    return False


def _dictated(text: str) -> bool:
    """Código dito dígito a dígito, por extenso ou com separador incomum."""
    mentioned = bool(_MENTION.search(text))
    for run in digit_runs(text):
        if run.counted:
            continue
        if not run.spelled:
            # Só algarismos: "dias 3, 4, 5 e 6" é lista, "6 | 1 | 8 | 3" não.
            if mentioned and run.groups >= 4 and not run.listed:
                return True
            continue
        if run.single and run.groups >= (3 if mentioned else 6):
            return True
        # "vinte e cinco noventa" também é preço: dezenas só contam logo depois do anúncio.
        if run.digits >= 4 and _ANNOUNCED.search(text[: run.start]):
            return True
    return False


def is_secret(normalized: str) -> bool:
    return (
        _legacy_blocks(normalized)
        or any(rule.search(normalized) for rule in (_KEYED, _KEYED_VALUE, _ASSIGNED, _KNOWN_FORMAT))
        or _dictated(normalized)
        or bool(_DIGITS.search(_LEGIT.sub(" ", normalized)))
    )


class SensitiveInput(ValueError):
    pass


def _visible(text: str) -> str:
    return "".join(ch for ch in text if unicodedata.category(ch) != "Cf")


_PLACEHOLDER = re.compile(r"(\{\{[A-Z_]+\}\})")
_CORE = re.compile(r"[^\s()\[\]{}\"'“”‘’,;:!?]+(?:[,;:!?][^\s()\[\]{}\"'“”‘’,;:!?]+)*")
_PLAIN_NUMBER = re.compile(
    rf"(?:19|20)\d{{2}}|\d{{1,3}}(?:\.\d{{3}})*,\d{{1,2}}|\d+%|{_DURATION}"
    r"|\d{1,2}(?:[ºªoax]|h\d{0,2})|v\d{1,2}",
    re.IGNORECASE,
)


def _opaque(core: str) -> bool:
    """Tem cara de identificador ou segredo, e não de palavra, data, hora, preço ou ano."""
    if _PLAIN_NUMBER.fullmatch(core) or _LEGIT.fullmatch(core):
        return False
    digits = sum(ch.isdigit() for ch in core)
    letters = any(ch.isalpha() for ch in core)
    if re.search(r"[^\W_][#@$%*_=]+[^\W_]", core):
        return True
    return digits >= 4 or (digits > 0 and letters and len(core) > 2)


def mask_opaque(text: str) -> str:
    """Segunda camada: o que a barreira não reconheceu e tem cara de segredo vira {{ID}}.

    Não decide se é credencial. Palavra comum usada como senha continua passando.
    """

    def mask_core(match: re.Match[str]) -> str:
        core = match.group(0)
        end = len(core.rstrip("."))
        return "{{ID}}" + core[end:] if _opaque(core[:end]) else core

    parts = _PLACEHOLDER.split(_visible(text))
    for index in range(0, len(parts), 2):
        part = parts[index]
        for run in reversed(list(digit_runs(part))):
            if run.single and run.groups >= 4 and (run.spelled or not run.listed):
                part = part[: run.start] + "{{ID}}" + part[run.end :]
        pieces = _PLACEHOLDER.split(part)
        pieces[::2] = [_CORE.sub(mask_core, piece) for piece in pieces[::2]]
        parts[index] = "".join(pieces)
    return "".join(parts)


def guard_model_input(question: str) -> str:
    """Barreira local antes de qualquer envio. Nunca incorporar a entrada no erro."""
    normalized = _visible(unicodedata.normalize("NFKC", question))
    if is_secret(normalized):
        raise SensitiveInput(
            "Não compartilhe senhas, tokens ou códigos. Reformule a pergunta sem esses dados."
        )
    return question
