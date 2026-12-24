"""Coleta do dia em curso no Java, junção com histórico sintético e regra atual do detector.

Só para a demo local. Quem decide se há alerta é o RuleAnomalyDetector, sem regra própria aqui.
"""

import json
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from app.operations import (
    MerchantAlert,
    MerchantReport,
    RuleAnomalyDetector,
    UnitProfile,
    WindowAggregate,
    aggregate_daily_24h,
    alert_to_ops_record,
    load_aggregates,
    make_ops_alert_id,
)
from app.operations.contract import UNITS, ZONE, validate_alert
from app.operations.exporter import DEFAULT_DETECTOR_VERSION
from app.operations.models import DailyUnitSummary, daily_bounds
from scripts.m5_validate import validate_aggregates

RESTAURANT = "00000000-0000-0000-0000-000000000003"
MARKET = "00000000-0000-0000-0000-000000000005"
# Correspondência fixa e inventada: o Java só tem id e categoria, o catálogo tem nome e bairro.
SHOPS = {RESTAURANT: "unit-013", MARKET: "unit-043"}
CATALOG = {
    java: next(mid for mid, unit in UNITS.items() if unit["unitCode"] == code)
    for java, code in SHOPS.items()
}
HISTORY_START = date(2026, 9, 21)  # Primeira segunda-feira do gerador M5.
HISTORY_WEEKS = 4
LINK = "O nome vem do catálogo fictício: a ligação com o estabelecimento do Java é fixa nesta demo."


def java_windows(payload: dict[str, Any], day: date, out: Path) -> list[WindowAggregate]:
    """Tira as linhas de `windows`, troca o id do Java pelo do catálogo e valida antes de usar."""
    if payload["day"] != day.isoformat() or payload["timezone"] != str(ZONE):
        raise ValueError("Agregados de outro dia ou fuso")
    rows = payload["windows"]
    if {row["merchantId"] for row in rows} != set(CATALOG):
        raise ValueError("Estabelecimentos do Java diferentes dos dois mapeados")
    mapped = [{**row, "merchantId": CATALOG[row["merchantId"]]} for row in rows]
    if any(
        row["source"] != "JAVA" or row["category"] != UNITS[row["merchantId"]]["category"]
        for row in mapped
    ):
        raise ValueError("Origem ou categoria incompatível com o catálogo")
    out.write_text("".join(json.dumps(row) + "\n" for row in mapped), encoding="utf-8")
    errors, _ = validate_aggregates(out, set(CATALOG.values()), java=True)
    if errors:
        raise ValueError("Agregados do Java inválidos: " + errors[0])
    windows = load_aggregates(out)
    if any(window.local_date != day for window in windows):
        raise ValueError("Janela fora do dia pedido")
    return windows


def synthetic_history(aggregates: Path, day: date) -> list[WindowAggregate]:
    """Desloca 4 semanas inteiras do gerador para as 4 semanas de calendário antes da atual."""
    monday = day - timedelta(days=day.weekday())
    shift = monday - timedelta(weeks=HISTORY_WEEKS) - HISTORY_START
    end = HISTORY_START + timedelta(weeks=HISTORY_WEEKS)
    return [
        replace(
            row,
            window_start_utc=row.window_start_utc + shift,
            window_end_utc=row.window_end_utc + shift,
        )
        for row in load_aggregates(aggregates)
        if row.merchant_id in CATALOG.values() and HISTORY_START <= row.local_date < end
    ]


def alert_record(
    alert: MerchantAlert, today: DailyUnitSummary, collected: datetime
) -> dict[str, Any]:
    record = alert_to_ops_record(alert, source="JAVA_API", observed_until=collected)
    count = alert.evidence["convergentDistinctReports"]
    record["observedFact"] = (
        "Nas horas publicadas pelo Java, as recusas por categoria passaram da referência, um "
        "histórico sintético. A taxa não é a do dia: horas com 1 a 4 tentativas ficam fora "
        f"(ocultas: {today.suppressed_windows}). Os {count} relatos são sintéticos e saem do mesmo "
        "roteiro das recusas: não são confirmação independente."
    )
    record["nextCheck"] += " " + LINK
    record["evidence"].update(
        referenceSource="SYNTHETIC",
        reportSource="SYNTHETIC",
        hiddenWindows=today.suppressed_windows,
    )
    return record


