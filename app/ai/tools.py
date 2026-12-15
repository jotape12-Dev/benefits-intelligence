from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import cast

from app.integrations.java import JavaClient
from app.retrieval.models import VALID_CATEGORIES, PolicyCategory, PolicySearchResult

ALLOWED_TOOLS: frozenset[str] = frozenset(
    {
        "list_my_attempts",
        "get_my_attempt",
        "search_policy",
    }
)

# Chaves que o modelo JAMAIS pode enviar: identidade/destino pertencem ao servidor.
_FORBIDDEN_ARGUMENT_KEYS: frozenset[str] = frozenset(
    {
        "token",
        "authorization",
        "bearer",
        "owner_id",
        "ownerId",
        "user_id",
        "userId",
        "perfil",
        "role",
        "base_url",
        "baseUrl",
        "url",
        "host",
        "sql",
    }
)

PolicySearcher = Callable[[str, datetime, PolicyCategory | None, int], PolicySearchResult]


class ToolViolationError(ValueError):
    """Lançada quando o modelo tenta chamar ferramenta proibida ou argumento indevido."""


@dataclass(frozen=True, slots=True)
class ServerToolContext:
    """Identidade e relógio controlados pelo servidor; nunca expostos ao modelo."""

    token: str = field(repr=False)
    decision_at: datetime


class ToolDispatcher:
    """Executa SOMENTE list_my_attempts, get_my_attempt e search_policy (identidade do servidor)."""

    def __init__(
        self,
        *,
        java_client: JavaClient,
        policy_searcher: PolicySearcher | None = None,
        max_java_reads: int = 3,
    ) -> None:
        if max_java_reads <= 0:
            raise ValueError("max_java_reads deve ser positivo")
        self._java_client = java_client
        self._policy_searcher = policy_searcher
        self._max_java_reads = max_java_reads
        self._java_reads_used = 0

    @property
    def java_reads_used(self) -> int:
        return self._java_reads_used

    async def execute(
        self,
        tool_name: str,
        arguments: Mapping[str, object],
        *,
        context: ServerToolContext,
    ) -> dict[str, object]:
        if tool_name not in ALLOWED_TOOLS:
            raise ToolViolationError(f"Ferramenta não permitida: {tool_name!r}")

        forbidden = set(arguments.keys()) & _FORBIDDEN_ARGUMENT_KEYS
        if forbidden:
            raise ToolViolationError(
                f"Argumentos de identidade/destino proibidos: {sorted(forbidden)}"
            )

        if tool_name == "list_my_attempts":
            return await self._exec_list_my_attempts(arguments, context)
        if tool_name == "get_my_attempt":
            return await self._exec_get_my_attempt(arguments, context)
        return self._exec_search_policy(arguments, context)

    async def _exec_list_my_attempts(
        self,
        arguments: Mapping[str, object],
        context: ServerToolContext,
    ) -> dict[str, object]:
        unknown = set(arguments.keys()) - {"limit"}
        if unknown:
            raise ToolViolationError(f"Argumentos desconhecidos em list_my_attempts: {unknown}")

        limit = arguments.get("limit", 20)
        if type(limit) is not int or not (1 <= limit <= 50):
            raise ToolViolationError("limit deve ser inteiro entre 1 e 50")

        self._consume_java_read()
        attempts = await self._java_client.list_my_attempts(token=context.token)
        return {"attempts": attempts[:limit]}

    async def _exec_get_my_attempt(
        self,
        arguments: Mapping[str, object],
        context: ServerToolContext,
    ) -> dict[str, object]:
        unknown = set(arguments.keys()) - {"attempt_id"}
        if unknown:
            raise ToolViolationError(f"Argumentos desconhecidos em get_my_attempt: {unknown}")

        attempt_id = arguments.get("attempt_id")
        if not isinstance(attempt_id, str) or not attempt_id.strip() or " " in attempt_id:
            raise ToolViolationError("attempt_id deve ser string opaca não vazia sem espaços")

        self._consume_java_read()
        attempt = await self._java_client.get_my_attempt(
            token=context.token,
            attempt_id=attempt_id,
        )
        return {"attempt": attempt}

    def _exec_search_policy(
        self,
        arguments: Mapping[str, object],
        context: ServerToolContext,
    ) -> dict[str, object]:
        if self._policy_searcher is None:
            raise ToolViolationError("search_policy não configurado neste dispatcher")

        unknown = set(arguments.keys()) - {"query", "category", "limit"}
        if unknown:
            raise ToolViolationError(f"Argumentos desconhecidos em search_policy: {unknown}")

        query = arguments.get("query")
        if not isinstance(query, str) or not (1 <= len(query.strip()) <= 500):
            raise ToolViolationError("query deve ser string entre 1 e 500 caracteres")

        category_raw = arguments.get("category")
        category: PolicyCategory | None = None
        if category_raw is not None:
            if not isinstance(category_raw, str) or category_raw not in VALID_CATEGORIES:
                raise ToolViolationError(f"category inválida: {category_raw!r}")
            category = cast(PolicyCategory, category_raw)

        limit = arguments.get("limit", 3)
        if type(limit) is not int or not (1 <= limit <= 5):
            raise ToolViolationError("limit em search_policy deve ser inteiro entre 1 e 5")

        result = self._policy_searcher(query, context.decision_at, category, limit)
        return {
            "citations": [c.to_full_citation() for c in result.citations],
            "conflictDetected": result.conflict_detected,
            "requiresHumanReview": result.requires_human_review,
        }

    def _consume_java_read(self) -> None:
        if self._java_reads_used >= self._max_java_reads:
            raise ToolViolationError(
                f"Limite de leituras Java atingido ({self._max_java_reads} por diagnóstico)"
            )
        self._java_reads_used += 1
