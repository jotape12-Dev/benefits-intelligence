"""Lançamento do estorno de uma compra, achado só pelos identificadores que o Java registrou."""

import asyncio
from functools import partial

from app.domain.limits import JavaFailure, ReadBudget, ReadLimitExceeded
from app.domain.models import Status
from app.domain.rules import Decision, Reversal
from app.integrations.java import JavaClient

PAGE_SIZE = 100
MAX_PAGES = 2
# Prazo próprio: um extrato lento não pode derrubar o estado da compra, que já foi lido.
TIMEOUT_S = 3.0


async def find_reversal(
    decision: Decision, subject: str, token: str, java: JavaClient, budget: ReadBudget
) -> Reversal | None:
    """None quando não dá para conferir. Valor e data nunca servem para procurar o lançamento."""
    if (
        decision.status != Status.REVERSED
        or decision.ledger_entry_id is None
        or decision.reversal_ledger_entry_id is None
    ):
        return None
    # As páginas e a repetição de uma falha transitória, além do que já foi lido.
    budget.limit = budget.used + MAX_PAGES + 1
    try:
        async with asyncio.timeout(TIMEOUT_S):
            for number in range(MAX_PAGES):
                read = await budget.read(
                    partial(java.get_my_statement, token=token, page=number, size=PAGE_SIZE)
                )
                if read.subject != subject:
                    return None
                for entry in read.value.entries:
                    if entry.id != decision.reversal_ledger_entry_id:
                        continue
                    # O Java só estorna a compra inteira. Qualquer diferença é divergência.
                    if (
                        entry.kind == "REVERSAL"
                        and entry.reversed_id == decision.ledger_entry_id
                        and entry.cents == decision.amount_cents
                    ):
                        return Reversal(entry.at, entry.cents)
                    return None
                if (number + 1) * PAGE_SIZE >= read.value.total:
                    return None
    except JavaFailure as exc:
        # Sessão recusada continua sendo erro da consulta.
        if exc.status in {401, 403}:
            raise
    except TimeoutError, ConnectionError, ReadLimitExceeded:
        pass
    return None
