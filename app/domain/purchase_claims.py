"""Indícios de contradição com a tentativa autorizada (D9), nunca fatos financeiros."""

import re
from collections.abc import Iterator
from dataclasses import dataclass, field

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
# Uma vírgula entre palavras numéricas deve entrar na mesma sequência
# para que o descarte não deixe o grupo seguinte disponível para _MONEY.
_WORD_COMMA = r"(?<=[^\W\d_]) *, *(?=[^\W\d_])"
_SEQUENCE = re.compile(rf"\b{_TOKEN}(?:(?: |{_WORD_COMMA})(?:e )*{_TOKEN})*\b")
_GROUP = re.compile(rf"(?:[0-9]{{1,3}}|{_WORDS})")


_PURCHASE = re.compile(
    r"\b(?:compra|tentativa|pagamento|transa[çc][ãa]o|recusa|paguei|pagar|passei|passar|"
    r"cobraram|gastei|comprei|tentei|valor(?: cobrado)?|aquela|essa|a de|os|total|ao todo|"
    r"custou|deu|totalizou|(?:neg|rejeit|recus|aprov)(?:ou|aram))"
    r"(?: (?:de|dos|por|no valor de|foi(?: de)?|era(?: de)?|os|meus))? *[:=]? *$"
)
_OTHER_VALUE = re.compile(
    r"\b(?:saldo|tinha|tenho|ter|havia|sobr\w+|falt\w+|dispon[ií]vel|cr[eé]dito|limite|taxa|"
    r"desconto|frete|troco|estorno|estornad[ao]|reembolso|cashback|restou|"
    r"uns|umas|cerca|quase|aproximadamente|mais ou menos|por volta|em torno|"
    r"parcelas?|vezes|notas?|itens|item|embalagem|cada(?: \w+)?(?: custou| custa)?)"
    r"(?: (?:de|era|foi|em|é|atual|agora|ainda|só|mais|apenas|dispon[ií]vel))* *[:=]? *$"
    r"|\b\d+ *x(?: de)? *$"
)
# "Soma" e "total" também podem descrever o preço de uma única compra.
_MULTIPLE = r"(?:compras|pagamentos|tentativas|transa[çc][õo]es)\b"
_AGGREGATE = re.compile(
    r"\b(?:somando|somaram|juntando|"
    rf"(?:soma|total|ao todo) (?:\w+ ){{0,3}}{_MULTIPLE}|"
    rf"{_MULTIPLE} (?:deram|custaram|ficaram|junt[ao]s|totalizaram))"
    r"(?: (?!mas\b|e\b|paguei\b|comprei\b)\w+){0,4} *[:=]? *$"
)
_OTHER_UNIT = re.compile(
    r" *(?:%|a (?:mais|menos)\b|cada\b|"
    rf"(?:(?:ao todo|no total) )?(?:em|nas|nos|das|dos) (?:\w+ )?{_MULTIPLE}|"
    r"por (?:item|unidade|parcela)\b|"
    r"(?:(?:de|em|pela|por) )?(?:embalagem|saldo|dispon[ií]veis|na carteira|taxa|frete|"
    r"desconto|troco|juros|cashback|km|kg|litros?|metros?|parcelas?|vezes|dias?)\b)"
)


def _number(value: str) -> int:
    if value[0].isdigit():
        return int(value.replace(".", ""))
    return sum(_VALUES[word] for word in value.split(" e "))


_LEFT = re.compile(rf"\b(?:de|do|da|dos|das|os|a|as|o|por|em|foi|era|{_REAIS})$")
_RIGHT = re.compile(rf"^(?:{_REAIS}|{_CENT}|de|os|a|falhou|passou|foi|custou)\b")


def _unknown_neighbor(before: str, after: str) -> bool:
    # Em “... e <erro> e ...”, olhar além do “e” nos dois lados.
    left = before.rstrip().removesuffix(" e")
    right = after.lstrip().removeprefix("e ")
    if left and left[-1].isalpha() and not (_LEFT.search(left) or _PURCHASE.search(left)):
        return True
    return bool(right and right[0].isalpha() and not _RIGHT.match(right))


