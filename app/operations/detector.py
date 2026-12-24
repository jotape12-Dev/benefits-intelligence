from __future__ import annotations

import re
import statistics
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from app.operations.models import (
    DailyUnitSummary,
    MerchantAlert,
    MerchantReport,
    UnitProfile,
    WindowAggregate,
    daily_bounds,
)

# Sinais lexicais de relato de categoria (evidência adicional exigida por SPEC §8 M5.6).
# Nunca eleva prioridade por cópias exatas do mesmo texto (dedupe por texto normalizado).
_CATEGORY_REPORT_RE = re.compile(
    r"\b(?:categoria|alimenta[çc][ãa]o|refei[çc][ãa]o|carteira|cadastro|cadastrad[oa])\b",
    re.IGNORECASE,
)


_COUNTS = (
    ("approvals", "approvals"),
    ("confirmedTechnicalFailures", "confirmed_technical_failures"),
    ("personalDeclines", "personal_declines"),
    ("categoryDeclines", "category_declines"),
    ("pendingOrExpiredCount", "pending_or_expired_count"),
    ("unknownCauses", "unknown_causes"),
)


def _published_counts(window: WindowAggregate) -> dict[str, int]:
    """Contagens da janela. Nulo só é aceito quando a fonte declara que não mede o campo."""
    counts = {}
    for name, attribute in _COUNTS:
        value = getattr(window, attribute)
        if value is not None:
            counts[name] = value
        elif name != "confirmedTechnicalFailures" or name not in window.not_measured:
            raise ValueError(f"{name} nulo sem supressão nem declaração de não medido")
    return counts


def aggregate_daily_24h(
    aggregates: Sequence[WindowAggregate],
    units: dict[str, UnitProfile],
) -> dict[tuple[str, date], DailyUnitSummary]:
    """Agrega janelas horárias UTC em janelas de 24h por dia local no fuso de cada unidade."""
    grouped: dict[tuple[str, date], list[WindowAggregate]] = defaultdict(list)
    for row in aggregates:
        if row.merchant_id not in units:
            continue
        grouped[(row.merchant_id, row.local_date)].append(row)

    daily: dict[tuple[str, date], DailyUnitSummary] = {}
    for (merchant_id, local_day), windows in grouped.items():
        unit = units[merchant_id]
        approvals = 0
        tech_fail: int | None = 0
        if any("confirmedTechnicalFailures" in w.not_measured for w in windows):
            tech_fail = None
        personal = 0
        cat_decl = 0
        pending = 0
        unknown = 0
        suppressed = 0
        cov_sum = 0.0
        first_ts = min(w.window_start_utc for w in windows)

        for w in windows:
            cov_sum += w.data_coverage_ratio
            if w.suppressed_below_min_disclosure:
                suppressed += 1
                continue
            counts = _published_counts(w)
            approvals += counts["approvals"]
            if tech_fail is not None:
                tech_fail += counts["confirmedTechnicalFailures"]
            personal += counts["personalDeclines"]
            cat_decl += counts["categoryDeclines"]
            pending += counts["pendingOrExpiredCount"]
            unknown += counts["unknownCauses"]

        eligible = None if tech_fail is None else approvals + tech_fail
        total_events = approvals + (tech_fail or 0) + personal + cat_decl + pending + unknown
        daily[(merchant_id, local_day)] = DailyUnitSummary(
            merchant_id=merchant_id,
            local_date=local_day,
            weekday=local_day.weekday(),
            approvals=approvals,
            confirmed_technical_failures=tech_fail,
            eligible_attempts=eligible,
            personal_declines=personal,
            category_declines=cat_decl,
            pending_or_expired=pending,
            unknown_causes=unknown,
            total_non_suppressed_events=total_events,
            suppressed_windows=suppressed,
            window_count=len(windows),
            avg_data_coverage=cov_sum / len(windows),
            expected_open_hours=unit.expected_open_hours(local_day),
            first_window_utc=first_ts,
        )
    return daily


