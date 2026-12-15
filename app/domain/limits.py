import asyncio
from collections import deque
from collections.abc import Awaitable, Callable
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


class ReadLimitExceeded(Exception):
    pass


class JavaFailure(Exception):
    def __init__(self, status: int) -> None:
        self.status = status


class ReadBudget:
    """Instanciar uma vez por diagnóstico, somente para leituras Java."""

    def __init__(self) -> None:
        self.used = 0
        self.retried = False

    async def read[T](self, operation: Callable[[], Awaitable[T]]) -> T:
        while self.used < 3:
            self.used += 1
            try:
                return await operation()
            except (JavaFailure, TimeoutError, ConnectionError) as exc:
                if isinstance(exc, JavaFailure) and exc.status not in {502, 503, 504}:
                    raise
                if self.retried or self.used >= 3:
                    raise
                self.retried = True
        raise ReadLimitExceeded


async def within_deadline[T](
    operation: Callable[[ReadBudget], Awaitable[T]], timeout_ms: int = 8000
) -> T:
    async with asyncio.timeout(min(timeout_ms, 8000) / 1000):
        return await operation(ReadBudget())
