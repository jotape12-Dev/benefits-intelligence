import json
import logging
from time import monotonic_ns
from uuid import UUID

from app.domain.balance import MAX_READS
from app.domain.models import Outcome


def record(
    request_id: UUID, started_ns: int, result: Outcome | int, reads: int = 0, *, mode: str = "RULES"
) -> None:
    if mode not in ("LIVE", "RULES", "REPLAY"):
        raise ValueError("Modo inválido")
    if not isinstance(request_id, UUID) or type(reads) is not int or not 0 <= reads <= MAX_READS:
        raise ValueError("Metadados inválidos")
    if isinstance(result, Outcome):
        label = result.value
    elif type(result) is int and result in {201, 401, 403, 404, 409, 422, 429, 503}:
        label = str(result)
    else:
        raise ValueError("Resultado inválido")
    event = {
        "requestId": str(request_id),
        "durationMs": (monotonic_ns() - started_ns) // 1_000_000,
        "mode": mode,
        "result": label,
        "javaReads": reads,
    }
    logging.getLogger("app.telemetry").info("%s", json.dumps(event))
