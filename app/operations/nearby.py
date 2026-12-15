"""Alternativas próximas: filtra antes de ordenar e não guarda localização."""

from datetime import date, datetime
from math import asin, cos, radians, sin, sqrt
from typing import Any

from app.operations.contract import UNITS, ZONE, Alert

RANK = {"RECENT_ACTIVITY": 0, "INSUFFICIENT_DATA": 1, "UNDER_VERIFICATION": 2}
LABELS = {
    "RECENT_ACTIVITY": "atividade recente",
    "INSUFFICIENT_DATA": "dados insuficientes",
    "UNDER_VERIFICATION": "informação em verificação",
}


def status(merchant_id: str, alerts: list[Alert]) -> tuple[str, date | None]:
    """Sinal descartado ou resolvido não conta; sem sinal não se presume atividade."""
    live = [
        a
        for a in alerts
        if a["merchantId"] == merchant_id and a["state"] not in {"DISMISSED", "RESOLVED"}
    ]
    if not live:
        return "INSUFFICIENT_DATA", None
    latest = max(
        live,
        key=lambda a: (
            a["displayStatus"] == "UNDER_VERIFICATION",
            datetime.fromisoformat(a["updatedAt"]),
        ),
    )
    return latest["displayStatus"], datetime.fromisoformat(latest["updatedAt"]).astimezone(
        ZONE
    ).date()


def distance_m(lat: float, lon: float, other: dict[str, float]) -> float:
    a, b = radians(lat), radians(other["lat"])
    h = sin((b - a) / 2) ** 2 + cos(a) * cos(b) * sin(radians(other["lon"] - lon) / 2) ** 2
    return 12_742_000 * asin(sqrt(h))


def nearby(
    category: str,
    alerts: list[Alert],
    today: date,
    *,
    point: tuple[float, float] | None = None,
    radius_m: int = 2000,
    neighborhood: str | None = None,
) -> list[dict[str, Any]]:
    # Duas casas decimais (cerca de 1 km): a posição precisa não entra no cálculo.
    origin = (round(point[0], 2), round(point[1], 2)) if point else None
    found = []
    for merchant_id, unit in UNITS.items():
        if unit["category"] != category or date.fromisoformat(unit["openedAt"]) > today:
            continue
        distance = None
        if origin:
            exact = distance_m(*origin, unit["coordinates"])
            if exact > radius_m:
                continue
            distance = max(1, round(exact / 500)) * 500
        elif unit["neighborhood"].casefold() != (neighborhood or "").strip().casefold():
            continue
        signal, as_of = status(merchant_id, alerts)
        found.append(
            {
                "merchantId": merchant_id,
                "name": unit["name"],
                "category": category,
                "neighborhood": unit["neighborhood"],
                "approximateDistanceM": distance,
                "status": signal,
                "statusLabel": LABELS[signal],
                "dataAsOf": as_of,
            }
        )
    found.sort(key=lambda m: (m["approximateDistanceM"] or 0, RANK[m["status"]], m["name"]))
    return found[:20]
