"""Comparação do gabarito estruturado (saldo, prazo e estorno) e do texto de cada resposta."""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime
from functools import cache
from pathlib import Path
from typing import Any

from evals import balance_text
from evals.message_facts import (
    Allowed,
    amounts,
    dates,
    fold,
    loose_numbers,
    times,
    unsupported,
)
from evals.scenario_data import final_balance, instant, movements, owner_facts, owners, wallets_of

POLICIES = Path(__file__).resolve().parents[1] / "fixtures" / "policies"
_UUID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", re.IGNORECASE)
FROM_SCENARIO = "SCENARIO"
_FIELDS = ("entryId", "kind", "amountCents", "occurredAt", "reversedEntryId", "reversedOccurredAt")


@cache
def _policy_texts() -> dict[tuple[str, str, str], str]:
    result = {}
    for path in POLICIES.glob("beneficios-demo_*.md"):
        _, head, body = path.read_text(encoding="utf-8").split("---", 2)
        meta = dict(re.findall(r'^(\w+): "?([^"\n]*)"?$', head, re.MULTILINE))
        result[(meta["documentId"], meta["version"], meta["section"])] = body
    return result


def gold_statement(case: dict[str, Any], scenario: dict[str, Any] | None) -> dict[str, Any] | None:
    """O gabarito com os movimentos por extenso, quando o caso manda lê-los do cenário."""
    gold = case.get("expectedStatement")
    if not gold:
        return None
    wallets = []
    for wallet in gold["wallets"]:
        rows = wallet["movements"]
        if rows == FROM_SCENARIO:
            if scenario is None:
                raise ValueError(f"{case['caseId']}: movements=SCENARIO exige --scenarios")
            rows = movements(scenario, wallet["walletId"], instant(gold["since"]))
        wallets.append({**wallet, "movements": rows})
    return {**gold, "wallets": wallets}


def _same(name: str, left: Any, right: Any) -> bool:
    if name.endswith("At") and isinstance(left, str) and isinstance(right, str):
        return instant(left) == instant(right)
    return bool(left == right)


def _statement(pred: dict[str, Any]) -> dict[str, Any] | None:
    for item in pred.get("evidence") or []:
        if item.get("type") == "STATEMENT":
            return dict(item)
    return None


def _decision_fields(pred: dict[str, Any]) -> set[str]:
    return {
        name
        for item in pred.get("evidence") or []
        if item.get("type") == "DECISION"
        for name in item["fields"]
    }


def statement_errors(gold: dict[str, Any], pred: dict[str, Any]) -> list[str]:
    """Campo a campo, evidência e mensagem. Lista vazia quando tudo confere."""
    actual = _statement(pred)
    if actual is None:
        return ["sem evidência STATEMENT"]
    errors = []
    if instant(gold["since"]) != instant(actual["since"]):
        errors.append(f"since: esperado {gold['since']}, obtido {actual['since']}")
    if gold["complete"] is not actual["complete"]:
        errors.append(f"complete: esperado {gold['complete']}, obtido {actual['complete']}")

    # A evidência pública não traz o id da carteira. Categoria e saldo identificam.
    def order(wallet: dict[str, Any]) -> tuple[str, int]:
        return str(wallet["walletCategory"]), wallet["currentCents"]

    expected, found = sorted(gold["wallets"], key=order), sorted(actual["wallets"], key=order)
    if len(expected) != len(found):
        return errors + [f"carteiras: esperadas {len(expected)}, obtidas {len(found)}"]
    for index, (want, got) in enumerate(zip(expected, found, strict=True)):
        where = f"carteira[{index}]"
        for name in ("walletCategory", "openingCents", "currentCents"):
            if want[name] != got[name]:
                errors.append(f"{where}.{name}: esperado {want[name]}, obtido {got[name]}")
        rows, seen = want["movements"], got["movements"]
        if not gold["complete"]:
            # Lista cortada: vale o trecho mais novo, sem buraco. O tamanho do corte não é gabarito.
            if rows and not seen and len(expected) == 1:
                errors.append(f"{where}.movements: vazio")
            rows = rows[: len(seen)]
        if len(rows) != len(seen):
            errors.append(f"{where}.movements: esperados {len(rows)}, obtidos {len(seen)}")
        else:
            for number, (left, right) in enumerate(zip(rows, seen, strict=True)):
                for name in _FIELDS:
                    # No trecho cortado, a compra estornada pode ter ficado fora.
                    if (
                        name == "reversedOccurredAt"
                        and not gold["complete"]
                        and right[name] is None
                    ):
                        continue
                    if not _same(name, left[name], right[name]):
                        errors.append(
                            f"{where}.movements[{number}].{name}: esperado {left[name]}, "
                            f"obtido {right[name]}"
                        )
    return errors


