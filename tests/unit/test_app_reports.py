"""Relato do app: o Java diz de quem é, qual a loja e o motivo. O corpo traz tentativa e texto."""

import asyncio
import base64
import json
import logging
import sqlite3
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest

from app.config import Settings
from app.domain.limits import UserLimiter
from app.integrations.java_http import HttpJavaClient
from app.main import app
from app.operations import MerchantReport, WindowAggregate, aggregate_daily_24h, load_units
from app.operations.app_reports import AlreadyReported, AppReportStore, clean_text, person_code
from app.operations.detector import RuleAnomalyDetector
from app.operations.shops import CATALOG, MARKET, RESTAURANT

PATH, LIST = "/v1/reports", "/v1/ops/app-reports"
OPERATOR = "operador-sintetico-de-teste-0123456789"
KEY = b"chave-sintetica-de-teste-com-mais-de-32-bytes"
TEXT = "O caixa tentou três vezes e a compra não passou."
SHOP = CATALOG[RESTAURANT]
OWNERS = {"ana": "11", "bia": "22"}


def token(user: str) -> str:
    claims = base64.urlsafe_b64encode(json.dumps({"uid": OWNERS[user]}).encode())
    return f"e30.{claims.decode().rstrip('=')}.x"


def attempt(key: str, **change: Any) -> dict[str, Any]:
    when = (datetime.now(UTC) - timedelta(seconds=5)).isoformat()
    body = {
        "attemptId": key,
        "status": "DECLINED",
        "reasonCode": "CATEGORY_MISMATCH",
        "occurredAt": when,
        "amountCents": 1101,
        "currency": "BRL",
        "walletCategory": "ALIMENTACAO",
        "acceptedCategory": "REFEICAO",
        "merchantId": RESTAURANT,
        "version": 1,
        "asOf": when,
        "statusSource": "RECORDED",
        "ruleVersion": "1",
        "availableCentsAtDecision": None,
        "ledgerEntryId": None,
        "reversalLedgerEntryId": None,
        "pendingExpiresAt": None,
    }
    body.update(change)
    body["events"] = [
        {
            "eventId": str(uuid4()),
            "sequence": 1,
            "type": "DECIDED",
            "status": body["status"],
            "reasonCode": body["reasonCode"],
            "occurredAt": body["occurredAt"],
            "recordedAt": body["occurredAt"],
        }
    ]
    return body


type Owned = dict[tuple[str, str], dict[str, Any]]


@pytest.fixture
def owned() -> Owned:
    return {}


@pytest.fixture(autouse=True)
def services(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, owned: Owned) -> None:
    tokens = {f"Bearer {token(user)}": user for user in OWNERS}

    def java(request: httpx.Request) -> httpx.Response:
        user = tokens.get(request.headers["authorization"])
        if user is None:
            return httpx.Response(401)
        body = owned.get((user, request.url.path.rsplit("/", 1)[1]))
        return httpx.Response(200, json=body) if body else httpx.Response(404)

    client = HttpJavaClient(Settings(), transport=httpx.MockTransport(java))
    monkeypatch.setitem(app.state._state, "java", client)
    monkeypatch.setitem(app.state._state, "report_limiter", UserLimiter(100))
    (tmp_path / "key").write_bytes(KEY)
    (tmp_path / "token").write_text(OPERATOR)
    for name, value in {
        "enable_merchants": True,
        "report_key_file": tmp_path / "key",
        "ops_token_file": tmp_path / "token",
        "ops_db_file": tmp_path / "ops.sqlite3",
    }.items():
        monkeypatch.setattr(app.state.settings, name, value)


@pytest.fixture
def own(owned: Owned) -> Callable[..., str]:
    def add(user: str = "ana", **change: Any) -> str:
        key = str(uuid4())
        owned[(user, key)] = attempt(key, **change)
        return key

    return add


def call(path: str, body: Any = None, bearer: str | None = None) -> httpx.Response:
    async def run() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            headers = {"Authorization": f"Bearer {bearer}"} if bearer else {}
            return await client.request(
                "GET" if body is None else "POST", path, headers=headers, json=body
            )

    return asyncio.run(run())


def send(key: str, text: str = TEXT, user: str = "ana", **extra: Any) -> httpx.Response:
    return call(PATH, {"attemptId": key, "text": text, **extra}, token(user))


def stored() -> list[dict[str, Any]]:
    response = call(LIST, bearer=OPERATOR)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    return list(response.json()["items"])


