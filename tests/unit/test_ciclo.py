"""Junção do dia do Java com histórico sintético, sem HTTP. O roteiro completo é make demo-ciclo."""

import json
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml

from app.operations import (
    MerchantReport,
    RobustMadAnomalyDetector,
    RuleAnomalyDetector,
    WindowAggregate,
    aggregate_daily_24h,
    load_units,
)
from app.operations.contract import UNITS, ZONE, read_alerts
from app.operations.exporter import activity_records
from app.operations.nearby import status
from app.operations.shops import CATALOG, MARKET, RESTAURANT
from scripts import ciclo
from scripts.demo_ciclo import AFTER_ALERT, FOUR, REST
from scripts.m5_generate import generate_dataset
from scripts.m5_validate import validate_aggregates

TEXTS = (
    "Relato sintético: o caixa disse que a categoria não serve nesta loja.",
    "Relato sintético: tentei pagar com alimentação e foi recusado.",
)
DAY = date(2026, 12, 24)
NOW = datetime(2026, 12, 24, 17, 30, tzinfo=UTC)  # 14h30 em São Paulo
SHOP = CATALOG[RESTAURANT]
MARKET_UNIT = CATALOG[MARKET]
UNIT_PROFILES = load_units(Path("fixtures/m5/units.json"))
ZEROS = {
    "approvals": 0,
    "personalDeclines": 0,
    "categoryDeclines": 0,
    "pendingOrExpiredCount": 0,
    "unknownCauses": 0,
}