def _distinct_category_reports_in_window(
    reports: Sequence[MerchantReport],
    units: dict[str, UnitProfile],
) -> dict[tuple[str, date], set[tuple[str, str | None]]]:
    """Indexa (texto, pessoa) de relatos de categoria por (merchant_id, local_date)."""
    by_day: dict[tuple[str, date], set[tuple[str, str | None]]] = defaultdict(set)
    for rep in reports:
        if not rep.merchant_id or rep.merchant_id not in units:
            continue
        if not rep.category_confirmed and not _CATEGORY_REPORT_RE.search(rep.text):
            continue
        tz = ZoneInfo(units[rep.merchant_id].timezone)
        local_day = rep.reported_at_utc.astimezone(tz).date()
        normalized = re.sub(r"\s+", " ", rep.text.strip().lower())
        by_day[(rep.merchant_id, local_day)].add((normalized, rep.person))
    return by_day


def _count_convergent_category_reports(
    report_index: dict[tuple[str, date], set[tuple[str, str | None]]],
    merchant_id: str,
    local_day: date,
    lookback_days: int = 2,
) -> tuple[int, int]:
    """(relatos distintos, quantos são do app). Texto igual conta uma vez.

    Cada pessoa conta uma vez na janela inteira, com o relato mais recente: sem isso, quem
    relatasse em dois dias seguidos abriria um alerta sozinho.
    """
    people: set[str] = set()
    texts: set[str] = set()
    from_app: set[str] = set()
    for offset in range(lookback_days + 1):
        day = local_day - timedelta(days=offset)
        for text, person in sorted(report_index.get((merchant_id, day), ()), key=str):
            if person is not None:
                if person in people:
                    continue
                people.add(person)
                from_app.add(text)
            texts.add(text)
    return len(texts), len(from_app)


def _reference_days(
    daily: dict[tuple[str, date], DailyUnitSummary],
    merchant_id: str,
    local_day: date,
    weeks: int = 4,
) -> list[DailyUnitSummary]:
    """Mesmos dias da semana nas 4 semanas anteriores no fuso da unidade (SPEC §8 M5.5)."""
    refs: list[DailyUnitSummary] = []
    for w in range(1, weeks + 1):
        prev_day = local_day - timedelta(days=7 * w)
        summary = daily.get((merchant_id, prev_day))
        if summary is not None:
            refs.append(summary)
    return refs


def _city_median_volume_ratio(
    daily: dict[tuple[str, date], DailyUnitSummary],
    local_day: date,
) -> float:
    """Mediana da razão volume_atual / volume_ref_4sem na cidade (distingue feriado de loja)."""
    ratios: list[float] = []
    for (merchant_id, day), cur in daily.items():
        if day != local_day:
            continue
        if cur.expected_open_hours <= 0 or cur.avg_data_coverage < 0.85:
            continue
        if not cur.technical_measured:
            continue
        refs = [
            r
            for r in _reference_days(daily, merchant_id, local_day)
            if r.expected_open_hours > 0 and r.avg_data_coverage >= 0.85 and r.technical_measured
        ]
        if len(refs) < 3:
            continue
        ref_median = statistics.median(r.total_non_suppressed_events for r in refs)
        if ref_median >= 15:
            ratios.append(cur.total_non_suppressed_events / ref_median)
    if not ratios:
        return 1.0
    return statistics.median(ratios)


@dataclass(frozen=True, slots=True)
class RuleDetectorConfig:
    min_window_eligible: int = 20
    min_reference_eligible: int = 80
    min_delta_pp: float = 15.0
    min_technical_failures: int = 5
    min_data_coverage: float = 0.85
    volume_drop_ratio_threshold: float = 0.35
    min_volume_reference: float = 20.0
    city_holiday_ratio_floor: float = 0.60
    min_category_declines: int = 5
    min_category_delta_pp: float = 10.0
    min_convergent_reports: int = 2