# A palavra desconhecida que invalidou o numeral pode separar a sequência
# da unidade. Nunca usar um marcador de outra quantia ou de outra frase.
_MARKED_PREFIX = re.compile(r"r\$ *(?:[^\W\d_]+ (?:e )?)?$")
_MARKED_SUFFIX = re.compile(rf" *(?:(?:e )?[^\W\d_]+ )?(?:{_REAIS}|{_CENT})\b")


def _normalize_sequence(match: re.Match[str]) -> str | None:
    """Descarta a sequência malformada antes que _MONEY possa ler um fragmento."""
    value = match[0]
    before, after = match.string[: match.start()], match.string[match.end() :]
    if re.search(_WORD_COMMA, value):
        return None
    if not any(char.isalpha() for char in value):
        # Só com símbolo e grupo decimal único. Três casas continuam sendo milhar.
        currency = re.search(r"r\$ *$", before)
        if currency and re.fullmatch(r"\d+\.\d{1,2}", value):
            context = before[: currency.start()]
            if (
                _OTHER_VALUE.search(context)
                or _AGGREGATE.search(context)
                or _OTHER_UNIT.match(after)
                or re.match(rf"[-/]\d| *(?:{_REAIS}|{_CENT})\b", after)
                or (context.endswith("ficou ") and re.match(r" mais car[ao]\b", after))
            ):
                return None
            return value.replace(".", ",")
        if currency or re.match(rf" *(?:{_REAIS}|{_CENT})\b", after):
            if not re.fullmatch(rf"{_INTEGER}(?:,\d{{1,2}})?", value):
                return None
        return value
    # Contagens ("três compras") e artigos ("um total") são contexto, não moeda.
    if "mil" not in value and not _MARKED_PREFIX.search(before) and not _MARKED_SUFFIX.match(after):
        return value
    if _unknown_neighbor(before, after):
        return None
    if "mil" not in value.split():
        return value if _GROUP.fullmatch(value) else None
    prefix, _, suffix = value.partition("mil")
    high, low = prefix.strip(), suffix.strip().removeprefix("e ")
    if (high and not _GROUP.fullmatch(high)) or (low and not _GROUP.fullmatch(low)):
        return None
    multiplier = _number(high) if high else 1
    if not multiplier or (low and re.match(rf" *{_CENT}\b", after)):
        return None
    amount = str(multiplier * 1000 + (_number(low) if low else 0))
    if not after.strip(" .!?") and (not before or _PURCHASE.search(before)):
        return amount + " reais"
    return amount


# Uma quantia composta válida já é capturada por inteiro por _MONEY.
# Se restou uma parte solta junto da outra unidade, nenhuma delas é confiável.
_FRAGMENT = r"(?!(?:paguei|gastei|comprei|recebi|sobrou|faltou|mas|mais|menos|de)\b)[\w?]+ "
_DANGLING_CENTS = re.compile(rf"(?: | *, *)(?:{_FRAGMENT}){{1,6}}{_CENT}\b")
_DANGLING_REAIS = re.compile(rf"\b{_REAIS}(?: | *, *)(?:{_FRAGMENT}){{0,5}}$")


def _missing_unit(after: str) -> bool:
    """Sem unidade em “reais e <número>”, não assumir centavos nem truncar."""
    if not after.startswith(" e "):
        return False
    number = _SEQUENCE.match(after, 3)
    return bool(number and not re.match(rf" *(?:{_REAIS}|{_CENT})\b", after[number.end() :]))


@dataclass
class AmountReading:
    values: list[int] = field(default_factory=list)
    unreadable_money: bool = False


