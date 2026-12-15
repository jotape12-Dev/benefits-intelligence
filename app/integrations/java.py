from collections.abc import Mapping
from typing import Protocol

type Attempt = Mapping[str, object]


class JavaClient(Protocol):
    """Porta provisória de leitura até a definição do contrato Java."""

    async def get_my_attempt(self, *, token: str, attempt_id: str) -> Attempt | None: ...

    async def list_my_attempts(self, *, token: str) -> list[Attempt]: ...


class FakeJavaClient:
    """Somente testes. Cada token sintético identifica seu conjunto de fixtures."""

    def __init__(self, fixtures: Mapping[str, Mapping[str, Attempt]]) -> None:
        self._fixtures = fixtures

    def _authorized(self, token: str) -> Mapping[str, Attempt]:
        if not token or token not in self._fixtures:
            raise PermissionError("Sessão inválida")
        return self._fixtures[token]

    async def get_my_attempt(self, *, token: str, attempt_id: str) -> Attempt | None:
        return self._authorized(token).get(attempt_id)

    async def list_my_attempts(self, *, token: str) -> list[Attempt]:
        return list(self._authorized(token).values())
