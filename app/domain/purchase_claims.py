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

# Quantidades por extenso até 999. Centavos são unidades inteiras, não decimais.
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
_PURCHASE = re.compile(
    r"\b(?:compra|tentativa|pagamento|transa[çc][ãa]o|recusa|paguei|pagar|passei|passar|"
    r"cobraram|gastei|comprei|tentei|valor|aquela|essa|a de|os)"
    r"(?: (?:de|dos|por|no valor de|foi de|era de|os))? *[:=]? *$"
)
_OTHER_VALUE = re.compile(
    r"\b(?:saldo|tinha|tenho|ter|havia|sobr\w+|falt\w+|dispon[ií]vel|cr[eé]dito|limite|taxa|"
    r"desconto|frete|troco|estorno|estornad[ao]|reembolso|cashback|restou)"
    r"(?: (?:de|era|foi|em|é|atual|agora|ainda|só|mais|apenas|dispon[ií]vel))* *[:=]? *$"
)
_OTHER_UNIT = re.compile(
    r" *(?:%|(?:(?:de|em) )?(?:saldo|dispon[ií]veis|na carteira|taxa|frete|desconto|troco|"
    r"juros|cashback|km|kg|litros?|metros?|parcelas?|vezes|dias?)\b)"
)


def _number(value: str) -> int:
    if value[0].isdigit():
        return int(value.replace(".", ""))
    return sum(_VALUES[word] for word in value.split(" e "))


def purchase_amounts(text: str) -> Iterator[int]:
    """Só vincula decimal sem moeda à compra por contexto ou como valor isolado."""
    text = " ".join(text.lower().split())
    for match in _MONEY.finditer(text):
        before, after = text[: match.start()], text[match.end() :]
        if _OTHER_VALUE.search(before) or _OTHER_UNIT.match(after):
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
_OTHER_SUBJECT = re.compile(
    r"\b(?:estorno|reembolso|cancelamento|contesta[çc][ãa]o|cadastro|limite|solicita[çc][ãa]o)\b"
)
_CAUSE = re.compile(r"\b(?:por ?qu[eê]|por qual motivo|por qual raz[ãa]o|motivo d[ao])\b")


def status_conflicts(text: str, status: Status | None) -> bool:
    """Só aprovação e recusa são opostas. Perguntar pelo estado não o afirma."""
    if status is None or status not in _OPPOSITE:
        return False
    # A vírgula decimal e o separador de milhar não encerram uma pergunta.
    text = re.sub(r"(?<=\d)[.,](?=\d)", "", text.lower())
    for clause in re.findall(r"[^.!?;,]+[.!?;,]?", text):
        assertion = _OPPOSITE[status].search(clause)
        if not assertion:
            continue
        before, after = clause[: assertion.start()], clause[assertion.end() :]
        subject = re.sub(r"^ *(?:(?:o|a|meu|minha) )?", "", after)
        if _OTHER_SUBJECT.search(before) or _OTHER_SUBJECT.match(subject):
            continue
        if _UNCERTAIN.search(before) or " ou " in clause:
            continue
        if not clause.endswith("?") or _CAUSE.search(clause):
            return True
    return False
