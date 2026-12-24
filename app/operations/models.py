from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo


def daily_bounds(day: date, timezone: str) -> tuple[datetime, datetime]:
    """D14: dia civil local [início, fim), disponível no instante fim."""
    zone = ZoneInfo(timezone)
    start = datetime.combine(day, time.min, zone)
    return start.astimezone(UTC), (start + timedelta(days=1)).astimezone(UTC)


AlertClass = Literal["TERMINAL_OUTAGE", "VOLUME_DROP", "CATEGORY_MISMATCH_DRIFT"]
DetectorKind = Literal["rule", "robust_mad"]

WEEKDAY_KEYS: tuple[str, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


@dataclass(frozen=True, slots=True)
class OpeningWindow:
    open_hour: int
    close_hour: int

    @property
    def duration_hours(self) -> int:
        return max(self.close_hour - self.open_hour, 0)


@dataclass(frozen=True, slots=True)
class UnitProfile:
    unit_code: str
    merchant_id: str
    name: str
    category: str
    neighborhood: str
    timezone: str
    opened_at: date
    volume_tier: str
    opening_hours: Mapping[str, OpeningWindow | None]

    def expected_open_hours(self, local_day: date) -> int:
        if local_day < self.opened_at:
            return 0
        window = self.opening_hours.get(WEEKDAY_KEYS[local_day.weekday()])
        return window.duration_hours if window is not None else 0


@dataclass(frozen=True, slots=True)
class WindowAggregate:
    merchant_id: str
    category: str
    window_start_utc: datetime
    window_end_utc: datetime
    timezone: str
    approvals: int | None
    confirmed_technical_failures: int | None
    operational_eligible_attempts: int | None
    personal_declines: int | None
    category_declines: int | None
    pending_or_expired_count: int | None
    unknown_causes: int | None
    data_coverage_ratio: float
    suppressed_below_min_disclosure: bool
    not_measured: frozenset[str] = frozenset()

    @property
    def local_date(self) -> date:
        return self.window_start_utc.astimezone(ZoneInfo(self.timezone)).date()


@dataclass(frozen=True, slots=True)
class MerchantReport:
    report_id: str
    reported_at_utc: datetime
    merchant_id: str | None
    neighborhood_hint: str | None
    text: str
    # Só no relato do app: quem enviou (código opaco) e a recusa por categoria vista pelo Java.
    person: str | None = None
    category_confirmed: bool = False


@dataclass(frozen=True, slots=True)
class OperationalRate:
    confirmed_technical_failures: int | None
    approvals: int
    eligible_attempts: int | None
    rate: float | None
    insufficient_data: bool

    @classmethod
    def compute(cls, *, approvals: int, confirmed_technical_failures: int) -> OperationalRate:
        """Taxa de falha operacional (SPEC §8 M5.4): falhas técnicas / (aprovações + falhas).

        Recusas por saldo, categoria, pendências/expiradas e causas desconhecidas ficam FORA.
        Sem denominador válido (`eligible == 0`) => `rate=None`, `insufficient_data=True`.
        """
        eligible = approvals + confirmed_technical_failures
        if eligible <= 0:
            return cls(
                confirmed_technical_failures=confirmed_technical_failures,
                approvals=approvals,
                eligible_attempts=0,
                rate=None,
                insufficient_data=True,
            )
        return cls(
            confirmed_technical_failures=confirmed_technical_failures,
            approvals=approvals,
            eligible_attempts=eligible,
            rate=confirmed_technical_failures / eligible,
            insufficient_data=False,
        )


@dataclass(frozen=True, slots=True)
class DailyUnitSummary:
    merchant_id: str
    local_date: date
    weekday: int
    approvals: int
    # None: alguma fonte do dia não mede falha técnica. Não é zero.
    confirmed_technical_failures: int | None
    eligible_attempts: int | None
    personal_declines: int
    category_declines: int
    pending_or_expired: int
    unknown_causes: int
    total_non_suppressed_events: int
    suppressed_windows: int
    window_count: int
    avg_data_coverage: float
    expected_open_hours: int
    first_window_utc: datetime

    @property
    def technical_measured(self) -> bool:
        return self.confirmed_technical_failures is not None

    @property
    def operational_rate(self) -> OperationalRate:
        if self.confirmed_technical_failures is None:
            return OperationalRate(None, self.approvals, None, None, True)
        return OperationalRate.compute(
            approvals=self.approvals,
            confirmed_technical_failures=self.confirmed_technical_failures,
        )

    @property
    def category_decline_rate(self) -> float | None:
        denom = self.approvals + self.category_declines
        if denom <= 0:
            return None
        return self.category_declines / denom


@dataclass(frozen=True, slots=True)
class MerchantAlert:
    alert_id: str
    merchant_id: str
    unit_code: str
    category: str
    volume_tier: str
    alert_class: AlertClass
    detector: DetectorKind
    detected_at_utc: datetime
    local_date: date
    severity_score: float
    sample_size: int
    reference_size: int
    current_rate: float | None
    reference_rate: float | None
    delta_pp: float | None
    explanation: str
    evidence: dict[str, Any] = field(default_factory=dict)


def _parse_utc(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(UTC)


def load_units(path: Path) -> dict[str, UnitProfile]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    units: dict[str, UnitProfile] = {}
    for item in raw:
        hours: dict[str, OpeningWindow | None] = {}
        for day_key, val in item["openingHours"].items():
            if val is None:
                hours[day_key] = None
            else:
                open_h = int(str(val["open"]).split(":")[0])
                close_h = int(str(val["close"]).split(":")[0])
                hours[day_key] = OpeningWindow(open_hour=open_h, close_hour=close_h)
        profile = UnitProfile(
            unit_code=str(item["unitCode"]),
            merchant_id=str(item["merchantId"]),
            name=str(item["name"]),
            category=str(item["category"]),
            neighborhood=str(item["neighborhood"]),
            timezone=str(item["timezone"]),
            opened_at=date.fromisoformat(str(item["openedAt"])),
            volume_tier=str(item["volumeTier"]),
            opening_hours=hours,
        )
        units[profile.merchant_id] = profile
    return units


def load_aggregates(path: Path) -> list[WindowAggregate]:
    rows: list[WindowAggregate] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            r = json.loads(line)
            rows.append(
                WindowAggregate(
                    merchant_id=str(r["merchantId"]),
                    category=str(r["category"]),
                    window_start_utc=_parse_utc(str(r["windowStartUtc"])),
                    window_end_utc=_parse_utc(str(r["windowEndUtc"])),
                    timezone=str(r["timezone"]),
                    approvals=r["approvals"],
                    confirmed_technical_failures=r["confirmedTechnicalFailures"],
                    operational_eligible_attempts=r["operationalEligibleAttempts"],
                    personal_declines=r["personalDeclines"],
                    category_declines=r["categoryDeclines"],
                    pending_or_expired_count=r["pendingOrExpiredCount"],
                    unknown_causes=r["unknownCauses"],
                    data_coverage_ratio=float(r["dataCoverageRatio"]),
                    suppressed_below_min_disclosure=bool(r["suppressedBelowMinDisclosure"]),
                    not_measured=frozenset(r.get("notMeasured", ())),
                )
            )
    return rows


def load_reports(path: Path) -> list[MerchantReport]:
    rows: list[MerchantReport] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            r = json.loads(line)
            rows.append(
                MerchantReport(
                    report_id=str(r["reportId"]),
                    reported_at_utc=_parse_utc(str(r["reportedAtUtc"])),
                    merchant_id=str(r["merchantId"]) if r.get("merchantId") else None,
                    neighborhood_hint=(
                        str(r["neighborhoodHint"]) if r.get("neighborhoodHint") else None
                    ),
                    text=str(r["text"]),
                )
            )
    return rows