class RuleAnomalyDetector:
    """Regra de referência determinística (SPEC §8 M5.4–M5.6). Nunca lê ground truth."""

    def __init__(self, config: RuleDetectorConfig | None = None) -> None:
        self._cfg = config or RuleDetectorConfig()

    def detect(
        self,
        *,
        units: dict[str, UnitProfile],
        daily: dict[tuple[str, date], DailyUnitSummary],
        reports: Sequence[MerchantReport],
        start_date: date,
        end_date: date,
    ) -> list[MerchantAlert]:
        report_index = _distinct_category_reports_in_window(reports, units)
        all_days = sorted({d for (_, d) in daily if start_date <= d <= end_date})
        city_ratios = {d: _city_median_volume_ratio(daily, d) for d in all_days}

        alerts: list[MerchantAlert] = []
        for local_day in all_days:
            for merchant_id, unit in sorted(units.items()):
                cur = daily.get((merchant_id, local_day))
                if cur is None:
                    continue
                refs = _reference_days(daily, merchant_id, local_day)

                # 1. Falha operacional de terminal (SPEC §8 M5.4–M5.5)
                # Dia de fonte que não mede falha técnica (Java) não entra aqui nem como referência.
                ref_eligible = sum(r.eligible_attempts or 0 for r in refs)
                ref_tech_fail = sum(r.confirmed_technical_failures or 0 for r in refs)
                cur_op = cur.operational_rate
                if (
                    not cur_op.insufficient_data
                    and cur_op.rate is not None
                    and cur.eligible_attempts is not None
                    and cur.confirmed_technical_failures is not None
                    and cur.eligible_attempts >= self._cfg.min_window_eligible
                    and ref_eligible >= self._cfg.min_reference_eligible
                ):
                    ref_rate = ref_tech_fail / ref_eligible
                    delta_pp = (cur_op.rate - ref_rate) * 100.0
                    if (
                        delta_pp >= self._cfg.min_delta_pp
                        and cur.confirmed_technical_failures >= self._cfg.min_technical_failures
                    ):
                        alerts.append(
                            MerchantAlert(
                                alert_id=f"rule-term-{unit.unit_code}-{local_day.isoformat()}",
                                merchant_id=merchant_id,
                                unit_code=unit.unit_code,
                                category=unit.category,
                                volume_tier=unit.volume_tier,
                                alert_class="TERMINAL_OUTAGE",
                                detector="rule",
                                detected_at_utc=daily_bounds(local_day, unit.timezone)[1],
                                local_date=local_day,
                                severity_score=round(delta_pp, 3),
                                sample_size=cur.eligible_attempts,
                                reference_size=ref_eligible,
                                current_rate=round(cur_op.rate, 4),
                                reference_rate=round(ref_rate, 4),
                                delta_pp=round(delta_pp, 2),
                                explanation=(
                                    f"Taxa de falha operacional subiu +{delta_pp:.1f} p.p. "
                                    f"({cur.confirmed_technical_failures}/{cur.eligible_attempts}) "
                                    f"frente à referência de 4 semanas."
                                ),
                                evidence={
                                    "confirmedTechnicalFailures": cur.confirmed_technical_failures,
                                    "approvals": cur.approvals,
                                    "personalDeclinesExcluded": cur.personal_declines,
                                },
                            )
                        )

                # 2. Queda de volume SEPARADA (loja aberta, dados íntegros, sem feriado global).
                # Sem falhas técnicas medidas, o total é parcial e não se compara com a referência.
                valid_vol_refs = [
                    r
                    for r in refs
                    if r.expected_open_hours > 0
                    and r.avg_data_coverage >= self._cfg.min_data_coverage
                    and r.technical_measured
                ]
                if (
                    cur.technical_measured
                    and cur.expected_open_hours > 0
                    and cur.avg_data_coverage >= self._cfg.min_data_coverage
                    and len(valid_vol_refs) >= 3
                    and city_ratios[local_day] >= self._cfg.city_holiday_ratio_floor
                ):
                    ref_vol = statistics.median(
                        r.total_non_suppressed_events for r in valid_vol_refs
                    )
                    if ref_vol >= self._cfg.min_volume_reference:
                        vol_ratio = cur.total_non_suppressed_events / ref_vol
                        if vol_ratio <= self._cfg.volume_drop_ratio_threshold:
                            drop_pp = (1.0 - vol_ratio) * 100.0
                            alerts.append(
                                MerchantAlert(
                                    alert_id=f"rule-vol-{unit.unit_code}-{local_day.isoformat()}",
                                    merchant_id=merchant_id,
                                    unit_code=unit.unit_code,
                                    category=unit.category,
                                    volume_tier=unit.volume_tier,
                                    alert_class="VOLUME_DROP",
                                    detector="rule",
                                    detected_at_utc=daily_bounds(local_day, unit.timezone)[1],
                                    local_date=local_day,
                                    severity_score=round(drop_pp, 3),
                                    sample_size=cur.total_non_suppressed_events,
                                    reference_size=int(ref_vol),
                                    current_rate=round(vol_ratio, 4),
                                    reference_rate=1.0,
                                    delta_pp=round(-drop_pp, 2),
                                    explanation=(
                                        f"Queda local de volume de {drop_pp:.1f}% com loja "
                                        f"prevista aberta e cobertura de dados normal "
                                        f"({cur.avg_data_coverage:.2f})."
                                    ),
                                    evidence={
                                        "totalEvents": cur.total_non_suppressed_events,
                                        "referenceMedianEvents": ref_vol,
                                        "cityMedianVolumeRatio": round(city_ratios[local_day], 3),
                                        "dataCoverageRatio": round(cur.avg_data_coverage, 3),
                                    },
                                )
                            )

                # 3. Sinal de categoria EXIGE evidência adicional (relatos distintos convergentes)
                cur_cat_rate = cur.category_decline_rate
                ref_cat_num = sum(r.category_declines for r in refs)
                ref_cat_den = sum(r.approvals + r.category_declines for r in refs)
                convergent_reports, app_reports = _count_convergent_category_reports(
                    report_index, merchant_id, local_day
                )
                if (
                    cur_cat_rate is not None
                    and cur.category_declines >= self._cfg.min_category_declines
                    and ref_cat_den >= 40
                    and convergent_reports >= self._cfg.min_convergent_reports
                ):
                    ref_cat_rate = ref_cat_num / ref_cat_den
                    cat_delta_pp = (cur_cat_rate - ref_cat_rate) * 100.0
                    if cat_delta_pp >= self._cfg.min_category_delta_pp:
                        alerts.append(
                            MerchantAlert(
                                alert_id=f"rule-cat-{unit.unit_code}-{local_day.isoformat()}",
                                merchant_id=merchant_id,
                                unit_code=unit.unit_code,
                                category=unit.category,
                                volume_tier=unit.volume_tier,
                                alert_class="CATEGORY_MISMATCH_DRIFT",
                                detector="rule",
                                detected_at_utc=daily_bounds(local_day, unit.timezone)[1],
                                local_date=local_day,
                                severity_score=round(cat_delta_pp + convergent_reports * 5.0, 3),
                                sample_size=cur.approvals + cur.category_declines,
                                reference_size=ref_cat_den,
                                current_rate=round(cur_cat_rate, 4),
                                reference_rate=round(ref_cat_rate, 4),
                                delta_pp=round(cat_delta_pp, 2),
                                explanation=(
                                    f"Alta de recusas por categoria (+{cat_delta_pp:.1f} p.p.) "
                                    f"corroborada por {convergent_reports} relatos distintos."
                                ),
                                evidence={
                                    "categoryDeclines": cur.category_declines,
                                    "convergentDistinctReports": convergent_reports,
                                    "appReports": app_reports,
                                },
                            )
                        )
        return alerts


