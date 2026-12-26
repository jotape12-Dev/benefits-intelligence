"""Sequências de dígitos ditadas: "três oito um seis", "3 oito 1", "6 | 1 | 8 | 3"."""

import re
from collections.abc import Iterator
from dataclasses import dataclass

# "uma" e "duas" ficam fora: contam coisas ("duas vezes"), ninguém dita código no feminino.
_UNIT = (
    r"(?:zero|um|dois|tr[eê]s|quatro|cinco|seis|meia|sete|oito|nove"
    r"|one|two|three|four|five|six|seven|eight|nine)"
)
_TEEN = r"(?:dez|onze|doze|treze|[qc]u?atorze|quinze|dez[ea]sseis|dez[ea]ssete|dezoito|dez[ea]nove)"
_TEN = r"(?:vinte|trinta|quarenta|cinquenta|sessenta|setenta|oitenta|noventa)"
_HUNDRED = r"(?:cem|cento|(?:duz|trez)entos|quinhentos|(?:quatro|seis|sete|oito|nove)centos)"
_BELOW_100 = rf"(?:{_TEN}(?:\s+e\s+{_UNIT})?|{_TEEN}|{_UNIT})"
# Um número inteiro por grupo: "cento e vinte e cinco" é um valor, não três dígitos.
_GROUP = rf"(?<!\w)(?:{_HUNDRED}(?:\s+e\s+{_BELOW_100})?|{_BELOW_100}|\d)(?!\w)"
_SEPARATOR = r"(?:[,;]?\s+e\s+|[^\w]{1,3})"
_RUN = re.compile(rf"{_GROUP}(?:{_SEPARATOR}{_GROUP})+", re.IGNORECASE)
_GROUPS = re.compile(_GROUP, re.IGNORECASE)
_SINGLE = re.compile(rf"(?:{_UNIT}|\d)", re.IGNORECASE)
# "três, quatro, cinco vezes" conta; não dita.
_COUNTED = re.compile(
    r"\s+(?:vez(?:es)?|reais|centavos|mil|minutos?|segundos?|horas?|dias?|semanas?|m[eê]s(?:es)?"
    r"|anos?|d[ií]gitos?|n[uú]meros?|caracteres|letras?|compras?|tentativas?|parcelas?|pessoas?"
    r"|lojas?|itens|por cento)\b",
    re.IGNORECASE,
)
# "dias 3, 4, 5 e 6", "compras de 5, 8 e 7", "paguei 5, 8 e 7": o que vem antes diz o que é a lista.
_NAMED_LIST = re.compile(
    r"\b(?:dias?|m[eê]s(?:es)?|semanas?|anos?|compras?|tentativas?|parcelas?|lojas?|itens|valores"
    r"|p[aá]ginas?|linhas?|regras?|op[cç][oõ]es|[aà]s|paguei|gastei|cobrou|cobraram)"
    r"(?:\s+(?:de|foram|s[aã]o))?\s*:?\s*$",
    re.IGNORECASE,
)


def counted(text: str, end: int) -> bool:
    return bool(_COUNTED.match(text, end))


def named_list(text: str, start: int) -> bool:
    return bool(_NAMED_LIST.search(text[max(0, start - 40) : start]))


@dataclass(frozen=True, slots=True)
class Run:
    start: int
    end: int
    groups: int
    digits: int
    single: bool  # cada grupo é um dígito
    spelled: bool  # há ao menos um número por extenso
    listed: bool  # separada por vírgula ou "e", como numa enumeração
    counted: bool  # seguida do que está sendo contado
    named: bool  # precedida do que a lista enumera


def _size(group: str) -> int:
    if _SINGLE.fullmatch(group):
        return 1
    return 3 if re.match(_HUNDRED, group, re.IGNORECASE) else 2


def digit_runs(text: str) -> Iterator[Run]:
    for match in _RUN.finditer(text):
        run = match.group(0)
        groups = _GROUPS.findall(run)
        sizes = [_size(group) for group in groups]
        between = _GROUPS.sub("", run)
        spelled = any(not group.isdigit() for group in groups)
        yield Run(
            start=match.start(),
            end=match.end(),
            groups=len(groups),
            digits=sum(sizes),
            single=set(sizes) == {1},
            spelled=spelled,
            listed=bool(re.search(r"[,;e]", between, re.IGNORECASE)),
            counted=(len(groups) <= 3 or not spelled) and counted(text, match.end()),
            named=named_list(text, match.start()),
        )
