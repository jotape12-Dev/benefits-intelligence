from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid5
from zoneinfo import ZoneInfo

from app.operations.detector import RuleDetectorConfig, _reference_days
from app.operations.models import DailyUnitSummary, MerchantAlert, UnitProfile, daily_bounds
from app.operations.reports import ReportCluster

OPS_ALERT_NAMESPACE = UUID("f89495bc-ba5e-5c3b-bfc5-0bd7a5fcf3b0")
DEFAULT_DETECTOR_VERSION = "vitral-m5-1.1.0"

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
    observed_until: datetime | None = None,
) -> dict[str, Any]:
    """Converte MerchantAlert da REGRA para linha JSONL (D13: MAD roda só em sombra).

    `observed_until` marca um dia em curso: a janela termina na coleta, não na meia-noite futura.
    """
    if alert.detector != "rule":
        raise ValueError(
            f"D13: apenas alertas da regra principal ('rule') podem ser emitidos na fila "
            f"operacional; recebido detector={alert.detector!r} (MAD permanece apenas em sombra)."
        )
    signal = _ALERT_TO_SIGNAL[alert.alert_class]
    window_start, window_end = daily_bounds(alert.local_date, "America/Sao_Paulo")
    if observed_until is not None:
        if not window_start < observed_until <= window_end:
            raise ValueError("Coleta fora do dia analisado")
        window_end = observed_until
    first_dt = window_end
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
    published_coverage = round(min(max(coverage, 0.0), 1.0), 4)

    evidence: dict[str, Any] = {
        "source": source,
        "windowStartUtc": _iso_z(window_start),
        "windowEndUtc": _iso_z(window_end),
        "metric": metric,
        "observedValue": observed_val,
        "referenceValue": ref_val,
        "referenceSampleSize": alert.reference_size,
        "dataCoverageRatio": published_coverage if observed_until is None else None,
        "confirmedTechnicalFailures": alert.evidence.get("confirmedTechnicalFailures"),
        "categoryDeclines": alert.evidence.get("categoryDeclines"),
        "reportCount": alert.evidence.get("convergentDistinctReports"),
        "personalDeclines": alert.evidence.get("personalDeclinesExcluded"),
    }
    if observed_until is not None:
        evidence["partialWindow"] = True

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
    if cluster.second_distinct_at_utc is None or cluster.effective_distinct_count < 2:
        raise ValueError("Agrupamento sem dois relatos distintos")
    zone = ZoneInfo(unit.timezone)
    start_dt, _ = daily_bounds(cluster.window_start_utc.astimezone(zone).date(), unit.timezone)
    _, first_dt = daily_bounds(
        cluster.second_distinct_at_utc.astimezone(zone).date(), unit.timezone
    )
    _, end_dt = daily_bounds(cluster.window_end_utc.astimezone(zone).date(), unit.timezone)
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
            "windowStartUtc": _iso_z(start_dt),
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
    window_start, window_end = daily_bounds(summary.local_date, unit.timezone)
    first_dt = window_end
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
        "sampleSize": summary.eligible_attempts or 0,
        "trend": "UNKNOWN",
        "updatedAt": _iso_z(first_dt),
        "observedFact": observed_fact,
        "suggestedHypothesis": suggested_hyp,
        "nextCheck": next_check,
        "state": "OPEN",
        "version": 1,
        "evidence": {
            "source": source,
            "windowStartUtc": _iso_z(window_start),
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


def activity_records(
    daily: dict[tuple[str, date], DailyUnitSummary],
    units: dict[str, UnitProfile],
    day: date,
    alerts: Sequence[MerchantAlert],
) -> list[dict[str, Any]]:
    """Retrato do último dia fechado. Não sobrepõe sinais da regra nessa janela."""
    flagged = {a.merchant_id for a in alerts if a.local_date == day and a.detector == "rule"}
    cfg = RuleDetectorConfig()
    records = []
    for mid, unit in sorted(units.items()):
        cur = daily.get((mid, day))
        if mid in flagged or cur is None or not cur.expected_open_hours:
            continue
        if cur.eligible_attempts is None:  # Falha técnica não medida: não há taxa a informar.
            continue
        refs = [
            r
            for r in _reference_days(daily, mid, day)
            if r.avg_data_coverage >= cfg.min_data_coverage
        ]
        n = sum(r.eligible_attempts or 0 for r in refs)
        record = insufficient_data_ops_record(cur, unit)
        rate = cur.operational_rate.rate
        if (
            cur.approvals
            and rate is not None
            and cur.eligible_attempts >= cfg.min_window_eligible
            and cur.avg_data_coverage >= cfg.min_data_coverage
            and n >= cfg.min_reference_eligible
        ):
            reference = sum(r.confirmed_technical_failures or 0 for r in refs) / n
            if (rate - reference) * 100 >= cfg.min_delta_pp:
                continue
            record.update(
                displayStatus="RECENT_ACTIVITY",
                observedFact="Houve aprovações no último dia analisado.",
                suggestedHypothesis="A atividade observada não garante aceitação futura.",
                nextCheck="Conferir a categoria e o cadastro antes da visita.",
                trend="UP" if rate > reference else "DOWN" if rate < reference else "STABLE",
            )
            record["evidence"].update(
                observedValue=rate,
                referenceValue=reference,
                referenceSampleSize=n,
                confirmedTechnicalFailures=cur.confirmed_technical_failures,
                personalDeclines=cur.personal_declines,
            )
        records.append(record)
    return records


def consolidate_ops_records(records: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Mantém a identidade inicial e a evidência diária mais recente do episódio."""
    output: list[dict[str, Any]] = []
    latest: dict[tuple[str, str, str], int] = {}
    for rec in sorted(records, key=lambda r: r["firstDetectedAt"]):
        key = (rec["merchantId"], rec["category"], rec["signal"])
        if rec["displayStatus"] == "UNDER_VERIFICATION" and rec["signal"] != "REPORT_CLUSTER":
            idx = latest.get(key)
            if idx is not None:
                prior = output[idx]
                if prior["evidence"]["windowEndUtc"] == rec["evidence"]["windowStartUtc"]:
                    output[idx] = {
                        **rec,
                        "id": prior["id"],
                        "episodeKey": prior["episodeKey"],
                        "firstDetectedAt": prior["firstDetectedAt"],
                    }
                    continue
            latest[key] = len(output)
        output.append(rec)
    return output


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

    unique = consolidate_ops_records(unique)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as fh:
        for rec in unique:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return len(unique)
