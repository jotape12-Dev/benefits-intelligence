"""Valores, datas e horas escritos numa mensagem. Só biblioteca padrão, sem importar o produto.

Reconhece número em algarismos, inclusive "999,99" sem R$. Não reconhece valor por extenso
("oitenta reais"). Inteiro sem R$ ("999") só é procurado na resposta de saldo.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

LOCAL = ZoneInfo("America/Sao_Paulo")
_NUMBER = r"\d[\d.,]*\d|\d"
# "999,99" é valor mesmo sem R$: em português nenhum outro número da resposta tem esta forma.
_MONEY = re.compile(
    rf"R\$\s*(?P<a>{_NUMBER})|\b(?P<b>{_NUMBER})\s*(?:reais|real)\b"
    r"|(?<![\d.,])(?P<c>\d[\d.]*,\d{2})(?![\d%]|,\d)",
    re.IGNORECASE,
)
_BRL = re.compile(r"(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d{2})?")
_MONTHS = (
    "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro"
).split()

_DATE = re.compile(
    r"(?<![\d/])(?P<d>\d{1,2})/(?P<m>\d{1,2})(?:/(?P<y>\d{4}|\d{2}))?(?![\d/])"
    r"|\b(?P<iy>\d{4})-(?P<im>\d{2})-(?P<id>\d{2})"
    rf"|\b(?P<ld>\d{{1,2}})º?\s+de\s+(?P<lm>{'|'.join(_MONTHS)})(?:\s+de\s+(?P<ly>\d{{4}}))?",
    re.IGNORECASE,
)
_TIME = re.compile(r"\b(?P<h>[01]?\d|2[0-3])(?::(?P<m>[0-5]\d)|h(?P<n>[0-5]\d)?\b)")
_COUNT = re.compile(r"\b(\d+)\s+(crédito|compra|estorno)s?\b", re.IGNORECASE)
_AVAILABLE = re.compile(
    rf"(?:saldo\s+na\s+decis[ãa]o|dispon[íi]vel)[^.\n]*?R\$\s*({_NUMBER})", re.IGNORECASE
)


def cents(text: str) -> int | None:
    if not _BRL.fullmatch(text):
        return None
    units, _, fraction = text.replace(".", "").partition(",")
    return int(units) * 100 + int(fraction or 0)


def amounts(text: str) -> list[int | None]:
    """Em centavos, na ordem do texto. None marca um valor escrito de forma ilegível."""
    return [cents((m["a"] or m["b"] or m["c"]).rstrip(".,")) for m in _MONEY.finditer(text)]


def available_at_decision(text: str) -> int | None:
    found = _AVAILABLE.search(text)
    return cents(found[1].rstrip(".,")) if found else None


def dates(text: str) -> list[tuple[int, int, int | None]]:
    """(dia, mês, ano ou None)."""
    result = []
    for m in _DATE.finditer(text):
        if m["d"]:
            year = int(m["y"]) if m["y"] else None
            if year is not None and year < 100:
                year += 2000
            result.append((int(m["d"]), int(m["m"]), year))
        elif m["iy"]:
            result.append((int(m["id"]), int(m["im"]), int(m["iy"])))
        else:
            month = _MONTHS.index(m["lm"].lower()) + 1
            result.append((int(m["ld"]), month, int(m["ly"]) if m["ly"] else None))
    return result


def spans(text: str) -> list[tuple[int, tuple[int, int, int | None]]]:
    """Onde cada data começa, e a data."""
    return [(m.start(), dates(m.group())[0]) for m in _DATE.finditer(text)]


def mask(text: str) -> str:
    """Sem acento nem maiúscula, com o mesmo comprimento: as posições valem para os dois."""
    plain = (unicodedata.normalize("NFKD", ch)[0].lower()[:1] or " " for ch in text)
    return "".join(plain)


def loose_numbers(text: str) -> list[str]:
    """Números que não são valor, data, hora nem contagem de movimento."""
    for pattern in (_MONEY, _DATE, _TIME, _COUNT):
        text = pattern.sub(" ", text)
    return re.findall(r"\d+", re.sub(r"\b7 dias\b", " ", text))


def times(text: str) -> list[tuple[int, int]]:
    return [(int(m["h"]), int(m["m"] or m["n"] or 0)) for m in _TIME.finditer(text)]


def counts(text: str) -> list[tuple[int, str]]:
    return [(int(m[1]), m[2].lower()) for m in _COUNT.finditer(text)]


def fold(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text)
    plain = "".join(ch for ch in plain if not unicodedata.combining(ch)).lower()
    return " ".join(plain.split())


_SPOKEN = {
    word: digit
    for digit, words in enumerate(
        ("zero", "um one", "dois two", "tres three", "quatro four", "cinco five", "seis meia six")
        + ("sete seven", "oito eight", "nove nine")
    )
    for word in words.split()
}


def squash(text: str) -> str:
    """Só letras e dígitos, com dígito por extenso em algarismo: "9-1", "Nove, um" e "91" iguais."""
    visible = "".join(ch for ch in text if unicodedata.category(ch) != "Cf")
    words = re.findall(r"[^\W_]+", fold(visible))
    return "".join(str(_SPOKEN.get(word, word)) for word in words)


@dataclass
class Allowed:
    """O que a mensagem de um caso pode afirmar."""

    cents: set[int] = field(default_factory=set)
    days: set[tuple[int, int, int]] = field(default_factory=set)
    times: set[tuple[int, int]] = field(default_factory=set)
    counts: set[tuple[int, str]] = field(default_factory=set)

    def add_text(self, text: str) -> None:
        """Fatos de um texto fixo do corpus, citado na resposta."""
        self.cents |= {c for c in amounts(text) if c is not None}
        self.times |= set(times(text))
        self.counts |= set(counts(text))
        self.days |= {(d, m, y) for d, m, y in dates(text) if y is not None}

    def add_day(self, when: datetime) -> None:
        local = when.astimezone(LOCAL)
        self.days.add((local.day, local.month, local.year))

    def add_minute(self, when: datetime) -> None:
        self.add_day(when)
        local = when.astimezone(LOCAL)
        self.times.add((local.hour, local.minute))


def unsupported(text: str, allowed: Allowed) -> list[str]:
    """Tudo o que a mensagem afirma e o caso não sustenta."""
    found = [
        "valor ilegível" if c is None else f"valor {c}"
        for c in amounts(text)
        if c is None or c not in allowed.cents
    ]
    short = {(d, m) for d, m, _ in allowed.days}
    for day, month, year in dates(text):
        if (day, month) not in short if year is None else (day, month, year) not in allowed.days:
            found.append(f"data {day:02d}/{month:02d}" + (f"/{year}" if year else ""))
    found += [f"hora {h:02d}:{m:02d}" for h, m in times(text) if (h, m) not in allowed.times]
    # Contagem só é conferida quando o caso tem movimentos.
    if allowed.counts:
        found += [f"contagem {n} {k}" for n, k in counts(text) if (n, k) not in allowed.counts]
    return found
