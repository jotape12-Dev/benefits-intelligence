import re
import unicodedata
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from app.domain.spoken_digits import counted, digit_runs, named_list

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
    r"|credencia(?:l|is)|(?:api|access|secret|private)[_ -]?keys?"
    r"|otp|pin|cvv|cvc|(?:palavra|resposta) secreta"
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
    rf"\b(?:{_KEY}|2fa|mfa|(?:c[oó]digos?|code)(?!\w)(?!\s+d[aeo]s?\s+(?:loja|erro|produto|barras|compra"
    r"|pedido|cliente|estabelecimento|categoria|rastreio|mercado|restaurante|posto)))",
    re.IGNORECASE,
)
_ANNOUNCED = re.compile(rf"\b(?:{_KEY}|c[oó]digo){_FILL}{_WEAK}\s*[:=,-]?\s*$", re.IGNORECASE)
# O que liga o anúncio a uma lista: "código que chegou é", "código veio assim:", "codigo e".
_LEADS = re.compile(
    rf"{_MENTION.pattern}(?P<between>(?:[\s,:=\"'(–-]+[^\W\d_]+){{0,6}})[\s,:=\"'(–-]*$",
    re.IGNORECASE,
)
_LINKS = frozenset(
    "é e eh is foi era seria fica veio chegou recebi digitei informei coloquei assim aqui".split()
)
_LED_BACK = re.compile(
    rf"\s*,?\s*(?:é|eh|is|foi|era)\s+(?:(?:a|o|the)\s+)?(?:(?:minha|meu|my)\s+)?{_MENTION.pattern}",
    re.IGNORECASE,
)
_NUMBER_LIST = re.compile(
    r"(?<![\w.,/])\d{1,4}(?:(?:[,;]?\s+e\s+|[\s,;.–-]{1,3})(?:(?:depois|a|o)\s+)?\d{1,4})+(?![\w/]|[.,]\d)",
    re.IGNORECASE,
)
_PRICE = re.compile(r"(?<![\d,])\d+,\d{2}(?![\d,])")
_CARD_CODE = re.compile(
    rf"\b(?:cvv2?|cvc2?|c[oó]digo (?:(?:de )?seguran[cç]a|do cart[aã]o))"
    rf"{_FILL}{_WEAK}\s*[:=,-]?\s*\d{{3}}(?!\w)"
    r"|(?<!\w)\d{3}\s+(?:é|eh|is)\s+(?:o\s+)?(?:meu\s+)?cv[vc]\b",
    re.IGNORECASE,
)
# "senha da conta é rex": afirmação que termina na palavra. Pergunta e adjetivo comum não contam.
_PLAIN_WORD = re.compile(
    rf"\b{_KEY}{_FILL}\s+(?:é|eh)\s+(?:(?:a|o)\s+)?(?P<word>[^\W\d_]+)\s*(?:[.,;!]|$)",
    re.IGNORECASE,
)
_DESCRIBES = re.compile(
    r"\w+(?:[aiu]d[ao]s?|[oó]ri[ao]s?|[aáií]vel|ente|ante|iv[ao])"
    r"|frac[ao]|fortes?|long[ao]|curt[ao]|f[aá]cil|dif[ií]cil|ruim|bo[am]|cert[ao]|errad[ao]"
    r"|sms|e-?mail|ess[ae]|est[ae]|ela|ele|minha|meu|padr[aã]o|simples|num[eé]ric[ao]|outr[ao]",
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


def _dictated_list(text: str) -> bool:
    """Algarismos em lista ligados ao anúncio: "o código é 4, 9, 2 e 1", "o otp é 580 e 371"."""
    text = _PRICE.sub("§", _LEGIT.sub("§", text))
    for match in _NUMBER_LIST.finditer(text):
        sizes = [len(number) for number in re.findall(r"\d+", match.group(0))]
        if len(sizes) < 3 and sum(sizes) < 4:
            continue
        if counted(text, match.end()) or re.match(r"\s+ou\b", text[match.end() :], re.IGNORECASE):
            continue
        if _LED_BACK.match(text, match.end()) and not named_list(text, match.start()):
            return True
        lead = _LEADS.search(text[: match.start()])
        if lead:
            words = re.findall(r"[^\W\d_]+", lead.group("between").lower())
            while words and words[-1] in ("a", "o"):
                words.pop()
            if not words or words[-1] in _LINKS:
                return True
    return False


def _plain_word(text: str) -> bool:
    return any(
        match.group("word").lower() not in _CONTINUATIONS
        and not _DESCRIBES.fullmatch(match.group("word"))
        for match in _PLAIN_WORD.finditer(text)
    )


def _dictated(text: str) -> bool:
    """Código dito dígito a dígito, por extenso ou com separador incomum."""
    mentioned = bool(_MENTION.search(text))
    for run in digit_runs(text):
        if run.counted:
            continue
        if not run.spelled:
            # Só algarismos: "6 | 1 | 8 | 3" basta; com vírgula ou "e", ver `_dictated_list`.
            if mentioned and run.groups >= 4 and not run.listed and not run.named:
                return True
            continue
        announced = bool(_ANNOUNCED.search(text[: run.start]))
        # "um, dois, três pães" longe do anúncio é contagem: três só bastam ditados ou anunciados.
        needed = 6 if not mentioned else 4 if run.listed and not announced else 3
        if run.single and run.groups >= needed:
            return True
        # "vinte e cinco noventa" também é preço: dezenas só contam logo depois do anúncio.
        if run.digits >= 4 and announced:
            return True
    return False


def is_secret(normalized: str) -> bool:
    return (
        _legacy_blocks(normalized)
        or any(rule.search(normalized) for rule in (_KEYED, _KEYED_VALUE, _ASSIGNED, _KNOWN_FORMAT))
        or bool(_CARD_CODE.search(normalized))
        or _dictated(normalized)
        or _dictated_list(normalized)
        or _plain_word(normalized)
        or bool(_DIGITS.search(_LEGIT.sub(" ", normalized)))
    )


class SensitiveInput(ValueError):
    pass


def _visible(text: str) -> str:
    return "".join(ch for ch in text if unicodedata.category(ch) != "Cf")


_PLACEHOLDER = re.compile(r"(\{\{[A-Z_]+\}\})")
_CORE = re.compile(r"[^\s()\[\]{}\"'“”‘’,;:!?]+(?:[,;:!?][^\s()\[\]{}\"'“”‘’,;:!?]+)*")
_PLAIN_NUMBER = re.compile(
    rf"(?:19|20)\d{{2}}|\d{{1,3}}(?:\.\d{{3}})*,\d{{1,2}}|\d+,\d{{2}}|\d+%|{_DURATION}"
    r"|\d{1,2}/(?:19|20)\d{2}|\d{1,3}(?:kg|g|ml|l|km)"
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
            if run.single and run.groups >= 4 and not (run.counted or run.named):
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
