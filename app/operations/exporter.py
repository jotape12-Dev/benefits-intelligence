from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid5
from zoneinfo import ZoneInfo

from app.operations.models import DailyUnitSummary, MerchantAlert, UnitProfile
from app.operations.reports import ReportCluster

OPS_ALERT_NAMESPACE = UUID("f89495bc-ba5e-5c3b-bfc5-0bd7a5fcf3b0")
DEFAULT_DETECTOR_VERSION = "vitral-m5-1.0.0"

_ALERT_TO_SIGNAL: dict[str, str] = {
    "TERMINAL_OUTAGE": "TECHNICAL_FAILURE_RATE",
    "VOLUME_DROP": "ACTIVITY_DROP",
    "CATEGORY_MISMATCH_DRIFT": "CATEGORY_MISMATCH",
}

# Templates fixos auditáveis (SPEC §8 M6 / contracts/ops-alerts.schema.json):
# nunca usar texto livre de modelo, relatos brutos, coordenadas ou dados de titulares.
_TEMPLATES: dict[str, tuple[str, str, str]] = {
    "TECHNICAL_FAILURE_RATE": (
        "A taxa de falhas técnicas ficou acima da referência histórica da unidade.",
        "Pode haver instabilidade temporária no terminal ou na adquirente.",
        "Verificar conectividade e registros agregados da unidade antes de qualquer ação.",
    ),
    "ACTIVITY_DROP": (
        "O volume de tentativas diminuiu abaixo da referência com cobertura de dados normal.",
        "Uma alteração de horário ou fechamento local pode explicar a queda.",
        "Conferir o horário de funcionamento e o calendário da unidade.",
    ),
    "CATEGORY_MISMATCH": (
        "Houve alta de recusas por categoria corroborada por relatos agregados.",
        "Pode haver divergência entre a categoria cadastrada e a configurada no terminal.",
        "Validar o cadastro de categoria da unidade junto à equipe de credenciamento.",
    ),
    "REPORT_CLUSTER": (
        "Foram agrupados relatos distintos recentes para a unidade no mesmo período.",
        "Os relatos convergentes sugerem possível ocorrência operacional na loja.",
        "Cruzar os relatos agrupados com os agregados mais recentes da unidade.",
    ),
    "INSUFFICIENT_DATA": (
        "A amostra agregada na janela não permite avaliar a taxa técnica com segurança.",
        "Ainda não há base estatística para atribuir falha à unidade.",
        "Aguardar nova janela com volume elegível suficiente.",
    ),
}


def _iso_z(dt: datetime) -> str:
    return dt.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def make_ops_alert_id(
    *,
    merchant_id: str,
    category: str,
    signal: str,
    first_detected_at_utc: datetime,
    timezone: str = "America/Sao_Paulo",
) -> tuple[str, str]:
    """Gera (id UUIDv5, episodeKey) conforme contracts/ops-alerts.schema.json."""
    local_day = first_detected_at_utc.astimezone(ZoneInfo(timezone)).date().isoformat()
    episode_key = f"{merchant_id.lower()}|{category}|{signal}|{local_day}"
    alert_id = str(uuid5(OPS_ALERT_NAMESPACE, episode_key))
    return alert_id, episode_key


def alert_to_ops_record(
    alert: MerchantAlert,
    *,
    detector_version: str = DEFAULT_DETECTOR_VERSION,
    source: str = "SYNTHETIC",
) -> dict[str, Any]:
    """Converte MerchantAlert interno para linha JSONL compatível com ops-alerts.schema.json."""
    signal = _ALERT_TO_SIGNAL[alert.alert_class]
    first_dt = alert.detected_at_utc.astimezone(UTC)
    window_end = first_dt + timedelta(hours=24)
    alert_id, episode_key = make_ops_alert_id(
        merchant_id=alert.merchant_id,
        category=alert.category,
        signal=signal,
        first_detected_at_utc=first_dt,
    )
    observed_fact, suggested_hyp, next_check = _TEMPLATES[signal]

    if signal == "ACTIVITY_DROP":
        metric = "COUNT"
        trend = "DOWN"
        observed_val: float | int | None = alert.sample_size
        ref_val: float | int | None = alert.reference_size
    else:
        metric = "RATE"
        trend = "UP"
        observed_val = alert.current_rate
        ref_val = alert.reference_rate

    cov_raw = alert.evidence.get("dataCoverageRatio")
    coverage = float(cov_raw) if isinstance(cov_raw, (int, float)) else 1.0

    evidence: dict[str, Any] = {
        "source": source,
        "windowStartUtc": _iso_z(first_dt),
        "windowEndUtc": _iso_z(window_end),
        "metric": metric,
        "observedValue": observed_val,
        "referenceValue": ref_val,
        "referenceSampleSize": alert.reference_size,
        "dataCoverageRatio": round(min(max(coverage, 0.0), 1.0), 4),
        "confirmedTechnicalFailures": alert.evidence.get("confirmedTechnicalFailures"),
        "categoryDeclines": alert.evidence.get("categoryDeclines"),
        "reportCount": alert.evidence.get("convergentDistinctReports"),
        "personalDeclines": alert.evidence.get("personalDeclinesExcluded"),
    }

    return {
        "schemaVersion": "1.0.0",
        "id": alert_id,
        "episodeKey": episode_key,
        "firstDetectedAt": _iso_z(first_dt),
        "displayStatus": "UNDER_VERIFICATION",
        "detectorVersion": detector_version,
        "merchantId": alert.merchant_id.lower(),
        "category": alert.category,
        "signal": signal,
        "sampleSize": alert.sample_size,
        "trend": trend,
        "updatedAt": _iso_z(first_dt),
        "observedFact": observed_fact,
        "suggestedHypothesis": suggested_hyp,
        "nextCheck": next_check,
        "state": "OPEN",
        "version": 1,
        "evidence": evidence,
    }