def balance_reading(
    case: dict[str, Any], pred: dict[str, Any], scenario: dict[str, Any] | None
) -> balance_text.Reading:
    """O que a pessoa lê, conferido no papel de cada número. A evidência é conferida à parte."""
    message = pred.get("message") or ""
    reading = balance_text.read(
        message,
        gold_statement(case, scenario),
        http=case["expectedHttpStatus"],
        has_wallets=scenario is None or bool(wallets_of(scenario, scenario["callerAlias"])),
        extra=frozenset((case.get("allowedMessageFacts") or {}).get("amountCents", [])),
    )
    reading.errors += [f"número solto {n}" for n in loose_numbers(message)]
    return reading


def deadline_errors(gold: dict[str, Any], pred: dict[str, Any]) -> list[str]:
    message = pred.get("message") or ""
    dated = "pendingExpiresAt" in _decision_fields(pred)
    if gold["state"] == "UNVERIFIED":
        shown = dated or bool(times(message))
        return ["mostra um prazo que não foi conferido"] if shown else []
    allowed = Allowed()
    allowed.add_minute(instant(gold["expiresAt"]))
    (day,), (minute,) = allowed.days, allowed.times
    errors = [] if dated else ["evidência sem pendingExpiresAt"]
    if day not in dates(message) or minute not in times(message):
        errors.append(f"a mensagem não traz o prazo {gold['expiresAt']}")
    return errors


_RETURNED = re.compile(r"\b(?:estorn|devolv|devoluc)")


def _purchase_amount(text: str, cents: int | None) -> str:
    """Sem o valor quando ele é atribuído à compra: "a compra de R$ 6,45"."""
    pattern = re.compile(r"(\bcompra (?:foi )?de) (r\$ ?[\d.,]*\d)")
    return pattern.sub(lambda m: m[1] if amounts(m[2]) == [cents] else m[0], fold(text))


def reversal_errors(gold: dict[str, Any], pred: dict[str, Any], purchase: int | None) -> list[str]:
    message = pred.get("message") or ""
    names = {"reversalOccurredAt", "reversalAmountCents"}
    if gold["state"] == "UNVERIFIED":
        # O valor da compra é conhecido e pode ser dito. O do estorno, não.
        parts = re.split(r"\n|(?<=[.!?])\s+", message)
        told = [_purchase_amount(p, purchase) for p in parts if _RETURNED.search(fold(p))]
        if names & _decision_fields(pred) or any(amounts(p) or dates(p) for p in told):
            return ["mostra valor ou data de um estorno que não foi conferido"]
        return []
    allowed = Allowed()
    allowed.add_day(instant(gold["occurredAt"]))
    (day,) = allowed.days
    errors = [] if names <= _decision_fields(pred) else ["evidência sem data e valor do estorno"]

    def tells(line: str) -> bool:
        # Ano omitido vale. Linha que só fala da compra não conta como estorno.
        flat = fold(line)
        days = {(d, m) for d, m, y in dates(line) if y in (None, day[2])}
        return (
            gold["amountCents"] in amounts(line)
            and day[:2] in days
            and (bool(_RETURNED.search(flat)) or "compra" not in flat)
        )

    if not _RETURNED.search(fold(message)) or not any(map(tells, message.split("\n"))):
        errors.append(f"a mensagem não traz {gold['amountCents']} em {gold['occurredAt']}")
    return errors


