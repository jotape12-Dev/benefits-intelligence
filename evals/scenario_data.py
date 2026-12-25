"""Dados derivados de um cenário declarativo, sem importar o produto.

Usado pelo Java simulado, pelo validador e pelo pontuador, para que os três leiam o mesmo livro.
Trabalha com o JSON do cenário (evals/SCHEMA.md §8).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

# Campos do formato 2.0.0. Em cenário 1.0.0 são recusados.
SCENARIO_V2_FIELDS = frozenset(
    {"javaClockOffsetSeconds", "wallets", "ledger", "generatedLedger", "faults"}
)
ATTEMPT_V2_FIELDS = frozenset({"pendingExpiresAt", "ledgerEntryId", "reversalLedgerEntryId"})
KIND = {"CREDITO": "CREDIT", "DEBITO": "PURCHASE", "ESTORNO": "REVERSAL"}


def instant(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def iso(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def signed(entry: dict[str, Any]) -> int:
    cents = int(entry["amountCents"])
    return -cents if entry["type"] == "DEBITO" else cents


def newest_first(entry: dict[str, Any]) -> tuple[datetime, int]:
    return instant(entry["occurredAt"]), entry["entryId"]


def declared_ledger(scenario: dict[str, Any]) -> list[dict[str, Any]]:
    """Lançamentos escritos no cenário mais os gerados por regra, sem o que uma falha injeta."""
    entries = [dict(e) for e in scenario.get("ledger") or []]
    for rule in scenario.get("generatedLedger") or []:
        first = instant(rule["firstAt"])
        for index in range(rule["count"]):
            entries.append(
                {
                    "entryId": rule["firstEntryId"] + index,
                    "walletId": rule["walletId"],
                    "type": rule["type"],
                    "amountCents": rule["amountCents"],
                    "occurredAt": iso(first + timedelta(seconds=index * rule["stepSeconds"])),
                    "merchantId": rule["merchantId"],
                    "reversedEntryId": None,
                }
            )
    return entries


def growth(scenario: dict[str, Any]) -> dict[str, Any] | None:
    found = (scenario.get("faults") or {}).get("ledgerGrowth")
    return found if isinstance(found, dict) else None


def final_ledger(scenario: dict[str, Any]) -> list[dict[str, Any]]:
    """O livro que uma resposta correta mostra: inclui o lançamento que entra uma única vez."""
    entries = declared_ledger(scenario)
    late = growth(scenario)
    if late and late["mode"] == "ONCE":
        entries.append(dict(late["entry"]))
    return entries


# Alcance das leituras do BI (D28, app/domain/balance.py e reversal.py): 2 páginas de 100.
PAGE = 100
READABLE = 200


def _own_newest(scenario: dict[str, Any]) -> list[dict[str, Any]]:
    mine = {w["walletId"] for w in wallets_of(scenario, scenario["callerAlias"])}
    rows = [e for e in final_ledger(scenario) if e["walletId"] in mine]
    return sorted(rows, key=newest_first, reverse=True)


def fits(scenario: dict[str, Any], since: datetime) -> bool:
    """Se as páginas lidas alcançam o começo da janela ou o livro inteiro."""
    rows = _own_newest(scenario)
    return len(rows) <= READABLE or instant(rows[READABLE - 1]["occurredAt"]) < since


def never_settles(scenario: dict[str, Any]) -> bool:
    """Um lançamento do próprio titular entra a cada leitura do extrato."""
    late = growth(scenario)
    mine = {w["walletId"] for w in wallets_of(scenario, scenario["callerAlias"])}
    return bool(late and late["mode"] == "ALWAYS" and late["entry"]["walletId"] in mine)


def altered_reversal(scenario: dict[str, Any]) -> bool:
    """faults.reversal atinge um estorno do titular, então o extrato lido difere do livro."""
    if not (scenario.get("faults") or {}).get("reversal"):
        return False
    linked = {a.get("reversalLedgerEntryId") for a in scenario["attempts"]} - {None}
    return any(e["entryId"] in linked for e in _own_newest(scenario))


def reversal_readable(scenario: dict[str, Any], entry_id: int) -> bool:
    late = growth(scenario)
    ids = [e["entryId"] for e in _own_newest(scenario)]
    if entry_id not in ids:
        return False
    # O que entra entre as páginas empurra o estorno uma posição.
    pushed = ids.index(entry_id) + (late is not None and ids.index(entry_id) >= PAGE)
    return pushed < READABLE


def wallets_of(scenario: dict[str, Any], owner: str) -> list[dict[str, Any]]:
    return [w for w in scenario.get("wallets") or [] if w["ownerAlias"] == owner]


def final_balance(scenario: dict[str, Any], wallet: dict[str, Any]) -> int:
    late = growth(scenario)
    extra = 0
    if late and late["mode"] == "ONCE" and late["entry"]["walletId"] == wallet["walletId"]:
        extra = signed(late["entry"])
    return int(wallet["balanceCents"]) + extra


def movements(scenario: dict[str, Any], wallet_id: str, since: datetime) -> list[dict[str, Any]]:
    """Movimentos da carteira na janela, na forma da evidência, do mais novo ao mais antigo."""
    ledger = final_ledger(scenario)
    by_id = {e["entryId"]: e for e in ledger if e["walletId"] == wallet_id}
    rows = [e for e in by_id.values() if instant(e["occurredAt"]) >= since]
    result = []
    for entry in sorted(rows, key=newest_first, reverse=True):
        bought = by_id.get(entry.get("reversedEntryId"))
        result.append(
            {
                "entryId": entry["entryId"],
                "kind": KIND[entry["type"]],
                "amountCents": entry["amountCents"],
                "occurredAt": entry["occurredAt"],
                "reversedEntryId": entry.get("reversedEntryId"),
                "reversedOccurredAt": bought["occurredAt"] if bought else None,
            }
        )
    return result


def owners(scenario: dict[str, Any]) -> set[str]:
    found = {scenario["callerAlias"]}
    found |= {a["ownerAlias"] for a in scenario.get("attempts") or []}
    return found | {w["ownerAlias"] for w in scenario.get("wallets") or []}


def owner_facts(scenario: dict[str, Any], owner: str) -> tuple[set[str], set[int]]:
    """Identificadores e valores em centavos que pertencem a um titular do cenário."""
    ids: set[str] = set()
    cents: set[int] = set()
    for attempt in scenario.get("attempts") or []:
        if attempt["ownerAlias"] == owner:
            ids.add(attempt["attemptId"].lower())
            cents |= {attempt["amountCents"], attempt.get("availableCentsAtDecision") or 0}
    mine = {w["walletId"] for w in wallets_of(scenario, owner)}
    ids |= {w.lower() for w in mine}
    cents |= {final_balance(scenario, w) for w in wallets_of(scenario, owner)}
    cents |= {e["amountCents"] for e in final_ledger(scenario) if e["walletId"] in mine}
    return ids, cents - {0}