@pytest.fixture(scope="module")
def generated(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("m5")
    generate_dataset(20261215, path)
    return path / "aggregates.jsonl"


def payload(now: datetime = NOW, day: date = DAY, **last_hour: int) -> dict[str, Any]:
    """Resposta como a do Java: zeros nas horas vazias e supressão de 1 a 4 eventos."""
    start = datetime.combine(day, datetime.min.time(), ZONE).astimezone(UTC)
    windows = []
    for merchant, category in ((RESTAURANT, "REFEICAO"), (MARKET, "ALIMENTACAO")):
        hour = start
        while hour <= now:
            current = hour + timedelta(hours=1) > now
            counts: dict[str, int | None] = dict(ZEROS)
            if current and merchant == RESTAURANT:
                counts.update(last_hour)
            hidden = 0 < sum(v or 0 for v in counts.values()) < 5
            if hidden:
                counts = dict.fromkeys(counts)
            windows.append(
                {
                    "source": "JAVA",
                    "merchantId": merchant,
                    "category": category,
                    "windowStartUtc": hour.isoformat().replace("+00:00", "Z"),
                    "windowEndUtc": (hour + timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
                    "timezone": "America/Sao_Paulo",
                    "partial": current,
                    "confirmedTechnicalFailures": None,
                    "operationalEligibleAttempts": None,
                    **counts,
                    "dataCoverageRatio": 0.5 if current else 1.0,
                    "minDisclosureThreshold": 5,
                    "suppressedBelowMinDisclosure": hidden,
                    "notMeasured": ["confirmedTechnicalFailures", "operationalEligibleAttempts"],
                }
            )
            hour += timedelta(hours=1)
    return {
        "day": day.isoformat(),
        "timezone": "America/Sao_Paulo",
        "generatedAtUtc": now.isoformat(),
        "windows": windows,
    }


def reports(*texts: str) -> list[MerchantReport]:
    return [MerchantReport(f"r{n}", NOW, SHOP, None, text) for n, text in enumerate(texts)]


type Run = Callable[..., list[dict[str, Any]]]


@pytest.fixture
def run(tmp_path: Path, generated: Path) -> Run:
    def evaluate(
        texts: tuple[str, ...] = TEXTS, now: datetime = NOW, day: date = DAY, **counts: int
    ) -> list[dict[str, Any]]:
        windows = ciclo.java_windows(payload(now, day, **counts), day, tmp_path / "java.jsonl")
        history = ciclo.synthetic_history(generated, day)
        relatos = [
            MerchantReport(r.report_id, now, r.merchant_id, None, r.text) for r in reports(*texts)
        ]
        return ciclo.evaluate(windows, history, relatos, UNIT_PROFILES, day, now)

    return evaluate


def by_shop(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {record["merchantId"]: record for record in records}


def test_six_declines_and_two_reports_open_one_labelled_alert(run: Run) -> None:
    rows = by_shop(run(categoryDeclines=6, approvals=6))
    alert = rows[SHOP]
    assert alert["displayStatus"] == "UNDER_VERIFICATION" and alert["sampleSize"] == 12
    evidence = alert["evidence"]
    assert evidence["source"] == "JAVA_API" and evidence["referenceSource"] == "SYNTHETIC"
    assert evidence["partialWindow"] is True and evidence["appReportCount"] == 0
    # Dia em curso: termina na coleta, sem cobertura de dia inteiro nem falha técnica inventada.
    assert alert["firstDetectedAt"] == evidence["windowEndUtc"] == "2026-12-24T17:30:00Z"
    assert evidence["dataCoverageRatio"] is None
    assert evidence["confirmedTechnicalFailures"] is None
    assert "histórico sintético" in alert["observedFact"]
    assert "0 do app" in alert["observedFact"] and "2 do roteiro sintético" in alert["observedFact"]
    assert "Não são confirmação independente" in alert["observedFact"]
    assert "ligação com o estabelecimento do Java é fixa" in alert["nextCheck"]
    assert rows[MARKET_UNIT]["displayStatus"] == "INSUFFICIENT_DATA"
    assert status(SHOP, list(rows.values()))[0] == "UNDER_VERIFICATION"


@pytest.mark.parametrize(
    "texts,counts",
    [
        (TEXTS, {"categoryDeclines": 4}),
        (TEXTS, {"categoryDeclines": 4, "approvals": 6}),
        ((), {"categoryDeclines": 6, "approvals": 6}),
        (TEXTS[:1], {"categoryDeclines": 6, "approvals": 6}),
        ((TEXTS[0], TEXTS[0]), {"categoryDeclines": 6, "approvals": 6}),
        (TEXTS, {"personalDeclines": 40}),
        (TEXTS, {}),
    ],
)
def test_no_alert(run: Run, texts: tuple[str, ...], counts: dict[str, int]) -> None:
    rows = run(texts, **counts)
    assert [r["displayStatus"] for r in rows] == ["INSUFFICIENT_DATA"] * 2
    assert status(SHOP, rows)[0] == "INSUFFICIENT_DATA"


def test_hidden_count_is_not_published_as_zero(run: Run) -> None:
    evidence = by_shop(run(categoryDeclines=4))[SHOP]["evidence"]
    assert evidence["categoryDeclines"] is None and evidence["observedValue"] is None


@pytest.mark.parametrize("hidden", [0, 1, 3, 14])
def test_alert_says_the_rate_leaves_hidden_hours_out(
    generated: Path, tmp_path: Path, hidden: int
) -> None:
    """Achado da revisão: 4 aprovações ocultas e 5 recusas davam 100% sem aviso (real 5/9)."""
    body = payload(categoryDeclines=5)
    shop = [w for w in body["windows"] if w["merchantId"] == RESTAURANT]
    for window in shop[:hidden]:
        window.update(dict.fromkeys(ZEROS), suppressedBelowMinDisclosure=True)
    # Horas ocultas de outra loja não entram na contagem desta.
    other = next(w for w in body["windows"] if w["merchantId"] == MARKET)
    other.update(dict.fromkeys(ZEROS), suppressedBelowMinDisclosure=True)
    windows = ciclo.java_windows(body, DAY, tmp_path / "java.jsonl")
    history = ciclo.synthetic_history(generated, DAY)
    rows = by_shop(ciclo.evaluate(windows, history, reports(*TEXTS), UNIT_PROFILES, DAY, NOW))
    alert = rows[SHOP]
    assert alert["displayStatus"] == "UNDER_VERIFICATION"
    assert alert["evidence"]["observedValue"] == 1.0
    assert alert["evidence"]["hiddenWindows"] == hidden
    assert "A taxa não é a do dia" in alert["observedFact"]
    assert f"1 a 4 tentativas ficam fora (ocultas: {hidden})" in alert["observedFact"]
    assert rows[MARKET_UNIT]["evidence"]["hiddenWindows"] == 1


def test_panel_puts_the_note_next_to_each_number() -> None:
    script = Path("app/operations/static/panel.js").read_text()
    for number in (
        "measured(e, e.observedValue, alert.sampleSize)",
        "alert.sampleSize",
        "value(e.categoryDeclines)",
    ):
        assert number + " + coverageNote(" in script
    assert "value(e.observedValue)" not in script and "value(e.referenceValue)" not in script


@pytest.mark.parametrize("offset", range(7))
def test_every_weekday_has_reference(run: Run, offset: int) -> None:
    now = NOW + timedelta(days=offset)
    rows = by_shop(run(now=now, day=DAY + timedelta(days=offset), categoryDeclines=6, approvals=6))
    assert rows[SHOP]["displayStatus"] == "UNDER_VERIFICATION"
    assert rows[SHOP]["evidence"]["referenceSampleSize"] >= 40


@pytest.mark.parametrize("hour", [3, 4, 15, 26])
def test_java_never_opens_terminal_or_volume_signal(
    generated: Path, tmp_path: Path, hour: int
) -> None:
    """Quase toda a cobertura e volume zero: sem a guarda, viraria queda de volume."""
    now = datetime(2026, 12, 24, tzinfo=UTC) + timedelta(hours=hour, minutes=59)
    cases: list[dict[str, int]] = [{}, {"approvals": 3}, {"approvals": 25}]
    for counts in cases:
        windows = ciclo.java_windows(payload(now, DAY, **counts), DAY, tmp_path / "java.jsonl")
        full = [
            WindowAggregate(
                **{
                    name: getattr(w, name)
                    for name in WindowAggregate.__slots__
                    if name != "data_coverage_ratio"
                },
                data_coverage_ratio=1.0,
            )
            for w in windows
        ]
        history = ciclo.synthetic_history(generated, DAY)
        daily = aggregate_daily_24h([*history, *full], UNIT_PROFILES)
        today = daily[(SHOP, DAY)]
        assert today.confirmed_technical_failures is None and today.eligible_attempts is None
        assert today.operational_rate.rate is None and today.operational_rate.insufficient_data
        mad = RobustMadAnomalyDetector()
        mad.fit(
            daily=daily, train_start=DAY - timedelta(days=40), train_end=DAY - timedelta(days=1)
        )
        for detector in (RuleAnomalyDetector(), mad):
            assert not detector.detect(
                units=UNIT_PROFILES, daily=daily, reports=[], start_date=DAY, end_date=DAY
            )
        assert activity_records(daily, UNIT_PROFILES, DAY, []) == []


def test_undeclared_null_is_refused(generated: Path, tmp_path: Path) -> None:
    (row, *_) = ciclo.java_windows(payload(), DAY, tmp_path / "java.jsonl")
    fields = {name: getattr(row, name) for name in WindowAggregate.__slots__}
    changes: list[dict[str, Any]] = [{"not_measured": frozenset()}, {"category_declines": None}]
    for change in changes:
        with pytest.raises(ValueError, match="nulo sem supressão"):
            aggregate_daily_24h([WindowAggregate(**{**fields, **change})], UNIT_PROFILES)


def test_history_is_four_weeks_before_and_only_the_two_shops(generated: Path) -> None:
    history = ciclo.synthetic_history(generated, DAY)
    days = {row.local_date for row in history}
    assert {row.merchant_id for row in history} == {SHOP, MARKET_UNIT}
    assert max(days) < DAY and {DAY - timedelta(weeks=w) for w in range(1, 5)} <= days


def test_mapping_keeps_category() -> None:
    assert UNITS[SHOP]["category"] == "REFEICAO" and UNITS[MARKET_UNIT]["category"] == "ALIMENTACAO"
    assert UNITS[SHOP]["neighborhood"] == UNITS[MARKET_UNIT]["neighborhood"]


@pytest.mark.parametrize(
    "change",
    [
        {"merchantId": "00000000-0000-0000-0000-000000000009"},
        {"source": "SYNTHETIC"},
        {"category": "ALIMENTACAO"},
        {"confirmedTechnicalFailures": 0},
        {"notMeasured": []},
        {"approvals": None},
        {"approvals": 3},
        {"partial": None},
        {"windowStartUtc": "2026-12-23T03:00:00Z", "windowEndUtc": "2026-12-23T04:00:00Z"},
    ],
)
def test_bad_java_row_is_refused(tmp_path: Path, change: dict[str, object]) -> None:
    body = payload()
    body["windows"][0].update(change)
    with pytest.raises(ValueError):
        ciclo.java_windows(body, DAY, tmp_path / "java.jsonl")
    with pytest.raises(ValueError, match="outro dia"):
        ciclo.java_windows(payload(), DAY - timedelta(days=1), tmp_path / "java.jsonl")


def test_synthetic_batch_still_refuses_java_rows(tmp_path: Path) -> None:
    path = tmp_path / "java.jsonl"
    ciclo.java_windows(payload(), DAY, path)
    assert validate_aggregates(path, {SHOP, MARKET_UNIT}, java=True)[0] == []
    assert validate_aggregates(path, {SHOP, MARKET_UNIT})[0]


def test_repeat_keeps_one_alert_and_first_detection(run: Run, tmp_path: Path) -> None:
    out = tmp_path / "ciclo.jsonl"
    ciclo.publish(run((), categoryDeclines=6, approvals=6), out)
    ciclo.publish(run(now=NOW + timedelta(minutes=5), categoryDeclines=6, approvals=6), out)
    first = by_shop(read_alerts(out, detector=True))[SHOP]
    assert first["firstDetectedAt"] == "2026-12-24T17:35:00Z"
    ciclo.publish(run(now=NOW + timedelta(minutes=9), categoryDeclines=6, approvals=6), out)
    rows = read_alerts(out, detector=True)
    again = by_shop(rows)[SHOP]
    assert len(rows) == 2 and again["id"] == first["id"]
    assert again["firstDetectedAt"] == first["firstDetectedAt"]
    assert again["updatedAt"] == "2026-12-24T17:39:00Z"


def test_script_amounts_identify_each_purchase() -> None:
    cents = [p.cents for p in [*FOUR, *REST, *AFTER_ALERT]]
    assert len(cents) == len(set(cents)) == 15


def test_service_token_and_current_hour_only_in_the_cycle() -> None:
    base = Path("compose.yaml").read_text()
    assert "OPERACAO" not in base and "operacao_token" not in base
    services = yaml.safe_load(Path("compose.ciclo.yaml").read_text())["services"]
    assert services["beneficios-api"]["environment"]["OPERACAO_INCLUIR_HORA_EM_CURSO"] == "true"
    assert "OPERACAO_TOKEN" not in services["beneficios-api"]["environment"]
    assert "operacao_token" not in json.dumps(services["api"])
    # A rota de relatos também só existe no ciclo.
    assert "REPORT_KEY" not in base and "report_key" not in base
    assert services["api"]["environment"]["REPORT_KEY_FILE"] == "/run/secrets/report_key"
