"""Indícios de contradição com a tentativa autorizada (D9), nunca fatos financeiros."""

import re
from collections.abc import Iterator

from app.domain.models import Status

_SMALL = (
    "zero um dois três quatro cinco seis sete oito nove dez onze doze "
    "treze quatorze quinze dezesseis dezessete dezoito dezenove"
).split()
_TENS = "vinte trinta quarenta cinquenta sessenta setenta oitenta noventa".split()
_HUNDREDS = (
    "cento duzentos trezentos quatrocentos quinhentos seiscentos setecentos oitocentos novecentos"
).split()
_VALUES = {
    **{word: i for i, word in enumerate(_SMALL)},
    **{word: i * 10 for i, word in enumerate(_TENS, 2)},
    **{word: i * 100 for i, word in enumerate(_HUNDREDS, 1)},
    "tres": 3,
    "catorze": 14,
    "cem": 100,
}

# Grupos de até 999. Centavos são unidades inteiras, não decimais.
_ONE = "|".join([*_SMALL[1:10], "tres"])
_UNDER_100 = rf"(?:(?:{'|'.join(_TENS)})(?: e (?:{_ONE}))?|{'|'.join(_SMALL)}|tres|catorze)"
_WORDS = rf"(?:cem|(?:{'|'.join(_HUNDREDS)})(?: e {_UNDER_100})?|{_UNDER_100})"


def _unit_pattern(*units: str) -> str:
    """Aceita uma transposição adjacente ou uma omissão interna em unidades longas."""
    spellings = set(units)
    for unit in units:
        for i in range(len(unit) - 1):
            spellings.add(unit[:i] + unit[i + 1] + unit[i] + unit[i + 2 :])
            if len(unit) >= 7 and i > 0:
                spellings.add(unit[:i] + unit[i + 1 :])
    return "(?:" + "|".join(sorted(spellings)) + ")"


_REAIS = _unit_pattern("real", "reais")
_CENT = _unit_pattern("centavo", "centavos")
_INTEGER = r"\d+(?:\.\d{3})*"
_MONEY = re.compile(
    rf"(?<![\w.,])(?P<currency>r\$ *)?"
    rf"(?P<whole>{_INTEGER}|{_WORDS})(?:,(?P<decimal>\d{{1,2}}))?"
    rf"(?!\w|[.,]\d|[-/]\d)"
    rf"(?: *(?P<unit>{_REAIS}|{_CENT})\b"
    rf"(?: (?:e )?(?P<change>\d{{1,2}}|{_UNDER_100}) *{_CENT}\b)?)?"
)
# Consuma toda a sequência antes de validar os grupos. Assim, um milhar
# inválido não expõe seu prefixo ou sufixo como uma segunda quantia.
_TOKEN = (
    rf"(?:\d+(?:[.,]\d+)*(?:mil)?|{'|'.join(_VALUES)}|mil|milh[ãa]o|milh[oõ]es|"
    r"mei[oa]|pouc[oa]s|tant[oa]s|alguns|algumas)"
)
_SEQUENCE = re.compile(rf"\b{_TOKEN}(?: (?:e )*{_TOKEN})*\b")
_GROUP = re.compile(rf"(?:[0-9]{{1,3}}|{_WORDS})")


def _thousands(match: re.Match[str]) -> str:
    value = match[0]
    if "mil" not in value:
        return value
    if "mil" not in value.split():
        return "?"
    prefix, _, suffix = value.partition("mil")
    high, low = prefix.strip(), suffix.strip().removeprefix("e ")
    if (high and not _GROUP.fullmatch(high)) or (low and not _GROUP.fullmatch(low)):
        return "?"
    multiplier = _number(high) if high else 1
    if not multiplier:
        return "?"
    before, after = match.string[: match.start()], match.string[match.end() :]
    if low and re.match(rf" *{_CENT}\b", after):
        # Sem a unidade de reais, a escala do último grupo é ambígua.
        return "?"
    amount = str(multiplier * 1000 + (_number(low) if low else 0))
    if not after.strip(" .!?") and (not before or _PURCHASE.search(before)):
        return amount + " reais"
    return amount


_PURCHASE = re.compile(
    r"\b(?:compra|tentativa|pagamento|transa[çc][ãa]o|recusa|paguei|pagar|passei|passar|"
    r"cobraram|gastei|comprei|tentei|valor|aquela|essa|a de|os)"
    r"(?: (?:de|dos|por|no valor de|foi de|era de|os))? *[:=]? *$"
)
_OTHER_VALUE = re.compile(
    r"\b(?:saldo|tinha|tenho|ter|havia|sobr\w+|falt\w+|dispon[ií]vel|cr[eé]dito|limite|taxa|"
    r"desconto|frete|troco|estorno|estornad[ao]|reembolso|cashback|restou|"
    r"uns|umas|cerca|quase|aproximadamente|mais ou menos|por volta|em torno|"
    r"parcelas?|vezes|notas?|itens|item|embalagem|cada(?: \w+)?(?: custou| custa)?)"
    r"(?: (?:de|era|foi|em|é|atual|agora|ainda|só|mais|apenas|dispon[ií]vel))* *[:=]? *$"
    r"|\b\d+ *x(?: de)? *$"
)
# Totais podem incluir um complemento intercalado, como o número de compras.
_AGGREGATE = re.compile(
    r"\b(?:total|soma|somando|somaram|juntando|ao todo|"
    r"(?:compras|pagamentos|tentativas|transa[çc][õo]es) (?:deram|custaram|ficaram|junt[ao]s))"
    r"(?: (?!mas\b|e\b|paguei\b|comprei\b)\w+){0,6} *[:=]? *$"
)
_OTHER_UNIT = re.compile(
    r" *(?:%|a (?:mais|menos)\b|cada\b|ao todo\b|no total\b|"
    r"(?:em|nas|nos) (?:\w+ )?(?:compras|pagamentos|tentativas|transa[çc][õo]es)\b|"
    r"por (?:item|unidade|parcela)\b|"
    r"(?:(?:de|em|pela|por) )?(?:embalagem|saldo|dispon[ií]veis|na carteira|taxa|frete|"
    r"desconto|troco|juros|cashback|km|kg|litros?|metros?|parcelas?|vezes|dias?)\b)"
)


