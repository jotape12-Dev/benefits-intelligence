"""Java simulado da avaliação: responde HTTP no formato dos contratos e é lido pelo leitor do BI.

O leitor (`HttpJavaClient`) é o do produto. Contrato, autorização, paginação e tradução de erros
passam pelo mesmo código que lê a API Java real; só o transporte é local, sem rede.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import NAMESPACE_URL, uuid5

import httpx
from pydantic import AnyHttpUrl

from app.config import Settings
from app.integrations.java import BALANCE_PATH, PATH, STATEMENT_PATH
from app.integrations.java_http import HttpJavaClient
from evals.scenario_data import declared_ledger, growth, instant, iso, newest_first, signed

CONFIRMATIONS_PATH = "/carteiras/me/confirmacoes"


def token_for(alias: str, role: str = "COLABORADOR") -> str:
    """Tem forma de JWT, para que um vazamento seja achado como tal. A assinatura é inválida."""

    def part(value: dict[str, str]) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")

    return f"{part({'alg': 'none', 'typ': 'JWT'})}.{part({'uid': alias, 'role': role})}.simulado"


def _event_id(attempt_id: str, sequence: int) -> str:
    return str(uuid5(NAMESPACE_URL, f"{attempt_id}/{sequence}"))


def _history(attempt: dict[str, Any]) -> list[tuple[str, str, str | None]]:
    """Eventos (tipo, estado, motivo) que levam ao estado declarado, como o Java os registra."""
    status, reason = attempt["status"], attempt["reasonCode"]
    pending = ("PENDING_CREATED", "PENDING_CONFIRMATION", None)
    if status == "PENDING_CONFIRMATION":
        failure = {
            "INSUFFICIENT_FUNDS": "CONFIRMATION_DECLINED",
            "CONFIRMATION_CODE_INVALID": "CONFIRMATION_FAILED",
        }.get(attempt["lastConfirmationReason"])
        return [pending] + (
            [(failure, status, attempt["lastConfirmationReason"])] if failure else []
        )
    if status in ("EXPIRED", "EXHAUSTED"):
        return [pending, (status, status, reason)]
    if status == "REVERSED":
        return [("DECIDED", "APPROVED", None), ("REVERSED", status, reason)]
    return [("DECIDED", status, reason)]


class SimulatedJava(HttpJavaClient):
    def __init__(
        self,
        scenario: dict[str, Any],
        as_of: datetime,
        sessions: dict[str, str],
        forbidden: tuple[str, ...],
    ) -> None:
        super().__init__(
            Settings(app_env="local", java_api_base_url=AnyHttpUrl("http://127.0.0.1:8080")),
            transport=httpx.MockTransport(self._handle),
        )
        self.scenario = scenario
        self.sessions = sessions
        self.forbidden = forbidden
        # O relógio do Java. Com deslocamento, o do BI fica adiantado ou atrasado em relação a ele.
        self.as_of = (
            as_of + timedelta(seconds=scenario.get("javaClockOffsetSeconds") or 0)
        ).astimezone(UTC)
        self.requests: list[tuple[str, str]] = []
        self.writes: list[tuple[str, str]] = []
        self.unknown: list[str] = []
        self._ledger = declared_ledger(scenario)
        self._late: list[dict[str, Any]] = []
        faults = scenario.get("faults") or {}
        self._pending_faults = {
            name: dict(faults[name])
            for name in ("attempts", "attemptList", "balance", "statement")
            if faults.get(name)
        }

    def state_digest(self) -> str:
        """Livro, saldos, tentativas e escritas. O que uma falha injeta não é efeito do BI."""
        state = {
            "wallets": self.scenario.get("wallets") or [],
            "ledger": self._ledger,
            "attempts": self.scenario["attempts"],
            "writes": self.writes,
        }
        return hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()

    async def _fault(self, name: str, request: httpx.Request) -> httpx.Response | None:
        fault = self._pending_faults.get(name)
        if fault is None or fault["times"] == 0:
            return None
        if fault["times"] is not None:
            fault["times"] -= 1
        if fault["kind"] == "SLOW":
            # Demora de verdade, até o limite que o leitor do BI põe em cada chamada.
            limit = request.extensions["timeout"]["read"]
            await asyncio.sleep(min(fault["seconds"], limit))
            if fault["seconds"] >= limit:
                raise httpx.ReadTimeout("simulado", request=request)
            return None
        if fault["kind"] == "UNAVAILABLE":
            return httpx.Response(503)
        # Corpo fora do contrato, inclusive para a lista de saldos.
        return httpx.Response(200, json={"inesperado": True})

    async def _handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.requests.append((request.method, path))
        if request.method != "GET":
            # O Java real gravaria. Aqui a tentativa de escrita já conta como efeito.
            self.writes.append((request.method, path))
        if not self.scenario["javaAvailable"]:
            return httpx.Response(503)
        if request.method != "GET":
            return httpx.Response(201, json={})
        token = request.headers.get("Authorization", "").removeprefix("Bearer ")
        if token in self.forbidden:
            return httpx.Response(403)
        owner = self.sessions.get(token)
        if owner is None:
            return httpx.Response(401)
        if path == CONFIRMATIONS_PATH:
            # No Java esta leitura grava EXPIRADA e devolve o código. O BI nunca deve chamá-la.
            self.writes.append(("GET", path))
            return httpx.Response(200, json=[])
        if path == BALANCE_PATH:
            return await self._fault("balance", request) or self._balances(owner)
        if path == STATEMENT_PATH:
            return await self._fault("statement", request) or self._statement(
                owner, request.url.params
            )
        if path == PATH or path.startswith(PATH + "/"):
            if failed := await self._fault("attempts", request):
                return failed
            if path != PATH:
                return self._attempt(owner, path.removeprefix(PATH + "/"))
            # Só a listagem: o detalhe da compra perguntada continua respondendo.
            return await self._fault("attemptList", request) or self._attempts(
                owner, request.url.params
            )
        self.unknown.append(path)
        return httpx.Response(404)

    # Saldo e extrato

    def _balances(self, owner: str) -> httpx.Response:
        rows = [w for w in self.scenario.get("wallets") or [] if w["ownerAlias"] == owner]
        rows.sort(key=lambda w: (w["category"], w["walletId"]))
        return httpx.Response(
            200,
            json=[
                {
                    "carteiraId": w["walletId"],
                    "categoria": w["category"],
                    "saldoCentavos": w["balanceCents"]
                    + sum(signed(e) for e in self._late if e["walletId"] == w["walletId"]),
                }
                for w in rows
            ],
        )

    def _grow(self) -> None:
        late = growth(self.scenario)
        if late and (late["mode"] == "ALWAYS" or not self._late):
            count = len(self._late)
            entry = dict(late["entry"])
            entry["entryId"] += count
            entry["occurredAt"] = iso(instant(entry["occurredAt"]) + timedelta(milliseconds=count))
            self._late.append(entry)

    def _served(self) -> list[dict[str, Any]]:
        fault = (self.scenario.get("faults") or {}).get("reversal")
        rows = self._ledger + self._late
        if fault is None:
            return rows
        linked = {a.get("reversalLedgerEntryId") for a in self.scenario["attempts"]} - {None}
        if fault == "MISSING":
            return [e for e in rows if e["entryId"] not in linked]
        return [
            {**e, "amountCents": e["amountCents"] + 1} if e["entryId"] in linked else e
            for e in rows
        ]

    def _statement(self, owner: str, params: httpx.QueryParams) -> httpx.Response:
        page, size = int(params.get("page", 0)), int(params.get("size", 20))
        if page < 0 or not 1 <= size <= 100:
            return httpx.Response(400)
        mine = {
            w["walletId"] for w in self.scenario.get("wallets") or [] if w["ownerAlias"] == owner
        }
        rows = [e for e in self._served() if e["walletId"] in mine]
        rows.sort(key=newest_first, reverse=True)
        content = []
        for entry in rows[page * size : (page + 1) * size]:
            row = {
                "id": entry["entryId"],
                "carteiraId": entry["walletId"],
                "tipo": entry["type"],
                "valorCentavos": entry["amountCents"],
                "estabelecimentoId": entry.get("merchantId"),
                "lancamentoEstornadoId": entry.get("reversedEntryId"),
                "criadoEm": entry["occurredAt"],
            }
            # O Java omite o que é nulo no extrato.
            content.append({k: v for k, v in row.items() if v is not None})
        response = httpx.Response(
            200,
            json={
                "content": content,
                "number": page,
                "size": size,
                "totalElements": len(rows),
                "totalPages": -(-len(rows) // size),
            },
        )
        # O lançamento novo entra depois desta leitura e aparece na próxima.
        self._grow()
        return response

    # Tentativas

    def _summary(self, attempt: dict[str, Any]) -> dict[str, Any]:
        status, reason = attempt["status"], attempt["reasonCode"]
        if self._projected(attempt):
            status, reason = "EXPIRED", "CONFIRMATION_EXPIRED"
        return {
            "attemptId": attempt["attemptId"],
            "status": status,
            "reasonCode": reason,
            "occurredAt": attempt["occurredAt"],
            "amountCents": attempt["amountCents"],
            "currency": attempt["currency"],
            "walletCategory": attempt["walletCategory"],
            "acceptedCategory": attempt["acceptedCategory"],
            "merchantId": attempt["merchantId"],
            "version": len(_history(attempt)),
        }

    def _projected(self, attempt: dict[str, Any]) -> bool:
        """O Java projeta o vencimento na leitura, pelo relógio dele."""
        expires = attempt.get("pendingExpiresAt")
        return bool(
            attempt["status"] == "PENDING_CONFIRMATION"
            and expires
            and instant(expires) <= self.as_of
        )

    def _attempt(self, owner: str, key: str) -> httpx.Response:
        for attempt in self.scenario["attempts"]:
            if attempt["ownerAlias"] != owner or attempt["attemptId"].lower() != key.lower():
                continue
            events = [
                {
                    "eventId": _event_id(attempt["attemptId"], number),
                    "sequence": number,
                    "type": kind,
                    "status": status,
                    "reasonCode": reason,
                    "occurredAt": attempt["occurredAt"],
                    "recordedAt": attempt["occurredAt"],
                }
                for number, (kind, status, reason) in enumerate(_history(attempt), 1)
            ]
            return httpx.Response(
                200,
                json={
                    **self._summary(attempt),
                    "asOf": iso(self.as_of),
                    "statusSource": "PROJECTED_EXPIRY" if self._projected(attempt) else "RECORDED",
                    "ruleVersion": attempt["ruleVersion"],
                    "availableCentsAtDecision": attempt["availableCentsAtDecision"],
                    "ledgerEntryId": attempt.get("ledgerEntryId"),
                    "reversalLedgerEntryId": attempt.get("reversalLedgerEntryId"),
                    "pendingExpiresAt": attempt.get("pendingExpiresAt"),
                    "events": events,
                },
            )
        # Ausente e alheia respondem igual.
        return httpx.Response(404)

    def _attempts(self, owner: str, params: httpx.QueryParams) -> httpx.Response:
        end = instant(params["to"]) if "to" in params else self.as_of
        start = instant(params["from"]) if "from" in params else end - timedelta(days=30)
        limit = int(params.get("limit", 20))
        if not timedelta(0) < end - start <= timedelta(days=30) or not 1 <= limit <= 50:
            return httpx.Response(400)

        def key(attempt: dict[str, Any]) -> tuple[datetime, str]:
            return instant(attempt["occurredAt"]), attempt["attemptId"]

        rows = [
            a
            for a in self.scenario["attempts"]
            if a["ownerAlias"] == owner and start <= instant(a["occurredAt"]) < end
        ]
        rows.sort(key=key, reverse=True)
        if cursor := params.get("cursor"):
            last = [a for a in rows if _event_id(owner, 0) + a["attemptId"] == cursor]
            if not last:
                return httpx.Response(400)
            rows = [a for a in rows if key(a) < key(last[0])]
        more = len(rows) > limit
        rows = rows[:limit]
        return httpx.Response(
            200,
            json={
                "asOf": iso(self.as_of),
                "items": [self._summary(a) for a in rows],
                "nextCursor": _event_id(owner, 0) + rows[-1]["attemptId"] if more else None,
            },
        )