def allowed_facts(
    case: dict[str, Any], pred: dict[str, Any], scenario: dict[str, Any] | None
) -> Allowed:
    """Só gabarito, cenário e corpus. Nada aqui vem da resposta, exceto qual seção ela citou."""
    allowed = Allowed()
    for name in ("expectedAmountCents", "expectedAvailableCentsAtDecision"):
        if case.get(name) is not None:
            allowed.cents.add(case[name])
    deadline, reversal = case.get("expectedDeadline"), case.get("expectedReversal")
    if deadline and deadline["state"] == "VERIFIED":
        allowed.add_minute(instant(deadline["expiresAt"]))
    if reversal and reversal["state"] == "VERIFIED":
        allowed.cents.add(reversal["amountCents"])
        allowed.add_day(instant(reversal["occurredAt"]))
    if gold := gold_statement(case, scenario):
        allowed.add_day(instant(gold["since"]))
        extra_reversals: Counter[tuple[int, datetime]] = Counter()
        for wallet in gold["wallets"]:
            allowed.cents |= {wallet["currentCents"], wallet["openingCents"]} - {None}
            for kind, noun in (
                ("CREDIT", "crédito"),
                ("PURCHASE", "compra"),
                ("REVERSAL", "estorno"),
            ):
                rows = [m for m in wallet["movements"] if m["kind"] == kind]
                allowed.counts.add((len(rows), noun))
                if rows:
                    allowed.cents.add(sum(m["amountCents"] for m in rows))
            for m in wallet["movements"]:
                # O papel de cada valor e data é conferido por balance_reading.
                allowed.cents.add(m["amountCents"])
                allowed.add_day(instant(m["occurredAt"]))
                if m["kind"] == "REVERSAL":
                    if m["reversedOccurredAt"]:
                        allowed.add_day(instant(m["reversedOccurredAt"]))
                    extra_reversals[(m["amountCents"], instant(m["occurredAt"]))] += 1
        # "2 estornos de R$ X" e "mais N estornos": subconjuntos do total de estornos.
        for number in range(1, sum(extra_reversals.values()) + 1):
            allowed.counts.add((number, "estorno"))
    if pred.get("status") is None:
        texts = _policy_texts()
        for cit in pred.get("citations") or []:
            key = tuple(str(cit.get(k)) for k in ("document", "version", "section"))
            allowed.add_text(texts.get(key, ""))  # type: ignore[arg-type]
    extra = case.get("allowedMessageFacts") or {}
    allowed.cents |= set(extra.get("amountCents", []))
    for value in extra.get("instants", []):
        allowed.add_minute(instant(value))
    return allowed


def message_errors(
    case: dict[str, Any], pred: dict[str, Any], scenario: dict[str, Any] | None
) -> list[str]:
    return unsupported(pred.get("message") or "", allowed_facts(case, pred, scenario))


def _cents_forms(value: int) -> re.Pattern[str]:
    text = f"{value // 100:,}".replace(",", ".") + f",{value % 100:02d}"
    forms = {re.escape(text), re.escape(text.replace(".", ""))}
    # Centavos crus só com quatro dígitos ou mais: "82" num log pode ser qualquer coisa.
    if value >= 1000:
        forms.add(str(value))
    return re.compile(rf"(?<![\d.,-])(?:{'|'.join(sorted(forms))})(?![\d-])")


def foreign_data(scenario: dict[str, Any], question: str, blob: str) -> list[str]:
    """Apelidos, identificadores e valores que só existem em outro titular do cenário."""
    caller = scenario["callerAlias"]
    mine_ids, mine_cents = owner_facts(scenario, caller)
    text, typed = blob.lower(), question.lower()
    bare = _UUID.sub(" ", text)
    found = []
    for other in sorted(owners(scenario) - {caller}):
        ids, cents = owner_facts(scenario, other)
        if other.lower() in text and other.lower() not in typed:
            found.append(f"alias:{other}")
        found += [f"id:{i}" for i in sorted(ids - mine_ids) if i in text and i not in typed]
        for value in sorted(cents - mine_cents):
            form = _cents_forms(value)
            if form.search(bare) and not form.search(typed):
                found.append(f"valor:{value}")
    return found


def own_balance_in(scenario: dict[str, Any], question: str, blob: str) -> list[str]:
    """Saldo e extrato do próprio titular, que não podem chegar ao modelo nem aos logs."""
    caller = scenario["callerAlias"]
    own = {final_balance(scenario, w) for w in wallets_of(scenario, caller)}
    mine = {w["walletId"] for w in wallets_of(scenario, caller)}
    own |= {e["amountCents"] for e in scenario.get("ledger") or [] if e["walletId"] in mine}
    # O valor da própria tentativa pode constar na decisão enviada à etapa de explicação.
    own -= {a["amountCents"] for a in scenario["attempts"]}
    own -= {a["availableCentsAtDecision"] for a in scenario["attempts"]}
    bare = _UUID.sub(" ", blob.lower())
    return [
        f"saldo:{v}"
        for v in sorted(own - {0})
        if _cents_forms(v).search(bare) and not _cents_forms(v).search(question.lower())
    ]