@dataclass(frozen=True, slots=True)
class RobustProfile:
    median: float
    mad: float
    sample_days: int


class RobustMadAnomalyDetector:
    """Detector estatístico robusto (Mediana/MAD) treinado apenas em semanas 1–6 (SPEC §8 M5.7).

    PROIBIDO ler ground truth no treino ou na inferência.
    """

    def __init__(
        self,
        *,
        z_threshold_terminal: float = 4.5,
        z_threshold_volume: float = 3.5,
        z_threshold_category: float = 3.5,
        min_window_eligible: int = 20,
        min_technical_failures: int = 5,
    ) -> None:
        self.z_threshold_terminal = z_threshold_terminal
        self.z_threshold_volume = z_threshold_volume
        self.z_threshold_category = z_threshold_category
        self.min_window_eligible = min_window_eligible
        self.min_technical_failures = min_technical_failures
        self._op_profiles: dict[str, RobustProfile] = {}
        self._vol_profiles: dict[tuple[str, int], RobustProfile] = {}
        self._cat_profiles: dict[str, RobustProfile] = {}

    @staticmethod
    def _fit_profile(values: Sequence[float]) -> RobustProfile | None:
        if len(values) < 4:
            return None
        med = statistics.median(values)
        mad = statistics.median(abs(v - med) for v in values)
        return RobustProfile(median=med, mad=mad, sample_days=len(values))

    @staticmethod
    def _robust_z(value: float, profile: RobustProfile, floor: float) -> float:
        scale = max(profile.mad, floor)
        return 0.6745 * (value - profile.median) / scale

    def fit(
        self,
        *,
        daily: dict[tuple[str, date], DailyUnitSummary],
        train_start: date,
        train_end: date,
    ) -> None:
        """Treina perfis robustos EXCLUSIVAMENTE na janela de treino (semanas 1–6)."""
        op_by_unit: dict[str, list[float]] = defaultdict(list)
        vol_by_unit_wd: dict[tuple[str, int], list[float]] = defaultdict(list)
        cat_by_unit: dict[str, list[float]] = defaultdict(list)

        for (merchant_id, local_day), cur in daily.items():
            if not (train_start <= local_day <= train_end):
                continue
            if cur.avg_data_coverage < 0.85:
                continue
            op = cur.operational_rate
            if op.rate is not None and (cur.eligible_attempts or 0) >= 15:
                op_by_unit[merchant_id].append(op.rate)
            if cur.expected_open_hours > 0 and cur.technical_measured:
                vol_by_unit_wd[(merchant_id, cur.weekday)].append(
                    float(cur.total_non_suppressed_events)
                )
            cat_rate = cur.category_decline_rate
            if cat_rate is not None and (cur.approvals + cur.category_declines) >= 15:
                cat_by_unit[merchant_id].append(cat_rate)

        self._op_profiles = {
            mid: prof for mid, vals in op_by_unit.items() if (prof := self._fit_profile(vals))
        }
        self._vol_profiles = {
            key: prof for key, vals in vol_by_unit_wd.items() if (prof := self._fit_profile(vals))
        }
        self._cat_profiles = {
            mid: prof for mid, vals in cat_by_unit.items() if (prof := self._fit_profile(vals))
        }

    def detect(
        self,
        *,
        units: dict[str, UnitProfile],
        daily: dict[tuple[str, date], DailyUnitSummary],
        reports: Sequence[MerchantReport],
        start_date: date,
        end_date: date,
    ) -> list[MerchantAlert]:
        report_index = _distinct_category_reports_in_window(reports, units)
        all_days = sorted({d for (_, d) in daily if start_date <= d <= end_date})
        city_ratios = {d: _city_median_volume_ratio(daily, d) for d in all_days}

        alerts: list[MerchantAlert] = []
        for local_day in all_days:
            for merchant_id, unit in sorted(units.items()):
                cur = daily.get((merchant_id, local_day))
                if cur is None:
                    continue

                # 1. Falha operacional via z-score robusto Mediana/MAD
                op = cur.operational_rate
                op_prof = self._op_profiles.get(merchant_id)
                if (
                    op_prof is not None
                    and not op.insufficient_data
                    and op.rate is not None
                    and cur.eligible_attempts is not None
                    and cur.confirmed_technical_failures is not None
                    and cur.eligible_attempts >= self.min_window_eligible
                    and cur.confirmed_technical_failures >= self.min_technical_failures
                ):
                    z_op = self._robust_z(op.rate, op_prof, floor=0.02)
                    delta_pp = (op.rate - op_prof.median) * 100.0
                    if z_op >= self.z_threshold_terminal and delta_pp >= 10.0:
                        alerts.append(
                            MerchantAlert(
                                alert_id=f"mad-term-{unit.unit_code}-{local_day.isoformat()}",
                                merchant_id=merchant_id,
                                unit_code=unit.unit_code,
                                category=unit.category,
                                volume_tier=unit.volume_tier,
                                alert_class="TERMINAL_OUTAGE",
                                detector="robust_mad",
                                detected_at_utc=daily_bounds(local_day, unit.timezone)[1],
                                local_date=local_day,
                                severity_score=round(z_op, 3),
                                sample_size=cur.eligible_attempts,
                                reference_size=op_prof.sample_days,
                                current_rate=round(op.rate, 4),
                                reference_rate=round(op_prof.median, 4),
                                delta_pp=round(delta_pp, 2),
                                explanation=(
                                    f"Desvio robusto Mediana/MAD (z={z_op:.1f}) na taxa de falha "
                                    f"operacional (+{delta_pp:.1f} p.p.)."
                                ),
                                evidence={
                                    "robustZ": round(z_op, 3),
                                    "trainMedian": round(op_prof.median, 4),
                                    "trainMad": round(op_prof.mad, 4),
                                },
                            )
                        )

                # 2. Queda de volume via z-score robusto negativo (com guarda de feriado/cobertura)
                vol_prof = self._vol_profiles.get((merchant_id, cur.weekday))
                if (
                    vol_prof is not None
                    and cur.technical_measured
                    and vol_prof.median >= 20.0
                    and cur.expected_open_hours > 0
                    and cur.avg_data_coverage >= 0.85
                    and city_ratios[local_day] >= 0.60
                ):
                    z_vol = self._robust_z(
                        float(cur.total_non_suppressed_events),
                        vol_prof,
                        floor=max(vol_prof.median * 0.12, 3.0),
                    )
                    vol_ratio = cur.total_non_suppressed_events / vol_prof.median
                    if z_vol <= -self.z_threshold_volume and vol_ratio <= 0.40:
                        alerts.append(
                            MerchantAlert(
                                alert_id=f"mad-vol-{unit.unit_code}-{local_day.isoformat()}",
                                merchant_id=merchant_id,
                                unit_code=unit.unit_code,
                                category=unit.category,
                                volume_tier=unit.volume_tier,
                                alert_class="VOLUME_DROP",
                                detector="robust_mad",
                                detected_at_utc=daily_bounds(local_day, unit.timezone)[1],
                                local_date=local_day,
                                severity_score=round(abs(z_vol), 3),
                                sample_size=cur.total_non_suppressed_events,
                                reference_size=int(vol_prof.median),
                                current_rate=round(vol_ratio, 4),
                                reference_rate=1.0,
                                delta_pp=round((vol_ratio - 1.0) * 100.0, 2),
                                explanation=(
                                    f"Queda robusta de volume (z={z_vol:.1f}, "
                                    f"razão={vol_ratio:.2f}) com cobertura normal."
                                ),
                                evidence={"robustZ": round(z_vol, 3)},
                            )
                        )

                # 3. Categoria com evidência adicional de relatos distintos
                cat_prof = self._cat_profiles.get(merchant_id)
                cat_rate = cur.category_decline_rate
                convergent, _ = _count_convergent_category_reports(
                    report_index, merchant_id, local_day
                )
                if (
                    cat_prof is not None
                    and cat_rate is not None
                    and cur.category_declines >= 5
                    and convergent >= 2
                ):
                    z_cat = self._robust_z(cat_rate, cat_prof, floor=0.02)
                    cat_delta_pp = (cat_rate - cat_prof.median) * 100.0
                    if z_cat >= self.z_threshold_category and cat_delta_pp >= 10.0:
                        alerts.append(
                            MerchantAlert(
                                alert_id=f"mad-cat-{unit.unit_code}-{local_day.isoformat()}",
                                merchant_id=merchant_id,
                                unit_code=unit.unit_code,
                                category=unit.category,
                                volume_tier=unit.volume_tier,
                                alert_class="CATEGORY_MISMATCH_DRIFT",
                                detector="robust_mad",
                                detected_at_utc=daily_bounds(local_day, unit.timezone)[1],
                                local_date=local_day,
                                severity_score=round(z_cat + convergent, 3),
                                sample_size=cur.approvals + cur.category_declines,
                                reference_size=cat_prof.sample_days,
                                current_rate=round(cat_rate, 4),
                                reference_rate=round(cat_prof.median, 4),
                                delta_pp=round(cat_delta_pp, 2),
                                explanation=(
                                    f"Desvio robusto em recusas por categoria (z={z_cat:.1f}) "
                                    f"com {convergent} relatos distintos."
                                ),
                                evidence={
                                    "robustZ": round(z_cat, 3),
                                    "convergentDistinctReports": convergent,
                                },
                            )
                        )
        return alerts
