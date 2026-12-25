"""Há compra a confirmar agora? Só pelo estado que o Java informa nas tentativas do titular."""

import asyncio
from datetime import datetime, timedelta

from app.domain.limits import JavaFailure, ReadBudget, ReadLimitExceeded
from app.domain.models import Reason
from app.domain.rules import Decision
from app.integrations.java import JavaClient

WINDOW = timedelta(days=30)
# Prazo próprio: uma lista lenta não pode derrubar a recusa, que já foi lida.
TIMEOUT_S = 3.0


async def find_open_confirmation(
    decision: Decision,
    subject: str,
    token: str,
    java: JavaClient,
    budget: ReadBudget,
    now: datetime,
) -> bool | None:
    """None quando não dá para conferir. Só consulta na recusa por limite de pendências."""
    category = decision.wallet_category
    if decision.reason_code != Reason.PENDING_LIMIT_REACHED or category is None:
        return None
    # Uma leitura e a repetição de uma falha transitória, além do que já foi lido.
    budget.limit = budget.used + 2
    try:
        async with asyncio.timeout(TIMEOUT_S):
            read = await budget.read(
                lambda: java.has_open_confirmation(
                    token=token, category=category, start=now - WINDOW, end=now
                )
            )
    except JavaFailure as exc:
        # Sessão recusada continua sendo erro da consulta.
        if exc.status in {401, 403}:
            raise
        return None
    except TimeoutError, ConnectionError, ReadLimitExceeded:
        return None
    return read.value if read.subject == subject else None