def read_amounts(text: str) -> AmountReading:
    """Distingue ausência de valor, valor legível e descarte monetário."""
    reading = AmountReading()

    def normalize(match: re.Match[str]) -> str:
        normalized = _normalize_sequence(match)
        if normalized is not None:
            return normalized
        before, after = match.string[: match.start()], match.string[match.end() :]
        if _MARKED_PREFIX.search(before) or _MARKED_SUFFIX.match(after):
            reading.unreadable_money = True
        return "?"

    text = _SEQUENCE.sub(normalize, " ".join(text.lower().split()))
    for match in _MONEY.finditer(text):
        before, after = text[: match.start()], text[match.end() :]
        unit, fraction = match["unit"], match["decimal"]
        is_cents = bool(unit and re.fullmatch(_CENT, unit))
        if unit and not match["change"]:
            if (is_cents and _DANGLING_REAIS.search(before)) or (
                not is_cents and (_DANGLING_CENTS.match(after) or _missing_unit(after))
            ):
                reading.unreadable_money = True
                continue
        if _OTHER_VALUE.search(before) or _AGGREGATE.search(before) or _OTHER_UNIT.match(after):
            continue
        if before.endswith("ficou ") and re.match(r" mais car[ao]\b", after):
            continue
        if not unit and not match["currency"]:
            if not fraction:
                if not match["whole"][0].isdigit() or not before.endswith(
                    ("compra de ", "tentativa de ")
                ):
                    continue
            elif not (
                _PURCHASE.search(before)
                or re.match(
                    r" *(?:da compra|da tentativa|n[ãa]o pass|no total|ao todo|"
                    r"(?:foi|foram) (?:neg|recus|rejeit|aprov))",
                    after,
                )
                or not (before + after).strip(" .!?")
            ):
                continue
        whole = _number(match["whole"])
        if is_cents:
            reading.values.append(whole)
        elif match["change"]:
            reading.values.append(whole * 100 + _number(match["change"]))
        else:
            reading.values.append(whole * 100 + int((fraction or "").ljust(2, "0")))
    return reading


def purchase_amounts(text: str) -> Iterator[int]:
    return iter(read_amounts(text).values)