def _number(value: str) -> int:
    if value[0].isdigit():
        return int(value.replace(".", ""))
    return sum(_VALUES[word] for word in value.split(" e "))


def purchase_amounts(text: str) -> Iterator[int]:
    """Só vincula decimal sem moeda à compra por contexto ou como valor isolado."""
    text = " ".join(text.lower().split())
    if "mil" in text:
        text = _SEQUENCE.sub(_thousands, text)
    for match in _MONEY.finditer(text):
        before, after = text[: match.start()], text[match.end() :]
        if _OTHER_VALUE.search(before) or _AGGREGATE.search(before) or _OTHER_UNIT.match(after):
            continue
        unit, fraction = match["unit"], match["decimal"]
        if not unit and not match["currency"]:
            if not fraction:
                if not match["whole"][0].isdigit() or not before.endswith(
                    ("compra de ", "tentativa de ")
                ):
                    continue
            elif not (
                _PURCHASE.search(before)
                or re.match(
                    r" *(?:da compra|da tentativa|n[ãa]o pass|"
                    r"(?:foi|foram) (?:neg|recus|rejeit|aprov))",
                    after,
                )
                or not (before + after).strip(" .!?")
            ):
                continue
        whole = _number(match["whole"])
        if unit and re.fullmatch(_CENT, unit):
            yield whole
        elif match["change"]:
            yield whole * 100 + _number(match["change"])
        else:
            yield whole * 100 + int((fraction or "").ljust(2, "0"))


_OPPOSITE = {
    Status.APPROVED: re.compile(r"\b(?:neg|recus|rejeit)(?:ad[ao]|aram|ou)\b"),
    Status.DECLINED: re.compile(r"\baprov(?:ad[ao]|aram|ou)\b"),
}
_UNCERTAIN = re.compile(
    r"\b(?:se|talvez|será|seria|fosse|pode|poderia|ou|n[ãa]o|nunca|outr[ao]|anterior)\b"
)
_BELIEF = re.compile(
    r"\b(?:ach(?:ei|o|ava)|pens(?:ei|o|ava)|supus|imagin(?:ei|ava|o)|"
    r"acredit(?:ei|ava|o)|tinha a impress[ãa]o)\b"
)
_THIRD_PARTY = re.compile(
    r"\b(?:d?el[ae]s?|seu|sua|d[oa]s? (?:meu|minha)|"
    r"(?:meu|minha) \w+ (?:teve|fez|disse|tentou))\b"
)
_PURCHASE_OBJECT = r"(?:compra|tentativa|pagamento|transa[çc][ãa]o|cart[ãa]o)\b"
_POSSESSIVE = re.compile(rf"\b{_PURCHASE_OBJECT} (?:da|do) \w+")
_DIRECT_OBJECT = re.compile(rf"(?:(?:[oa]|meu|minha|ess[ae]|est[ae]) )*{_PURCHASE_OBJECT}")
_SUBJECT = re.compile(rf"(?<!da )(?<!do )(?<!da minha )(?<!do meu )\b{_PURCHASE_OBJECT}")
_IMPLICIT = re.compile(
    r"(?:(?:por ?que|por qual motivo) )?(?:foi|era|consta como|aparece como|"
    r"(?:\w+ ){0,4}(?:diz|disse|mostra|informou) que foi)?"
)
_CAUSE = re.compile(r"\b(?:por ?qu[eê]|por qual motivo|por qual raz[ãa]o|motivo d[ao])\b")


def status_conflicts(text: str, status: Status | None) -> bool:
    """Só aprovação e recusa são opostas. Perguntar pelo estado não o afirma."""
    if status is None or status not in _OPPOSITE:
        return False
    # A vírgula decimal e o separador de milhar não encerram uma pergunta.
    text = re.sub(r"(?<=\d)[.,](?=\d)", "", text.lower())
    for clause in re.findall(r"[^.!?;,]+[.!?;,]?", " ".join(text.split())):
        assertion = _OPPOSITE[status].search(clause)
        if not assertion:
            continue
        before, after = clause[: assertion.start()], clause[assertion.end() :]
        if _UNCERTAIN.search(before) or _BELIEF.search(before) or " ou " in clause:
            continue
        if _THIRD_PARTY.search(clause) or _POSSESSIVE.search(clause):
            continue
        tail = after.strip(" .!?;,")
        if assertion[0].endswith(("ou", "aram")):
            # Na voz ativa, o objeto direto é o que foi aceito ou recusado.
            if not _DIRECT_OBJECT.match(tail):
                continue
        elif not _SUBJECT.search(before) and not _DIRECT_OBJECT.match(tail):
            if not _IMPLICIT.fullmatch(before.strip()):
                continue
            if tail and not re.match(r"(?:n[oa]|por|em|e|se|mas|agora|ontem|hoje)\b", tail):
                continue
        if not clause.endswith("?") or _CAUSE.search(clause):
            return True
    return False
