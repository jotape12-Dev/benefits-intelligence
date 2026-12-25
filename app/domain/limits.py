import asyncio
from collections import deque
from collections.abc import Awaitable, Callable
from math import ceil
from threading import Lock
from time import monotonic


class UserLimiter:
    """Janela móvel local por identidade autenticada, para um único processo."""

    def __init__(self, limit: int, clock: Callable[[], float] = monotonic) -> None:
        if limit < 1:
            raise ValueError("Limite inválido")
        self.limit = limit
        self.clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = Lock()
        self._next_cleanup = 0.0

    def allow(self, user: str) -> bool:
        with self._lock:
            now = self.clock()
            if now >= self._next_cleanup:
                self._hits = {k: v for k, v in self._hits.items() if v[-1] > now - 60}
                self._next_cleanup = now + 60
            hits = self._hits.setdefault(user, deque())
            while hits and hits[0] <= now - 60:
                hits.popleft()
            if len(hits) >= self.limit:
                return False
            hits.append(now)
            return True

    def retry_after(self, user: str) -> int:
        """Segundos inteiros até a janela liberar a próxima solicitação (1 a 60)."""
        with self._lock:
            hits = self._hits.get(user)
            wait = hits[0] + 60 - self.clock() if hits else 0
            return min(60, max(1, ceil(wait)))


class ReadLimitExceeded(Exception):
    pass


class JavaFailure(Exception):
    def __init__(self, status: int, retry_after: int = 60, subject: str | None = None) -> None:
        self.status = status
        # Titular, só quando o Java autenticou o token e recusou o pedido.
        self.subject = subject
        # Sem informação do Java, um 429 espera a janela inteira.
        self.retry_after = retry_after


class ReadBudget:
    """Instanciar uma vez por diagnóstico, somente para leituras Java."""

    def __init__(self, limit: int = 3) -> None:
        self.limit = limit
        self.used = 0
        self.retried = False

    async def read[T](self, operation: Callable[[], Awaitable[T]]) -> T:
        while self.used < self.limit:
            self.used += 1
            try:
                return await operation()
            except (JavaFailure, TimeoutError, ConnectionError) as exc:
                if isinstance(exc, JavaFailure) and exc.status not in {502, 503, 504}:
                    raise
                if self.retried or self.used >= self.limit:
                    raise
                self.retried = True
        raise ReadLimitExceeded


async def within_deadline[T](
    operation: Callable[[ReadBudget], Awaitable[T]], timeout_ms: int = 8000
) -> T:
    async with asyncio.timeout(min(timeout_ms, 8000) / 1000):
        return await operation(ReadBudget())