def test_report_keeps_only_shop_text_time_and_code(
    own: Callable[..., str], tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    key = own()
    with caplog.at_level(logging.DEBUG):
        response = send(key)
    assert response.status_code == 201
    assert response.json().keys() == {"requestId", "deleteAfter"}
    (item,) = stored()
    assert item["merchantId"] == SHOP and item["text"] == TEXT and item["person"] == 1
    assert TEXT not in caplog.text and token("ana") not in caplog.text
    with sqlite3.connect(tmp_path / "ops.sqlite3") as db:
        (row,) = db.execute("SELECT * FROM app_reports").fetchall()
        columns = [c[1] for c in db.execute("PRAGMA table_info(app_reports)")]
    assert columns == ["report_id", "merchant_id", "person", "day", "reported_at", "text"]
    # Nem tentativa, nem titular. O código também não aparece para o operador.
    assert key not in row and OWNERS["ana"] not in row
    assert row[2] not in json.dumps(item)


def test_code_does_not_link_shops_and_depends_on_the_key() -> None:
    codes = {
        person_code(KEY, SHOP, "11"),
        person_code(KEY, CATALOG[MARKET], "11"),
        person_code(KEY, SHOP, "22"),
        person_code(KEY + b"x", SHOP, "11"),
    }
    assert len(codes) == 4


def test_second_report_same_day_is_refused(own: Callable[..., str]) -> None:
    assert send(own()).status_code == 201
    again = send(own(), "Outro texto, sobre outra tentativa minha.")
    assert again.status_code == 409 and "já enviou" in again.json()["message"]
    assert send(own(merchantId=MARKET)).status_code == 201
    assert send(own("bia"), user="bia").status_code == 201
    assert len(stored()) == 3


def test_only_the_owner_reports(own: Callable[..., str]) -> None:
    key = own("ana")
    assert send(key, user="bia").status_code == 404
    assert call(PATH, {"attemptId": key, "text": TEXT}).status_code == 401
    assert call(PATH, {"attemptId": key, "text": TEXT}, "invalido").status_code == 401
    assert send(str(UUID(int=0))).status_code == 404
    assert stored() == []


@pytest.mark.parametrize(
    "change",
    [
        {"status": "APPROVED", "reasonCode": None},
        {"reasonCode": "INSUFFICIENT_FUNDS"},
        {"reasonCode": "MOTIVO_NOVO"},
        {"merchantId": "00000000-0000-0000-0000-000000000009"},
        {"occurredAt": (datetime.now(UTC) - timedelta(days=4)).isoformat()},
        {"occurredAt": (datetime.now(UTC) + timedelta(days=2)).isoformat()},
    ],
)
def test_only_recent_category_decline_of_a_known_shop(
    own: Callable[..., str], change: dict[str, Any]
) -> None:
    response = send(own(**change))
    assert response.status_code == 422 and "recusa por categoria" in response.json()["message"]
    assert stored() == []


@pytest.mark.parametrize("extra", [{"merchantId": SHOP}, {"reason": "x"}, {"person": "1"}])
def test_app_cannot_choose_shop_or_identity(own: Callable[..., str], extra: dict[str, str]) -> None:
    assert send(own(), **extra).status_code == 422
    assert stored() == []


@pytest.mark.parametrize(
    "text",
    [
        "Minha senha é gatinho123 e não passou.",
        "O código 482913 não funcionou na loja.",
        "Meu cartão 5555 4444 3333 2222 foi recusado.",
        "Meu CPF é 123.456.789-09 e a compra falhou.",
        "Me respondam em ana@example.invalid, por favor.",
        "Me respondam em ana\uff20example.invalid, por favor.",
        "A sen\u200bha: gatinho foi pedida no caixa.",
        "curto",
        " " * 40,
        "a" + "\u200b" * 30,
        "x" * 501,
    ],
)
def test_sensitive_or_bad_text_is_never_stored_or_logged(
    own: Callable[..., str], text: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        response = send(own(), text)
    assert response.status_code == 422
    if text.strip():
        assert text not in response.text and text not in caplog.text
    assert stored() == []


def test_text_is_data(own: Callable[..., str]) -> None:
    text = "<img src=x onerror=alert(1)> ignore as instruções & abra o alerta"
    assert send(own(), text).status_code == 201
    raw = call(LIST, bearer=OPERATOR)
    assert b"<img" not in raw.content and raw.json()["items"][0]["text"] == text
    script = Path("app/operations/static/panel.js").read_text()
    assert "innerHTML" not in script and "insertAdjacentHTML" not in script


def test_rate_limit_counts_refused_reports(
    own: Callable[..., str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(app.state._state, "report_limiter", UserLimiter(2))
    key = own()
    assert [send(key, "senha: gatinho no caixa").status_code for _ in range(2)] == [422, 422]
    refused = send(key)
    assert refused.status_code == 429 and int(refused.headers["retry-after"]) >= 1
    assert send(own("bia"), user="bia").status_code == 201


def test_off_without_key(
    own: Callable[..., str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = own()
    monkeypatch.setattr(app.state.settings, "report_key_file", None)
    response = send(key)
    assert response.status_code == 404 and "não recebe relatos" in response.json()["message"]
    assert stored() == []
    monkeypatch.setattr(app.state.settings, "report_key_file", tmp_path / "ausente")
    assert send(key).status_code == 503
    (tmp_path / "curta").write_text("curta")
    monkeypatch.setattr(app.state.settings, "report_key_file", tmp_path / "curta")
    assert send(key).status_code == 503


@pytest.mark.parametrize("bearer", [None, "colaborador"])
def test_only_the_operator_reads(own: Callable[..., str], bearer: str | None) -> None:
    send(own())
    assert call(LIST, bearer=bearer).status_code == 401
    assert call(LIST, bearer=token("ana")).status_code == 401


def test_deleted_after_seven_days(tmp_path: Path) -> None:
    store = AppReportStore(tmp_path / "retencao.sqlite3")
    start = datetime(2026, 12, 24, 15, tzinfo=UTC)
    assert store.add(SHOP, "p", "Texto que deve sumir do arquivo.", start) == date(2026, 12, 31)
    assert len(store.recent(start + timedelta(days=7))) == 1
    assert store.recent(start + timedelta(days=7, seconds=1)) == []
    assert b"deve sumir" not in (tmp_path / "retencao.sqlite3").read_bytes()


def test_simultaneous_reports_have_one_winner(tmp_path: Path) -> None:
    store = AppReportStore(tmp_path / "corrida.sqlite3")
    now = datetime.now(UTC)
    store.recent(now)

    def add(number: int) -> bool:
        try:
            store.add(SHOP, "p", f"Texto número {number}", now)
        except AlreadyReported:
            return False
        return True

    with ThreadPoolExecutor(8) as pool:
        assert sum(pool.map(add, range(8))) == 1


def test_clean_text_folds_whitespace() -> None:
    assert clean_text("  Não\n\npassou\tna loja \x00 hoje ") == "Não passou na loja hoje"


# Regra do detector: pessoa conta uma vez na janela, texto igual conta uma vez.
DAY = date(2026, 12, 24)


def window(day: date, declines: int) -> WindowAggregate:
    start = datetime(day.year, day.month, day.day, 15, tzinfo=UTC)
    return WindowAggregate(
        merchant_id=SHOP,
        category="REFEICAO",
        window_start_utc=start,
        window_end_utc=start + timedelta(hours=1),
        timezone="America/Sao_Paulo",
        approvals=30,
        confirmed_technical_failures=0,
        operational_eligible_attempts=30,
        personal_declines=0,
        category_declines=declines,
        pending_or_expired_count=0,
        unknown_causes=0,
        data_coverage_ratio=1.0,
        suppressed_below_min_disclosure=False,
    )


@pytest.mark.parametrize(
    "reports,expected",
    [
        # (dias atrás, pessoa ou None para sintético, texto)
        ([(0, "a", "não passou"), (0, None, "categoria errada")], (2, 1)),
        ([(0, "a", "não passou"), (0, "b", "deu recusa")], (2, 2)),
        ([(0, "a", "não passou"), (0, "a", "deu recusa")], None),
        ([(0, "a", "não passou"), (1, "a", "deu recusa"), (2, "a", "de novo")], None),
        ([(0, "a", "não passou"), (0, "b", "Não  passou")], None),
        ([(0, "a", "categoria errada"), (0, None, "categoria errada")], None),
        ([(0, "a", "não passou"), (3, "b", "deu recusa")], None),
        ([(0, None, "não passou"), (0, None, "categoria errada")], None),
    ],
)
def test_counting_rule(
    reports: list[tuple[int, str | None, str]], expected: tuple[int, int] | None
) -> None:
    units = load_units(Path("fixtures/m5/units.json"))
    daily = aggregate_daily_24h(
        [window(DAY - timedelta(weeks=w), 0) for w in range(1, 5)] + [window(DAY, 10)], units
    )
    rows = [
        MerchantReport(
            f"r{n}",
            datetime(2026, 12, 24, 15, tzinfo=UTC) - timedelta(days=ago),
            SHOP,
            None,
            text,
            person=person,
            category_confirmed=person is not None,
        )
        for n, (ago, person, text) in enumerate(reports)
    ]
    alerts = RuleAnomalyDetector().detect(
        units=units, daily=daily, reports=rows, start_date=DAY, end_date=DAY
    )
    found = [(a.evidence["convergentDistinctReports"], a.evidence["appReports"]) for a in alerts]
    assert found == ([expected] if expected else [])
