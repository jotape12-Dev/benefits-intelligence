import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Literal, Protocol, runtime_checkable
from uuid import uuid4

AIMode = Literal["rules", "replay", "live"]
AIStage = Literal["intent", "explanation"]


class ModelClientError(RuntimeError):
    def __init__(self, reason_code: str, message: str) -> None:
        super().__init__(message)
        self.reason_code = reason_code


class ModelUnavailableError(ModelClientError):
    def __init__(self, message: str = "Modelo indisponível") -> None:
        super().__init__("model_unavailable", message)


class ModelTimeoutError(ModelClientError):
    def __init__(self, message: str = "Tempo limite do modelo excedido") -> None:
        super().__init__("model_timeout", message)


class BudgetExceededError(ModelClientError):
    def __init__(self, message: str = "Orçamento externo insuficiente ou zerado") -> None:
        super().__init__("budget_exceeded", message)


@dataclass(frozen=True, slots=True)
class ModelRequest:
    stage: AIStage
    prompt_key: str
    payload: dict[str, object]
    max_output_tokens: int = 350
    timeout_ms: int = 8000


@dataclass(frozen=True, slots=True)
class ModelResponse:
    raw_text: str
    mode: AIMode
    used_real_model: bool
    model_name: str
    estimated_cost_usd: Decimal = Decimal("0")
    latency_ms: float = 0.0


@runtime_checkable
class ModelClient(Protocol):
    @property
    def mode(self) -> AIMode: ...

    def call(self, request: ModelRequest) -> ModelResponse: ...


class AtomicBudgetLedger:
    """Reserva atômica de orçamento antes da chamada e reconciliação após resposta (SPEC §10)."""

    def __init__(self, daily_budget_usd: Decimal = Decimal("0")) -> None:
        if daily_budget_usd < Decimal("0"):
            raise ValueError("daily_budget_usd deve ser >= 0")
        self._lock = threading.Lock()
        self._daily_budget_usd = daily_budget_usd
        self._spent_usd = Decimal("0")
        self._reservations: dict[str, Decimal] = {}

    @property
    def daily_budget_usd(self) -> Decimal:
        return self._daily_budget_usd

    @property
    def spent_usd(self) -> Decimal:
        with self._lock:
            return self._spent_usd

    @property
    def reserved_usd(self) -> Decimal:
        with self._lock:
            return sum(self._reservations.values(), Decimal("0"))

    def reserve(self, max_cost_usd: Decimal | None) -> str:
        if max_cost_usd is None or max_cost_usd <= Decimal("0"):
            raise BudgetExceededError("Custo máximo da chamada desconhecido; bloqueando modo live.")
        with self._lock:
            if self._daily_budget_usd <= Decimal("0"):
                raise BudgetExceededError(
                    "EXTERNAL_AI_DAILY_BUDGET_USD=0: chamadas pagas proibidas."
                )
            in_flight = sum(self._reservations.values(), Decimal("0"))
            if self._spent_usd + in_flight + max_cost_usd > self._daily_budget_usd:
                raise BudgetExceededError("Teto diário de orçamento externo atingido.")
            reservation_id = str(uuid4())
            self._reservations[reservation_id] = max_cost_usd
            return reservation_id

    def reconcile(self, reservation_id: str, actual_cost_usd: Decimal) -> None:
        if actual_cost_usd < Decimal("0"):
            raise ValueError("actual_cost_usd deve ser >= 0")
        with self._lock:
            if reservation_id not in self._reservations:
                raise KeyError(f"Reserva inexistente: {reservation_id}")
            del self._reservations[reservation_id]
            self._spent_usd += actual_cost_usd


class RulesModelClient:
    """Adaptador `rules`: modelo desligado, zero chamadas externas."""

    mode: AIMode = "rules"

    def call(self, request: ModelRequest) -> ModelResponse:
        raise ModelUnavailableError("AI_MODE=rules: inferência por modelo desabilitada.")


class ReplayModelClient:
    """Adaptador `replay`: serve respostas sintéticas versionadas de `fixtures/replay/`."""

    mode: AIMode = "replay"

    def __init__(self, fixture_path: Path) -> None:
        raw = json.loads(fixture_path.read_text(encoding="utf-8"))
        responses = raw.get("responses")
        if not isinstance(responses, dict):
            raise ValueError(f"Fixture de replay inválida em {fixture_path}")
        self._responses: dict[str, object] = responses

    def call(self, request: ModelRequest) -> ModelResponse:
        started = time.monotonic()
        if request.prompt_key not in self._responses:
            raise ModelUnavailableError(f"Chave de replay ausente: {request.prompt_key}")
        entry = self._responses[request.prompt_key]
        raw_text = entry if isinstance(entry, str) else json.dumps(entry, ensure_ascii=False)
        elapsed_ms = (time.monotonic() - started) * 1000.0
        return ModelResponse(
            raw_text=raw_text,
            mode="replay",
            used_real_model=False,
            model_name="replay-fixture-v1",
            estimated_cost_usd=Decimal("0"),
            latency_ms=elapsed_ms,
        )


LiveTransport = Callable[[ModelRequest], tuple[str, Decimal]]


@dataclass
class LiveModelClient:
    """Stub `live` com barreira rígida de credencial e orçamento atômico (custo zero padrão)."""

    api_key: str | None = field(default=None, repr=False)
    model_name: str = "unconfigured-live-model"
    budget: AtomicBudgetLedger = field(default_factory=lambda: AtomicBudgetLedger(Decimal("0")))
    max_call_cost_usd: Decimal | None = None
    transport: LiveTransport | None = None
    mode: AIMode = "live"

    def call(self, request: ModelRequest) -> ModelResponse:
        if not self.api_key or not self.api_key.strip():
            raise ModelUnavailableError("Credencial ausente: live não avaliado.")
        if self.budget.daily_budget_usd <= Decimal("0"):
            raise BudgetExceededError("EXTERNAL_AI_DAILY_BUDGET_USD=0: live desabilitado.")
        if self.transport is None:
            raise ModelUnavailableError("Transporte live não configurado: live não avaliado.")

        reservation_id = self.budget.reserve(self.max_call_cost_usd)
        started = time.monotonic()
        actual_cost = Decimal("0")
        try:
            raw_text, actual_cost = self.transport(request)
            elapsed_ms = (time.monotonic() - started) * 1000.0
            if elapsed_ms > request.timeout_ms:
                raise ModelTimeoutError(f"Resposta excedeu {request.timeout_ms} ms.")
            return ModelResponse(
                raw_text=raw_text,
                mode="live",
                used_real_model=True,
                model_name=self.model_name,
                estimated_cost_usd=actual_cost,
                latency_ms=elapsed_ms,
            )
        finally:
            self.budget.reconcile(reservation_id, actual_cost)
