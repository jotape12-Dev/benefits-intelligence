"""Leitura da resposta de saldo, frase a frase, contra o gabarito.

Cada trecho com número precisa dizer o fato certo no papel certo: carteira, crédito, compra ou
estorno, com sinal, contagem e datas. Trecho sem número só passa sozinho se for uma das frases
fixas do desenho. O resto não reprova nem aprova: vai para revisão (evals/SCHEMA.md §9).
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from evals.message_facts import LOCAL, amounts, counts, dates, fold, mask, spans
from evals.scenario_data import instant

_SPLIT = re.compile(r"\n|\s·\s|;|(?<=[.!?])\s+")
_SIGNED = re.compile(r"([+\-−–])\s*R\$")
_REVERSAL = re.compile(r"\b(?:estorn|devolv|devoluc)")
_CREDIT = re.compile(r"\bcredit")
_PURCHASE = re.compile(r"\bcompra")
_ANCHOR = re.compile(r"\b(?:estorn|devolv|devoluc|compra)")
_OPENING = re.compile(r"\b(?:inicial|antes|tinha|era)\b")
_STILL = re.compile(r"\b(?:recus|pendent)")
_NOT = re.compile(r"\b(?:nao|nem|nunca)\b")
NOUN = {"CREDIT": "crédito", "PURCHASE": "compra", "REVERSAL": "estorno"}

# Frases fixas do desenho, sem acento. O valor diz quando são verdadeiras.
_FIXED = {
    r"recusas e compras pendentes nao mudam o saldo\.": "SEMPRE",
    r"suas carteiras desde o inicio de \d{2}/\d{2}:?": "SEMPRE",
    r"ha mais \d+ estornos? no periodo\.": "SEMPRE",
    r"consulte o extrato em minha carteira\.": "SEMPRE",
    r"ha movimentos demais no periodo para uma consulta\.": "INCOMPLETA",
    r"a lista esta incompleta, entao nao calculo o saldo inicial\.": "INCOMPLETA",
    r"nao foi possivel conferir o saldo com o extrato agora\.": "SEM_GABARITO",
    r"tente de novo em instantes ou consulte minha carteira\.": "SEM_GABARITO",
    r"nao encontrei carteira nesta conta\.": "SEM_CARTEIRA",
    r"servico temporariamente indisponivel\.": "FALHA",
}


@dataclass
class Reading:
    errors: list[str] = field(default_factory=list)
    # Trechos que este leitor não entende. Só uma pessoa diz se estão certos.
    unread: list[str] = field(default_factory=list)


def _day(value: str) -> tuple[int, int, int]:
    local: datetime = instant(value).astimezone(LOCAL)
    return local.day, local.month, local.year


def _on(day: tuple[int, int, int | None], value: str | None) -> bool:
    if value is None:
        return False
    wanted = _day(value)
    return day[:2] == wanted[:2] and day[2] in (None, wanted[2])


def _truths(gold: dict[str, Any] | None, http: int, has_wallets: bool) -> set[str]:
    if http != 200:
        return {"FALHA"}
    if gold is None:
        return {"SEM_GABARITO"} if has_wallets else {"SEM_CARTEIRA"}
    return {"SEMPRE"} | (set() if gold["complete"] else {"INCOMPLETA"})


def _movement(text: str, plain: str, kind: str, rows: list[dict[str, Any]]) -> tuple[str, Any]:
    """("TOTAL"|"ITEM"|"NOTE"|"UNREAD"|"ERROR", detalhe)."""
    signs = set(_SIGNED.findall(text))
    if signs and (("+" in signs) is (kind == "PURCHASE") or len(signs) > 1):
        return "ERROR", f"sinal trocado em {text!r}"
    values = amounts(text)
    numbers = [n for n, noun in counts(text) if noun == NOUN[kind]]
    if not values:
        if numbers and max(numbers) > len(rows):
            return "ERROR", f"contagem errada em {text!r}"
        return "NOTE", None
    if len(values) > 1:
        return "UNREAD", None
    found = spans(text)
    if not found:
        total = sum(m["amountCents"] for m in rows)
        if values[0] == total and (not numbers or numbers == [len(rows)]):
            return "TOTAL", None
        if not numbers and any(m["amountCents"] == values[0] for m in rows):
            return "ITEM", [values[0]]
        return "ERROR", f"{text!r} não corresponde aos movimentos"
    # Cada data pertence à palavra mais próxima antes dela: compra ou estorno.
    # Os trechos vêm do texto original, que tem o mesmo tamanho do texto sem acento usado aqui.
    own: list[tuple[int, int, int | None]] = []
    bought: list[tuple[int, int, int | None]] = []
    for start, day in found:
        before = [m.group() for m in _ANCHOR.finditer(plain[:start])]
        (bought if kind == "REVERSAL" and before[-1:] == ["compra"] else own).append(day)
    matching = [
        m
        for m in rows
        if m["amountCents"] == values[0]
        and all(_on(d, m["occurredAt"]) for d in own)
        and all(_on(d, m["reversedOccurredAt"]) for d in bought)
    ]
    wanted = numbers[0] if numbers else 1
    if len(matching) < wanted:
        return "ERROR", f"{text!r} não corresponde a nenhum movimento"
    return "ITEM", values * wanted


def read(
    message: str,
    gold: dict[str, Any] | None,
    *,
    http: int = 200,
    has_wallets: bool = True,
    extra: frozenset[int] = frozenset(),
) -> Reading:
    """`extra`: valores que o caso libera em allowedMessageFacts."""
    result = Reading()
    truths = _truths(gold, http, has_wallets)
    wallets = gold["wallets"] if gold else []
    unused = list(range(len(wallets)))
    current: int | None = 0 if len(wallets) == 1 else None
    told: dict[tuple[int, str], Any] = {}

    def label(index: int) -> str:
        return fold(wallets[index]["walletCategory"] or "outra carteira")

    def pair(index: int) -> list[int]:
        wallet = wallets[index]
        if wallet["openingCents"] is not None and wallet["movements"]:
            return [wallet["openingCents"], wallet["currentCents"]]
        return [wallet["currentCents"]]

    for raw in _SPLIT.split(message):
        text = raw.strip()
        if not re.search(r"\w", text):
            continue
        plain = mask(text)
        flat = fold(text)
        fixed = next((v for k, v in _FIXED.items() if re.fullmatch(k, flat)), None)
        if fixed is not None:
            if fixed not in truths:
                result.errors.append(f"{text!r} não vale neste caso")
            if "desde" in flat and gold and not all(_on(d, gold["since"]) for d in dates(text)):
                result.errors.append(f"início da janela errado em {text!r}")
            continue
        if _STILL.search(flat) and not amounts(text):
            # A regra é uma só: recusa e pendente não mudam o saldo.
            (result.unread if _NOT.search(flat) else result.errors).append(text)
            continue
        kinds = [
            kind
            for kind, pattern in (("CREDIT", _CREDIT), ("REVERSAL", _REVERSAL))
            if pattern.search(flat)
        ] or (["PURCHASE"] if _PURCHASE.search(flat) else [])
        values = amounts(text)
        if gold is None:
            (result.errors if values else result.unread).append(text)
            continue
        if not kinds and values:
            named = [i for i in range(len(wallets)) if label(i) in flat]
            header = next((i for i in unused if i in named and pair(i) == values), None)
            if header is not None:
                unused.remove(header)
                current = header
                if "sem moviment" in flat and wallets[header]["movements"]:
                    result.errors.append(f"{text!r}: há movimentos no período")
                if not all(_on(d, gold["since"]) for d in dates(text)):
                    result.errors.append(f"início da janela errado em {text!r}")
                continue
            wallet = wallets[current] if current is not None else None
            side = "openingCents" if _OPENING.search(flat) else "currentCents"
            if set(values) <= extra or (wallet and values == [wallet[side]] and not dates(text)):
                continue
            result.errors.append(f"{text!r} não é o saldo do gabarito")
            continue
        if len(kinds) != 1 or current is None:
            (result.errors if values and current is None else result.unread).append(text)
            continue
        kind = kinds[0]
        rows = [m for m in wallets[current]["movements"] if m["kind"] == kind]
        what, detail = _movement(text, plain, kind, rows)
        if what == "ERROR":
            result.errors.append(detail)
        elif what in ("UNREAD", "NOTE"):
            result.unread.append(text)
        elif what == "TOTAL":
            told[(current, kind)] = "TOTAL"
        elif told.get((current, kind)) != "TOTAL":
            told.setdefault((current, kind), Counter()).update(detail)

    for index in unused:
        result.errors.append(
            f"a mensagem não traz {wallets[index]['walletCategory']} {pair(index)}"
        )
    if gold and gold["complete"]:
        for index, wallet in enumerate(wallets):
            for kind, noun in NOUN.items():
                items = Counter(m["amountCents"] for m in wallet["movements"] if m["kind"] == kind)
                said = told.get((index, kind), Counter())
                if items and said != "TOTAL" and said != items:
                    result.errors.append(f"{wallet['walletCategory']}: omite {noun}")
    return result
