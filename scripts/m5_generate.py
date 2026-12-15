#!/usr/bin/env python3
"""Gerador determinístico de dados M5 (Merchant Intelligence — SPEC §8).

Gera 60 unidades fictícias e 12 semanas de atividade horária UTC por mecanismo
físico, com separação estrita entre entradas (units.json, aggregates.jsonl,
reports.jsonl) e rótulos (incidents_ground_truth.jsonl).

Totalmente reproduzível: duas execuções com a mesma seed produzem arquivos
byte-a-byte idênticos.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

SCHEMA_VERSION = "1.0.0"
MIN_DISCLOSURE_K = 5
TZ_NAME = "America/Sao_Paulo"
SP_TZ = ZoneInfo(TZ_NAME)

# Horizonte de 12 semanas fechadas (segunda 2026-09-21 a domingo 2026-12-13)
START_DATE = date(2026, 9, 21)
NUM_WEEKS = 12
NUM_DAYS = NUM_WEEKS * 7  # 84 dias

# Feriados nacionais públicos do Brasil em 2026 dentro da janela (calendário público, não dado de
# negócio)
BR_NATIONAL_HOLIDAYS_2026 = {
    date(2026, 10, 12): "Nossa Senhora Aparecida (feriado nacional público BR 2026)",
    date(2026, 11, 2): "Finados (feriado nacional público BR 2026)",
    date(
        2026, 11, 20
    ): "Dia Nacional de Zumbi e da Consciência Negra (feriado nacional público BR 2026)",
}
SYNTHETIC_MUNICIPAL_HOLIDAY = {
    date(
        2026, 12, 8
    ): "Aniversário da Cidade Sintética (feriado municipal fictício de controle no split test)",
}

NEIGHBORHOODS = [
    ("Bairro Aurora", -23.545, -46.635),
    ("Vila Horizonte", -23.552, -46.625),
    ("Parque Cedro", -23.560, -46.642),
    ("Jardim Brisa", -23.538, -46.618),
    ("Centro Cívico", -23.550, -46.630),
    ("Setor Mirante", -23.565, -46.620),
]

REFEICAO_PREFIXES = [
    "Cantina",
    "Bistrô",
    "Restaurante",
    "Cozinha",
    "Refeitório",
    "Sabor",
    "Mesa",
    "Prato",
    "Espaço",
    "Casa",
]
ALIMENTACAO_PREFIXES = [
    "Mercado",
    "Empório",
    "Mercearia",
    "Hortifruti",
    "Armazém",
    "Quitanda",
    "Despensa",
    "Feira",
    "MiniMercado",
    "SuperSintético",
]
NAME_SUFFIXES = [
    "Central",
    "Norte",
    "Sul",
    "Leste",
    "Oeste",
    "da Praça",
    "do Parque",
    "Estação",
    "Jardim",
    "Avenida",
]

WEEKDAY_KEYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

PROVENANCE_BLOCK = {
    "javaM1Provided": [
        "approvals",
        "personalDeclines",
        "categoryDeclines",
        "pendingOrExpiredCount",
        "unknownCauses",
    ],
    "simulatedInM5": [
        "confirmedTechnicalFailures",
        "dataCoverageRatio",
    ],
    "distinctOwnersLimitation": (
        "k=5 aplicado sobre total de eventos na janela; titulares distintos não é calculável "
        "no agregado porque ownerId é excluído por privacidade."
    ),
}


def deterministic_uuid(rng: random.Random) -> str:
    return str(uuid.UUID(int=rng.getrandbits(128), version=4))


def poisson(rng: random.Random, lam: float) -> int:
    if lam <= 0.0:
        return 0
    if lam > 30.0:
        val = int(round(rng.gauss(lam, math.sqrt(lam))))
        return max(0, val)
    limit = math.exp(-lam)
    k = 0
    p = 1.0
    while True:
        k += 1
        p *= rng.random()
        if p <= limit:
            return k - 1


def split_for_day(d: date) -> str:
    week_idx = (d - START_DATE).days // 7  # 0..11
    if week_idx < 6:
        return "train"
    if week_idx < 9:
        return "validation"
    return "test"


def build_units(rng: random.Random) -> list[dict[str, Any]]:
    units: list[dict[str, Any]] = []
    for i in range(60):
        category = "REFEICAO" if i < 30 else "ALIMENTACAO"
        nb_name, base_lat, base_lon = NEIGHBORHOODS[i % len(NEIGHBORHOODS)]
        lat = round(base_lat + rng.uniform(-0.008, 0.008), 6)
        lon = round(base_lon + rng.uniform(-0.008, 0.008), 6)

        # Criar 2 pares de unidades com nome semelhante no mesmo bairro (para relatos ambíguos)
        if i == 0:
            name = "Cantina Aurora Sul"
            nb_name = "Bairro Aurora"
        elif i == 1:
            name = "Cantina Aurora Norte"
            nb_name = "Bairro Aurora"
        elif i == 30:
            name = "Mercado Cedro Central"
            nb_name = "Parque Cedro"
        elif i == 31:
            name = "Mercado Cedro Oeste"
            nb_name = "Parque Cedro"
        else:
            prefixes = REFEICAO_PREFIXES if category == "REFEICAO" else ALIMENTACAO_PREFIXES
            suffix = NAME_SUFFIXES[(i // 3) % len(NAME_SUFFIXES)]
            name = f"{prefixes[i % len(prefixes)]} {suffix} {i + 1:02d}"

        # Perfis de volume: 12 high, 40 medium, 8 low
        if i in (0, 2, 4, 6, 8, 10, 30, 32, 34, 36, 38, 40):
            tier = "high"
        elif i in (26, 27, 28, 29, 56, 57, 58, 59):
            tier = "low"
        else:
            tier = "medium"

        # Lojas novas: 3 abrindo na semana 4 (2026-10-12) e 3 na semana 8 (2026-11-09)
        if i in (23, 24, 53):
            opened_at = date(2026, 10, 12)
        elif i in (25, 54, 55):
            opened_at = date(2026, 11, 9)
        else:
            opened_at = date(2025, 3, 1) + timedelta(days=rng.randint(0, 450))

        # Horários por dia da semana (almoço/jantar ou mercado)
        if category == "REFEICAO":
            closes_sunday = i % 3 != 0
            closes_saturday = i % 5 == 0
            opening_hours = {
                "mon": {"open": "11:00", "close": "19:00"},
                "tue": {"open": "11:00", "close": "19:00"},
                "wed": {"open": "11:00", "close": "19:00"},
                "thu": {"open": "11:00", "close": "19:00"},
                "fri": {"open": "11:00", "close": "19:00"},
                "sat": None if closes_saturday else {"open": "11:00", "close": "16:00"},
                "sun": None if closes_sunday else {"open": "11:00", "close": "15:00"},
            }
        else:
            closes_sunday = i % 4 == 0
            opening_hours = {
                "mon": {"open": "08:00", "close": "20:00"},
                "tue": {"open": "08:00", "close": "20:00"},
                "wed": {"open": "08:00", "close": "20:00"},
                "thu": {"open": "08:00", "close": "20:00"},
                "fri": {"open": "08:00", "close": "20:00"},
                "sat": {"open": "08:00", "close": "18:00"},
                "sun": None if closes_sunday else {"open": "09:00", "close": "14:00"},
            }

        units.append(
            {
                "unitCode": f"unit-{i + 1:03d}",
                "merchantId": deterministic_uuid(rng),
                "name": name,
                "category": category,
                "neighborhood": nb_name,
                "coordinates": {"lat": lat, "lon": lon},
                "timezone": TZ_NAME,
                "openedAt": opened_at.isoformat(),
                "volumeTier": tier,
                "openingHours": opening_hours,
            }
        )
    return units


def build_incidents(units: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Define incidentes rotulados e controles negativos nos 3 splits (arquivo separado)."""
    incidents: list[dict[str, Any]] = []

    def add_inc(
        inc_id: str,
        inc_type: str,
        is_positive: bool,
        unit_idx: int | None,
        start_d: date,
        duration_days: int,
        params: dict[str, Any],
        calendar_source: str | None = None,
    ) -> None:
        start_dt = datetime(
            start_d.year, start_d.month, start_d.day, 0, 0, tzinfo=SP_TZ
        ).astimezone(UTC)
        end_dt = (
            datetime(start_d.year, start_d.month, start_d.day, 0, 0, tzinfo=SP_TZ)
            + timedelta(days=duration_days)
        ).astimezone(UTC)
        unit = units[unit_idx] if unit_idx is not None else None
        row: dict[str, Any] = {
            "incidentId": inc_id,
            "incidentType": inc_type,
            "isPositiveIncident": is_positive,
            "split": split_for_day(start_d),
            "merchantId": unit["merchantId"] if unit else None,
            "unitCode": unit["unitCode"] if unit else "CITY_WIDE",
            "category": unit["category"] if unit else "ALL",
            "startUtc": start_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "endUtc": end_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "physicalEffect": params,
        }
        if calendar_source is not None:
            row["calendarSource"] = calendar_source
        incidents.append(row)

    # TERMINAL_OUTAGE (6 positivos: 2 train, 2 validation, 2 test)
    add_inc("INC-TERM-01", "TERMINAL_OUTAGE", True, 2, date(2026, 10, 5), 2, {"techFailProb": 0.52})
    add_inc(
        "INC-TERM-02", "TERMINAL_OUTAGE", True, 32, date(2026, 10, 21), 2, {"techFailProb": 0.48}
    )
    add_inc("INC-TERM-03", "TERMINAL_OUTAGE", True, 4, date(2026, 11, 5), 2, {"techFailProb": 0.55})
    add_inc(
        "INC-TERM-04", "TERMINAL_OUTAGE", True, 34, date(2026, 11, 16), 2, {"techFailProb": 0.46}
    )
    add_inc(
        "INC-TERM-05", "TERMINAL_OUTAGE", True, 6, date(2026, 11, 26), 2, {"techFailProb": 0.58}
    )
    add_inc(
        "INC-TERM-06", "TERMINAL_OUTAGE", True, 36, date(2026, 12, 4), 2, {"techFailProb": 0.50}
    )

    # CATEGORY_MISMATCH_DRIFT (4 positivos: 2 train, 1 validation, 1 test)
    add_inc(
        "INC-CAT-01",
        "CATEGORY_MISMATCH_DRIFT",
        True,
        8,
        date(2026, 10, 14),
        3,
        {"categoryDeclineProb": 0.42},
    )
    add_inc(
        "INC-CAT-02",
        "CATEGORY_MISMATCH_DRIFT",
        True,
        38,
        date(2026, 10, 27),
        3,
        {"categoryDeclineProb": 0.40},
    )
    add_inc(
        "INC-CAT-03",
        "CATEGORY_MISMATCH_DRIFT",
        True,
        10,
        date(2026, 11, 11),
        3,
        {"categoryDeclineProb": 0.45},
    )
    add_inc(
        "INC-CAT-04",
        "CATEGORY_MISMATCH_DRIFT",
        True,
        40,
        date(2026, 12, 1),
        3,
        {"categoryDeclineProb": 0.44},
    )

    # HOURS_CHANGED (3 positivos: 1 train, 1 validation, 1 test — fecha 3h mais cedo)
    add_inc(
        "INC-HRS-01", "HOURS_CHANGED", True, 12, date(2026, 10, 19), 5, {"closedAfterLocalHour": 16}
    )
    add_inc(
        "INC-HRS-02", "HOURS_CHANGED", True, 42, date(2026, 11, 9), 5, {"closedAfterLocalHour": 17}
    )
    add_inc(
        "INC-HRS-03", "HOURS_CHANGED", True, 14, date(2026, 11, 30), 5, {"closedAfterLocalHour": 16}
    )

    # HOLIDAY_LOW_VOLUME (controles negativos: 3 feriados nacionais reais BR 2026 + 1 municipal
    # sintético no test)
    for idx, (h_date, h_desc) in enumerate(sorted(BR_NATIONAL_HOLIDAYS_2026.items()), start=1):
        add_inc(
            f"INC-HOL-BR-{idx:02d}",
            "HOLIDAY_LOW_VOLUME",
            False,
            None,
            h_date,
            1,
            {"volumeMultiplier": 0.10, "holidayName": h_desc},
            calendar_source="BR_NATIONAL_PUBLIC_CALENDAR_2026",
        )
    for h_date, h_desc in sorted(SYNTHETIC_MUNICIPAL_HOLIDAY.items()):
        add_inc(
            "INC-HOL-SYN-01",
            "HOLIDAY_LOW_VOLUME",
            False,
            None,
            h_date,
            1,
            {"volumeMultiplier": 0.12, "holidayName": h_desc},
            calendar_source="SYNTHETIC_MUNICIPAL_HOLIDAY",
        )

    # USER_BALANCE_SPIKE (controles negativos: 2 train, 1 validation, 1 test — eleva
    # personalDeclines, não falha técnica)
    add_inc(
        "INC-BAL-01",
        "USER_BALANCE_SPIKE",
        False,
        16,
        date(2026, 10, 29),
        2,
        {"personalDeclineProb": 0.48},
    )
    add_inc(
        "INC-BAL-02",
        "USER_BALANCE_SPIKE",
        False,
        44,
        date(2026, 10, 30),
        2,
        {"personalDeclineProb": 0.45},
    )
    add_inc(
        "INC-BAL-03",
        "USER_BALANCE_SPIKE",
        False,
        18,
        date(2026, 11, 18),
        2,
        {"personalDeclineProb": 0.50},
    )
    add_inc(
        "INC-BAL-04",
        "USER_BALANCE_SPIKE",
        False,
        46,
        date(2026, 12, 9),
        2,
        {"personalDeclineProb": 0.52},
    )

    return incidents