def no_signal_record(
    unit: UnitProfile, today: DailyUnitSummary, collected: datetime
) -> dict[str, Any]:
    """Linha informativa. Mantém a loja visível sem acusá-la e sem inventar taxa."""
    published = today.approvals + today.category_declines
    alert_id, episode = make_ops_alert_id(
        merchant_id=unit.merchant_id,
        category=unit.category,
        signal="CATEGORY_MISMATCH",
        first_detected_at_utc=collected,
    )
    stamp = collected.isoformat().replace("+00:00", "Z")
    seen = today.total_non_suppressed_events > 0
    return {
        "schemaVersion": "1.0.0",
        "id": alert_id,
        "episodeKey": episode,
        "firstDetectedAt": stamp,
        "displayStatus": "INSUFFICIENT_DATA",
        "detectorVersion": DEFAULT_DETECTOR_VERSION,
        "merchantId": unit.merchant_id,
        "category": unit.category,
        "signal": "CATEGORY_MISMATCH",
        "sampleSize": published,
        "trend": "UNKNOWN",
        "updatedAt": stamp,
        "observedFact": (
            "O que o Java publicou neste dia não atende à regra de categoria. "
            "Horas com 1 a 4 tentativas ficam ocultas. " + LINK
        ),
        "suggestedHypothesis": "Não há base para atribuir problema à loja.",
        "nextCheck": "Aguardar mais tentativas e relatos distintos.",
        "state": "OPEN",
        "version": 1,
        "evidence": {
            "source": "JAVA_API",
            "windowStartUtc": daily_bounds(today.local_date, unit.timezone)[0]
            .isoformat()
            .replace("+00:00", "Z"),
            "windowEndUtc": stamp,
            "metric": "RATE",
            "observedValue": today.category_decline_rate,
            "referenceValue": None,
            "referenceSampleSize": None,
            "dataCoverageRatio": None,
            "confirmedTechnicalFailures": None,
            "categoryDeclines": today.category_declines if seen else None,
            "personalDeclines": today.personal_declines if seen else None,
            "partialWindow": True,
            "hiddenWindows": today.suppressed_windows,
        },
    }


def evaluate(
    windows: Sequence[WindowAggregate],
    history: Sequence[WindowAggregate],
    reports: Sequence[MerchantReport],
    units: dict[str, UnitProfile],
    day: date,
    collected: datetime,
) -> list[dict[str, Any]]:
    """Uma linha por loja do Java: alerta quando a regra atual dispara, informativo quando não."""
    collected = collected.astimezone(UTC).replace(microsecond=0)
    shops = {mid: units[mid] for mid in CATALOG.values()}
    daily = aggregate_daily_24h([*history, *windows], shops)
    alerts = {
        alert.merchant_id: alert
        for alert in RuleAnomalyDetector().detect(
            units=shops, daily=daily, reports=reports, start_date=day, end_date=day
        )
    }
    records = [
        alert_record(alerts[mid], daily[(mid, day)], collected)
        if mid in alerts
        else no_signal_record(unit, daily[(mid, day)], collected)
        for mid, unit in shops.items()
    ]
    for record in records:
        validate_alert(record, detector=True)
    return records


def publish(records: list[dict[str, Any]], out: Path) -> None:
    """Troca o arquivo inteiro. Um alerta que continua mantém o instante da primeira detecção."""
    previous = {}
    if out.exists():
        rows = (json.loads(line) for line in out.read_text(encoding="utf-8").splitlines())
        previous = {row["id"]: row for row in rows}
    lines = []
    for record in records:
        old = previous.get(record["id"])
        if old and old["displayStatus"] == record["displayStatus"]:
            record = {**record, "firstDetectedAt": old["firstDetectedAt"]}
        lines.append(json.dumps(record, ensure_ascii=False) + "\n")
    tmp = out.with_suffix(".tmp")
    tmp.write_text("".join(lines), encoding="utf-8")
    tmp.replace(out)