_DECLINE = re.compile(r"\b(?:neg|recus|rejeit)(?:ad[ao]|aram|ou)\b")
_APPROVAL = re.compile(r"\baprov(?:ad[ao]|aram|ou)\b")
_REVERSAL = re.compile(
    r"\bestorn(?:ad[ao]|aram|ou)\b|"
    r"\brecebi (?:o |um )?estorno\b|"
    r"\bestorno\b(?: d[ao] (?:compra|pagamento|transa[çc][ãa]o|tentativa))?"
    r"(?: (?:d[aeo]s? )?(?:r\$ *)?\d+(?: reais)?)?"
    r"(?: j[aá])? (?:caiu|entrou|chegou|(?:foi )?"
    r"(?:conclu[ií]do|efetivado|creditado|feito|realizado|processado))\b"
)
_NON_FACTUAL_PREFIX = re.compile(
    r"\b(?:seja|for|nem(?: foi)?|"
    r"(?:falta|precis[ao]|esperando|aguardo|aguardando|quero|desejo|gostaria de)"
    r"(?: (?:a|o|minha|meu))?(?: (?:compra|pagamento|transa[çc][ãa]o|tentativa))? ser|"
    r"(?:quero|desejo|preciso|gostaria de)(?: (?:a|o|minha|meu))?"
    r"(?: compra| pagamento| transa[çc][ãa]o| tentativa)?) $"
)
_UNCONFIRMED = (_DECLINE, _APPROVAL, _REVERSAL)
_OPPOSITE = {
    Status.APPROVED: (_DECLINE, _REVERSAL),
    Status.DECLINED: (_APPROVAL, _REVERSAL),
    Status.PENDING_CONFIRMATION: _UNCONFIRMED,
    Status.EXPIRED: _UNCONFIRMED,
    Status.EXHAUSTED: _UNCONFIRMED,
    # Uma aprovação pode ter precedido o estorno.
    Status.REVERSED: (_DECLINE,),
}
_UNCERTAIN = re.compile(
    r"\b(?:se|talvez|será|seria|fosse|pode|poderia|ou|n[ãa]o|nunca|outr[ao]|anterior)\b"
)
_BELIEF = re.compile(
    r"\b(?:ach(?:ei|o|ava)|pens(?:ei|o|ava)|supus|imagin(?:ei|ava|o)|"
    r"acredit(?:ei|ava|o)|tinha a impress[ãa]o)\b"
)
_PURCHASE_OBJECT = r"(?:compra|tentativa|pagamento|transa[çc][ãa]o|cart[ãa]o)\b"
# Uma inicial maiúscula ou "da/do" também pode indicar um estabelecimento.
# Use apenas sinais positivos de pessoa. Para nomes desconhecidos, confirmar.
_PERSON = (
    r"(?:amig[ao]|colega|irm[ãa]o?|pai|m[ãa]e|filh[ao]|vizinh[ao]|espos[ao]|"
    r"marido|namorad[ao]|prim[ao]|ti[ao]|av[óô]|senhor[a]?|dona)"
)
_THIRD_PARTY = re.compile(
    rf"\b{_PURCHASE_OBJECT} (?:del[ae]s?|d[aeo] (?:(?:meu|minha|uma?|outr[ao]) )?{_PERSON})\b"
    rf"|\b{_PERSON} (?:teve|fez|realizou|tentou) (?:[ao] )?{_PURCHASE_OBJECT}"
)
_OTHER_OBJECT = (
    r"(?:cupom|voucher|empr[ée]stimo|pedido|reembolso|troca|cadastro|"
    r"financiamento|desconto|estorno|cancelamento|devolu[çc][ãa]o)\b"
)
_DIRECT_OTHER = re.compile(rf"(?:(?:[ao]|meu|minha|um|uma) )*{_OTHER_OBJECT}")
_PASSIVE_OTHER = re.compile(
    rf"(?<!do )(?<!da )\b{_OTHER_OBJECT}(?: d[ao] (?:(?:meu|minha) )?{_PURCHASE_OBJECT})?"
    r"(?: (?:foi|está|era|consta como|aparece como))? *$"
)
_CAUSE = re.compile(r"\b(?:p(?:or)? ?q(?:u[eê])?|por qual motivo|por qual raz[ãa]o|motivo d[ao])\b")


def status_conflicts(text: str, status: Status | None) -> bool:
    """Compara afirmações incompatíveis com o ciclo da tentativa."""
    if status is None or status not in _OPPOSITE:
        return False
    # A vírgula decimal e o separador de milhar não encerram uma pergunta.
    text = re.sub(r"(?<=\d)[.,](?=\d)", "", text)
    for clause in re.findall(r"[^.!?;,]+[.!?;,]?", " ".join(text.lower().split())):
        for pattern in _OPPOSITE[status]:
            for assertion in pattern.finditer(clause):
                if _asserted(clause, assertion):
                    return True
    return False


def _asserted(clause: str, assertion: re.Match[str]) -> bool:
    before, after = clause[: assertion.start()], clause[assertion.end() :]
    if assertion[0].endswith(("ada", "ado")) and _NON_FACTUAL_PREFIX.search(before):
        return False
    if _UNCERTAIN.search(before) or _BELIEF.search(before) or " ou " in clause:
        return False
    if _THIRD_PARTY.search(clause):
        return False
    # Sujeito e objeto podem estar implícitos. Só excluir o objeto de
    # outra operação quando ele estiver ligado diretamente ao verbo.
    if _DIRECT_OTHER.match(after.strip()):
        return False
    if not assertion[0].endswith(("ou", "aram")):
        other = _PASSIVE_OTHER.search(before)
        if other and not re.search(_PURCHASE_OBJECT, before[: other.start()]):
            return False
    if not clause.endswith("?") or _CAUSE.search(clause) or " mas " in after:
        return True
    return False