def _parse_hour(hhmm: str) -> int:
    return int(hhmm.split(":")[0])


def generate_dataset(seed: int, out_dir: Path, sample_limit: int = 600) -> dict[str, Any]:
    rng = random.Random(seed)
    out_dir.mkdir(parents=True, exist_ok=True)

    units = build_units(rng)
    incidents = build_incidents(units)

    # Indexar incidentes por (merchantId ou None) para consulta física rápida
    inc_parsed = []
    for inc in incidents:
        inc_parsed.append(
            (
                inc["merchantId"],
                datetime.fromisoformat(inc["startUtc"].replace("Z", "+00:00")),
                datetime.fromisoformat(inc["endUtc"].replace("Z", "+00:00")),
                inc["incidentType"],
                inc["physicalEffect"],
            )
        )

    aggregates_path = out_dir / "aggregates.jsonl"
    sample_path = out_dir / "aggregates_sample.jsonl"
    reports: list[dict[str, Any]] = []
    report_seq = 0

    total_agg_rows = 0
    suppressed_rows = 0
    zero_event_rows = 0
    sample_rows: list[str] = []

    with aggregates_path.open("w", encoding="utf-8") as agg_fp:
        for day_offset in range(NUM_DAYS):
            cur_date = START_DATE + timedelta(days=day_offset)
            wd_key = WEEKDAY_KEYS[cur_date.weekday()]

            for unit in units:
                if cur_date < date.fromisoformat(unit["openedAt"]):
                    continue
                hours_spec = unit["openingHours"][wd_key]
                if hours_spec is None:
                    continue

                open_h = _parse_hour(hours_spec["open"])
                close_h = _parse_hour(hours_spec["close"])
                tier = unit["volumeTier"]
                base_lam = 14.0 if tier == "high" else (7.5 if tier == "medium" else 2.6)
                if wd_key in ("sat", "sun"):
                    base_lam *= 0.72

                for local_h in range(open_h, close_h):
                    win_start_sp = datetime(
                        cur_date.year, cur_date.month, cur_date.day, local_h, 0, tzinfo=SP_TZ
                    )
                    win_end_sp = win_start_sp + timedelta(hours=1)
                    win_start_utc = win_start_sp.astimezone(UTC)
                    win_end_utc = win_end_sp.astimezone(UTC)

                    # Parâmetros físicos base
                    lam = base_lam
                    if unit["category"] == "REFEICAO" and 12 <= local_h <= 13:
                        lam *= 1.45
                    p_tech = 0.008
                    p_personal = 0.055
                    p_cat = 0.015
                    p_pend = 0.025
                    p_unk = 0.005

                    # Aplicar efeitos físicos de incidentes ativos (sem jamais gravar rótulo na
                    # linha)
                    symptom_tech = False
                    symptom_cat = False
                    symptom_closed = False
                    for inc_mid, inc_s, inc_e, inc_type, eff in inc_parsed:
                        if inc_mid is not None and inc_mid != unit["merchantId"]:
                            continue
                        if not (inc_s <= win_start_utc < inc_e):
                            continue
                        if inc_type == "TERMINAL_OUTAGE":
                            p_tech = eff["techFailProb"]
                            symptom_tech = True
                        elif inc_type == "CATEGORY_MISMATCH_DRIFT":
                            p_cat = eff["categoryDeclineProb"]
                            symptom_cat = True
                        elif inc_type == "HOURS_CHANGED":
                            if local_h >= eff["closedAfterLocalHour"]:
                                lam *= 0.03
                                symptom_closed = True
                        elif inc_type == "HOLIDAY_LOW_VOLUME":
                            lam *= eff["volumeMultiplier"]
                        elif inc_type == "USER_BALANCE_SPIKE":
                            p_personal = eff["personalDeclineProb"]

                    total_events = poisson(rng, lam)
                    approvals = 0
                    tech_fail = 0
                    personal_dec = 0
                    cat_dec = 0
                    pend_exp = 0
                    unk = 0

                    for _ in range(total_events):
                        u = rng.random()
                        if u < p_tech:
                            tech_fail += 1
                        elif u < p_tech + p_personal:
                            personal_dec += 1
                        elif u < p_tech + p_personal + p_cat:
                            cat_dec += 1
                        elif u < p_tech + p_personal + p_cat + p_pend:
                            pend_exp += 1
                        elif u < p_tech + p_personal + p_cat + p_pend + p_unk:
                            unk += 1
                        else:
                            approvals += 1

                    # Regra exata k=5 (Acréscimo 3): 1 <= totalEvents < 5 => suprimido
                    row_counts: dict[str, Any]
                    if 1 <= total_events < MIN_DISCLOSURE_K:
                        suppressed = True
                        suppressed_rows += 1
                        row_counts = {
                            "approvals": None,
                            "confirmedTechnicalFailures": None,
                            "operationalEligibleAttempts": None,
                            "personalDeclines": None,
                            "categoryDeclines": None,
                            "pendingOrExpiredCount": None,
                            "unknownCauses": None,
                            "lastAggregatedActivityAt": None,
                        }
                    elif total_events == 0:
                        suppressed = False
                        zero_event_rows += 1
                        row_counts = {
                            "approvals": 0,
                            "confirmedTechnicalFailures": 0,
                            "operationalEligibleAttempts": 0,
                            "personalDeclines": 0,
                            "categoryDeclines": 0,
                            "pendingOrExpiredCount": 0,
                            "unknownCauses": 0,
                            "lastAggregatedActivityAt": None,
                        }
                    else:
                        suppressed = False
                        last_sec = rng.randint(60, 3540)
                        last_act = (win_start_utc + timedelta(seconds=last_sec)).strftime(
                            "%Y-%m-%dT%H:%M:%SZ"
                        )
                        row_counts = {
                            "approvals": approvals,
                            "confirmedTechnicalFailures": tech_fail,
                            "operationalEligibleAttempts": approvals + tech_fail,
                            "personalDeclines": personal_dec,
                            "categoryDeclines": cat_dec,
                            "pendingOrExpiredCount": pend_exp,
                            "unknownCauses": unk,
                            "lastAggregatedActivityAt": last_act,
                        }

                    agg_row = {
                        "schemaVersion": SCHEMA_VERSION,
                        "source": "SYNTHETIC",
                        "merchantId": unit["merchantId"],
                        "category": unit["category"],
                        "windowStartUtc": win_start_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "windowEndUtc": win_end_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "timezone": TZ_NAME,
                        **row_counts,
                        "dataCoverageRatio": 1.0,
                        "minDisclosureThreshold": MIN_DISCLOSURE_K,
                        "suppressedBelowMinDisclosure": suppressed,
                        "provenance": PROVENANCE_BLOCK,
                    }
                    line = json.dumps(agg_row, ensure_ascii=False, separators=(",", ":"))
                    agg_fp.write(line + "\n")
                    total_agg_rows += 1

                    # Coletar amostra balanceada (normal, suprimido, zero, sintomas)
                    if len(sample_rows) < sample_limit and (
                        (total_agg_rows % 75 == 0)
                        or (
                            suppressed
                            and len(sample_rows) < sample_limit // 2
                            and total_agg_rows % 19 == 0
                        )
                        or (symptom_tech and local_h == 12)
                        or (symptom_cat and local_h == 12)
                        or (symptom_closed and local_h == 17)
                    ):
                        sample_rows.append(line)

                    # Gerar relatos sintéticos baseados apenas nos sintomas físicos (SEM
                    # rótulo/incidentId)
                    if symptom_tech and tech_fail >= 3 and rng.random() < 0.35:
                        report_seq += 1
                        reports.append(
                            {
                                "reportId": f"REP-{report_seq:05d}",
                                "reportedAtUtc": (
                                    win_start_utc + timedelta(minutes=rng.randint(5, 55))
                                ).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                "merchantId": unit["merchantId"],
                                "neighborhoodHint": unit["neighborhood"],
                                "text": (
                                    f"A maquininha em {unit['name']} ficou fora do ar e "
                                    "deu erro de comunicação no caixa."
                                ),
                                "locale": "pt-BR",
                            }
                        )
                    if symptom_cat and cat_dec >= 2 and rng.random() < 0.30:
                        report_seq += 1
                        reports.append(
                            {
                                "reportId": f"REP-{report_seq:05d}",
                                "reportedAtUtc": (
                                    win_start_utc + timedelta(minutes=rng.randint(5, 55))
                                ).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                "merchantId": unit["merchantId"],
                                "neighborhoodHint": unit["neighborhood"],
                                "text": (
                                    f"Tentei passar o cartão de {unit['category'].lower()} "
                                    f"em {unit['name']} e recusou por categoria no terminal."
                                ),
                                "locale": "pt-BR",
                            }
                        )
                    if symptom_closed and local_h == close_h - 1 and rng.random() < 0.45:
                        report_seq += 1
                        reports.append(
                            {
                                "reportId": f"REP-{report_seq:05d}",
                                "reportedAtUtc": (win_start_utc + timedelta(minutes=20)).strftime(
                                    "%Y-%m-%dT%H:%M:%SZ"
                                ),
                                "merchantId": unit["merchantId"],
                                "neighborhoodHint": unit["neighborhood"],
                                "text": (
                                    f"Passei em {unit['name']} no fim da tarde mas já "
                                    "estava com as portas fechadas."
                                ),
                                "locale": "pt-BR",
                            }
                        )

    # Acréscimo (7): relatos sintéticos extras — ambíguos, duplicatas copiadas, sem unidade e
    # ruído sem incidente
    # (a) Relatos com unidade ambígua (merchantId=null, menciona nome parcial compartilhado no
    # bairro)
    ambig_times = [
        "2026-10-06T15:12:00Z",
        "2026-10-15T15:40:00Z",
        "2026-11-06T16:10:00Z",
        "2026-11-17T15:25:00Z",
        "2026-11-27T15:50:00Z",
        "2026-12-03T16:05:00Z",
    ]
    for idx, ts in enumerate(ambig_times):
        report_seq += 1
        place = (
            "Cantina Aurora no Bairro Aurora" if idx % 2 == 0 else "Mercado Cedro no Parque Cedro"
        )
        reports.append(
            {
                "reportId": f"REP-{report_seq:05d}",
                "reportedAtUtc": ts,
                "merchantId": None,
                "neighborhoodHint": "Bairro Aurora" if idx % 2 == 0 else "Parque Cedro",
                "text": f"Não consegui passar meu benefício na {place}, deu erro na hora de pagar.",
                "locale": "pt-BR",
            }
        )

    # (b) Duplicatas copiadas (mesmo texto repetido 4x em curto intervalo para testar anti-spam M6)
    dup_unit = units[20]
    copied_text = (
        f"Terminal travado em {dup_unit['name']}, ninguém conseguiu pagar agora no almoço."
    )
    for m_off in (1, 3, 5, 7):
        report_seq += 1
        reports.append(
            {
                "reportId": f"REP-{report_seq:05d}",
                "reportedAtUtc": f"2026-11-12T15:{10 + m_off:02d}:00Z",
                "merchantId": dup_unit["merchantId"],
                "neighborhoodHint": dup_unit["neighborhood"],
                "text": copied_text,
                "locale": "pt-BR",
            }
        )

    # (c) Relatos sem unidade (merchantId=null, neighborhoodHint=null)
    no_unit_texts = [
        ("2026-10-08T16:00:00Z", "Meu cartão não passou hoje no almoço, apareceu erro no caixa."),
        (
            "2026-11-04T15:30:00Z",
            "Fui pagar a marmita e recusou, não lembro o nome do restaurante.",
        ),
        ("2026-11-25T17:15:00Z", "Sistema deu erro no mercado perto do trabalho agora à tarde."),
        ("2026-12-02T15:45:00Z", "Não aceitou meu benefício hoje, tive que pagar no débito."),
    ]
    for ts, txt in no_unit_texts:
        report_seq += 1
        reports.append(
            {
                "reportId": f"REP-{report_seq:05d}",
                "reportedAtUtc": ts,
                "merchantId": None,
                "neighborhoodHint": None,
                "text": txt,
                "locale": "pt-BR",
            }
        )

    # (d) Relatos de ruído que NÃO correspondem a nenhum incidente (unidades saudáveis)
    noise_units = [
        units[1],
        units[3],
        units[5],
        units[7],
        units[31],
        units[33],
        units[35],
        units[37],
    ]
    noise_templates = [
        "Fila estava grande em {name} e o caixa demorou pra responder.",
        "Tive que aproximar o cartão duas vezes em {name} mas depois foi.",
        "Fiquei na dúvida se {name} aceitava meu benefício hoje.",
        "Estava sem saldo suficiente quando tentei passar em {name}.",
    ]
    for idx, n_unit in enumerate(noise_units):
        d = START_DATE + timedelta(days=4 + idx * 9)
        report_seq += 1
        reports.append(
            {
                "reportId": f"REP-{report_seq:05d}",
                "reportedAtUtc": f"{d.isoformat()}T15:{15 + idx:02d}:00Z",
                "merchantId": n_unit["merchantId"],
                "neighborhoodHint": n_unit["neighborhood"],
                "text": noise_templates[idx % len(noise_templates)].format(name=n_unit["name"]),
                "locale": "pt-BR",
            }
        )

    reports.sort(key=lambda r: (r["reportedAtUtc"], r["reportId"]))

    units_path = out_dir / "units.json"
    reports_path = out_dir / "reports.jsonl"
    incidents_path = out_dir / "incidents_ground_truth.jsonl"

    units_path.write_text(json.dumps(units, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    sample_path.write_text("\n".join(sample_rows) + "\n", encoding="utf-8")
    reports_path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in reports) + "\n",
        encoding="utf-8",
    )
    incidents_path.write_text(
        "\n".join(json.dumps(inc, ensure_ascii=False, separators=(",", ":")) for inc in incidents)
        + "\n",
        encoding="utf-8",
    )

    def sha256_file(p: Path) -> str:
        return hashlib.sha256(p.read_bytes()).hexdigest()

    manifest = {
        "schemaVersion": SCHEMA_VERSION,
        "seed": seed,
        "horizon": {
            "startDate": START_DATE.isoformat(),
            "endDate": (START_DATE + timedelta(days=NUM_DAYS - 1)).isoformat(),
            "weeks": NUM_WEEKS,
            "splits": {
                "train": "2026-09-21..2026-11-01 (semanas 1-6)",
                "validation": "2026-11-02..2026-11-22 (semanas 7-9)",
                "test": "2026-11-23..2026-12-13 (semanas 10-12)",
            },
        },
        "counts": {
            "units": len(units),
            "aggregatesFullRows": total_agg_rows,
            "aggregatesSampleRows": len(sample_rows),
            "suppressedRowsBelowK5": suppressed_rows,
            "zeroEventRows": zero_event_rows,
            "reports": len(reports),
            "incidentsGroundTruth": len(incidents),
        },
        "sha256": {
            "units.json": sha256_file(units_path),
            "aggregates.jsonl": sha256_file(aggregates_path),
            "aggregates_sample.jsonl": sha256_file(sample_path),
            "reports.jsonl": sha256_file(reports_path),
            "incidents_ground_truth.jsonl": sha256_file(incidents_path),
        },
    }
    (out_dir / "MANIFEST.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Gera dataset sintético reproduzível M5.")
    parser.add_argument("--seed", type=int, default=20261215)
    parser.add_argument(
        "--out-dir", type=Path, default=Path(__file__).resolve().parent.parent / "fixtures" / "m5"
    )
    args = parser.parse_args()

    manifest = generate_dataset(seed=args.seed, out_dir=args.out_dir)
    print(json.dumps(manifest, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