def cluster_to_ops_record(
    cluster: ReportCluster,
    unit: UnitProfile,
    *,
    detector_version: str = DEFAULT_DETECTOR_VERSION,
    source: str = "SYNTHETIC",
) -> dict[str, Any]:
    """Converte cluster de relatos distintos (M6) para linha JSONL sem expor relato bruto."""
    signal = "REPORT_CLUSTER"
    first_dt = cluster.window_start_utc.astimezone(UTC)
    end_dt = max(cluster.window_end_utc.astimezone(UTC), first_dt + timedelta(hours=1))
    alert_id, episode_key = make_ops_alert_id(
        merchant_id=cluster.merchant_id,
        category=unit.category,
        signal=signal,
        first_detected_at_utc=first_dt,
        timezone=unit.timezone,
    )
    observed_fact, suggested_hyp, next_check = _TEMPLATES[signal]
    return {
        "schemaVersion": "1.0.0",
        "id": alert_id,
        "episodeKey": episode_key,
        "firstDetectedAt": _iso_z(first_dt),
        "displayStatus": "UNDER_VERIFICATION",
        "detectorVersion": detector_version,
        "merchantId": cluster.merchant_id.lower(),
        "category": unit.category,
        "signal": signal,
        "sampleSize": cluster.effective_distinct_count,
        "trend": "UP",
        "updatedAt": _iso_z(end_dt),
        "observedFact": observed_fact,
        "suggestedHypothesis": suggested_hyp,
        "nextCheck": next_check,
        "state": "OPEN",
        "version": 1,
        "evidence": {
            "source": source,
            "windowStartUtc": _iso_z(first_dt),
            "windowEndUtc": _iso_z(end_dt),
            "metric": "COUNT",
            "observedValue": cluster.effective_distinct_count,
            "referenceValue": None,
            "referenceSampleSize": None,
            "dataCoverageRatio": None,
            "reportCount": cluster.effective_distinct_count,
        },
    }


def insufficient_data_ops_record(
    summary: DailyUnitSummary,
    unit: UnitProfile,
    *,
    detector_version: str = DEFAULT_DETECTOR_VERSION,
    source: str = "SYNTHETIC",
) -> dict[str, Any]:
    """Linha informativa INSUFFICIENT_DATA (não acusa a loja; taxa nula sem denominador)."""
    signal = "TECHNICAL_FAILURE_RATE"
    first_dt = summary.first_window_utc.astimezone(UTC)
    window_end = first_dt + timedelta(hours=24)
    alert_id, episode_key = make_ops_alert_id(
        merchant_id=summary.merchant_id,
        category=unit.category,
        signal=signal,
        first_detected_at_utc=first_dt,
        timezone=unit.timezone,
    )
    observed_fact, suggested_hyp, next_check = _TEMPLATES["INSUFFICIENT_DATA"]
    return {
        "schemaVersion": "1.0.0",
        "id": alert_id,
        "episodeKey": episode_key,
        "firstDetectedAt": _iso_z(first_dt),
        "displayStatus": "INSUFFICIENT_DATA",
        "detectorVersion": detector_version,
        "merchantId": summary.merchant_id.lower(),
        "category": unit.category,
        "signal": signal,
        "sampleSize": summary.eligible_attempts,
        "trend": "UNKNOWN",
        "updatedAt": _iso_z(first_dt),
        "observedFact": observed_fact,
        "suggestedHypothesis": suggested_hyp,
        "nextCheck": next_check,
        "state": "OPEN",
        "version": 1,
        "evidence": {
            "source": source,
            "windowStartUtc": _iso_z(first_dt),
            "windowEndUtc": _iso_z(window_end),
            "metric": "RATE",
            "observedValue": None,
            "referenceValue": None,
            "referenceSampleSize": None,
            "dataCoverageRatio": round(min(max(summary.avg_data_coverage, 0.0), 1.0), 4),
            "confirmedTechnicalFailures": None,
            "personalDeclines": None,
        },
    }


def write_ops_alerts_jsonl(records: Sequence[dict[str, Any]], out_path: Path) -> int:
    """Grava alertas deduplicados por `id` (1 alerta por linha JSONL)."""
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for rec in records:
        rec_id = str(rec["id"])
        if rec_id in seen:
            continue
        seen.add(rec_id)
        unique.append(rec)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as fh:
        for rec in unique:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return len(unique)
