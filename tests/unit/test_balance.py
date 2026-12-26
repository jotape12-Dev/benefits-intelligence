import asyncio
import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

import httpx
import pytest

from app.ai import AIMode, ModelRequest, ModelResponse, ModelUnavailableError
from app.ai.balance_model import BALANCE_LABELS, BALANCE_PROMPT, parse_balance_json
from app.ai.client import _build_ollama_messages
from app.config import Settings
from app.domain.balance import (
    MAX_PAGES,
    MAX_READS,
    PAGE_SIZE,
)
from app.domain.balance_question import BalanceQuestion, balance_question
from app.domain.input import LOCAL
from app.domain.limits import JavaFailure, UserLimiter
from app.integrations.java import (
    BALANCE_PATH,
    PATH,
    STATEMENT_PATH,
    Authorized,
    FakeJavaClient,
    LedgerEntry,
    StatementPage,
    WalletBalance,
)
from app.integrations.java_http import HttpJavaClient
from app.main import app
from app.operations.shops import MARKET, RESTAURANT

MEAL, FOOD, BRUNO = UUID(int=1), UUID(int=2), UUID(int=9)
QUESTION = "Por que meu saldo mudou?"
TOKEN = "fake.eyJ1aWQiOiJhbmEifQ.signature"
NOW = datetime.now(UTC)
START = datetime.combine(NOW.astimezone(LOCAL).date() - timedelta(days=7), datetime.min.time())
START = START.replace(tzinfo=LOCAL)
FILTERS = {"localDate": "2026-12-15", "amountCents": 8200}
Kind = Literal["CREDIT", "PURCHASE", "REVERSAL"]


def entry(
    number: int,
    kind: Kind,
    cents: int,
    *,
    hours: float = 1,
    wallet: UUID = MEAL,
    shop: str | None = None,
    reverses: int | None = None,
) -> LedgerEntry:
    """`hours` é há quanto tempo o lançamento entrou."""
    return LedgerEntry(
        number,
        wallet,
        kind,
        cents,
        NOW - timedelta(hours=hours),
        UUID(shop) if shop else None,
        reverses,
    )


class Java(FakeJavaClient):
    """Executa uma ação antes de cada leitura, para mudar o livro no meio da consulta."""

    before: Callable[[int], None] = staticmethod(lambda _: None)

    def _authorize(self, token: str, path: str) -> str:
        self.before(len(self.calls))
        return super()._authorize(token, path)


def install(monkeypatch: pytest.MonkeyPatch, rows: list[LedgerEntry], **extra: Any) -> Java:
    java = Java(
        {"ana": (), "bruno": ()},
        sessions={"a": "ana", "b": "bruno"},
        forbidden=("rh",),
        wallets={"ana": {MEAL: "refeição", FOOD: "alimentação"}, "bruno": {BRUNO: "refeição"}},
        ledger={"ana": rows, "bruno": [entry(900, "CREDIT", 77_77, wallet=BRUNO)]},
        **extra,
    )
    monkeypatch.setitem(app.state._state, "java", java)
    monkeypatch.setitem(app.state._state, "limiter", UserLimiter(50))
    monkeypatch.setitem(app.state._state, "policy_repo", None)
    return java


def post(token: str = "a", question: str = QUESTION, path: str = "", **body: object) -> Any:
    async def run() -> httpx.Response:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            return await client.post(
                "/v1/diagnoses" + path,
                headers={"Authorization": f"Bearer {token}"},
                json={"question": question, **body},
            )

    return asyncio.run(run())


def example() -> list[LedgerEntry]:
    return [
        entry(1, "CREDIT", 50_00, hours=24 * 20),
        entry(2, "CREDIT", 200_00, hours=100),
        entry(3, "PURCHASE", 80_00, hours=90, shop=RESTAURANT),
        entry(4, "PURCHASE", 38_00, hours=80, shop=RESTAURANT),
        entry(5, "PURCHASE", 12_00, hours=70, shop=RESTAURANT),
        entry(6, "REVERSAL", 12_00, hours=60, shop=RESTAURANT, reverses=5),
        entry(7, "CREDIT", 30_00, hours=24 * 30, wallet=FOOD),
    ]


def test_example_by_wallet(monkeypatch: pytest.MonkeyPatch) -> None:
    java = install(monkeypatch, example())
    body = post().json()
    day = f"{START:%d/%m}"
    bought = (NOW - timedelta(hours=70)).astimezone(LOCAL)
    returned = (NOW - timedelta(hours=60)).astimezone(LOCAL)
    shop = body["evidence"][0]["wallets"][0]["movements"][0]["demoShopName"]
    assert body["message"].split("\n") == [
        f"Suas carteiras desde o início de {day}:",
        "Refeição: de R$ 50,00 para R$ 132,00.",
        "+ R$ 200,00 em 1 crédito · − R$ 130,00 em 3 compras · + R$ 12,00 em 1 estorno.",
        f"O estorno de R$ 12,00 em {returned:%d/%m} devolveu a compra de {bought:%d/%m} "
        f"em {shop} (nome fictício da demo).",
        "Alimentação: R$ 30,00, sem movimentos no período.",
        "Recusas e compras pendentes não mudam o saldo.",
    ]
    assert body["outcome"] == "EXPLAINED" and body["nextAction"] == "VIEW_WALLET"
    assert body["mode"] == "RULES" and body["realModelStages"] == []
    assert body["attemptId"] is None and body["candidates"] == []
    (evidence,) = body["evidence"]
    assert evidence["type"] == "STATEMENT" and evidence["complete"] is True
    meal, food = evidence["wallets"]
    assert (meal["openingCents"], meal["currentCents"]) == (50_00, 132_00)
    assert (food["openingCents"], food["currentCents"], food["movements"]) == (30_00, 30_00, [])
    reversal = meal["movements"][0]
    assert (reversal["entryId"], reversal["reversedEntryId"]) == (6, 5)
    assert datetime.fromisoformat(reversal["reversedOccurredAt"]) == NOW - timedelta(hours=70)
    assert [p for _, p in java.calls] == [STATEMENT_PATH, BALANCE_PATH, STATEMENT_PATH]


def test_window_starts_at_local_midnight(monkeypatch: pytest.MonkeyPatch) -> None:
    def at(number: int, when: datetime) -> LedgerEntry:
        return LedgerEntry(number, MEAL, "CREDIT", 10_00, when)

    install(monkeypatch, [at(1, START - timedelta(microseconds=1)), at(2, START)])
    wallet = post().json()["evidence"][0]["wallets"][0]
    assert [m["entryId"] for m in wallet["movements"]] == [2]
    assert (wallet["openingCents"], wallet["currentCents"]) == (10_00, 20_00)


@pytest.mark.parametrize("position", [1, 2])
def test_entry_between_reads_is_read_again(monkeypatch: pytest.MonkeyPatch, position: int) -> None:
    """Uma compra entra antes do saldo (1) ou depois dele (2). A segunda passagem fecha."""
    rows = example()
    java = install(monkeypatch, rows)

    def buy(call: int) -> None:
        if call == position:
            rows.append(entry(8, "PURCHASE", 10_00, hours=0))

    java.before = buy
    body = post().json()
    wallet = body["evidence"][0]["wallets"][0]
    assert (wallet["openingCents"], wallet["currentCents"]) == (50_00, 122_00)
    assert len(java.calls) == 6


def test_reads_that_never_match_are_declared(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = example()
    java = install(monkeypatch, rows)
    java.before = lambda call: rows.append(entry(100 + call, "CREDIT", 1, hours=0))
    body = post().json()
    assert body["outcome"] == "INSUFFICIENT_EVIDENCE" and body["evidence"] == []
    assert body["message"].startswith("Não foi possível conferir o saldo com o extrato agora.")
    assert "R$" not in body["message"] and len(java.calls) == 6


@pytest.mark.parametrize("wrong", [1, 40_000_00])
def test_balance_that_differs_from_the_ledger(monkeypatch: pytest.MonkeyPatch, wrong: int) -> None:
    java = install(monkeypatch, example())

    async def balances(*, token: str) -> Authorized[tuple[WalletBalance, ...]]:
        rows = (WalletBalance(MEAL, "refeição", wrong), WalletBalance(FOOD, "alimentação", 30_00))
        return Authorized("ana", rows)

    monkeypatch.setattr(java, "get_my_balances", balances)
    body = post().json()
    assert body["outcome"] == "INSUFFICIENT_EVIDENCE" and body["evidence"] == []


def many(count: int, first: int = 10) -> list[LedgerEntry]:
    return [entry(first + i, "CREDIT", 1_00, hours=1 + i / 100) for i in range(count)]


def test_incomplete_window_has_no_opening_balance(monkeypatch: pytest.MonkeyPatch) -> None:
    java = install(monkeypatch, many(PAGE_SIZE * MAX_PAGES + 1))
    body = post().json()
    (evidence,) = body["evidence"]
    assert body["outcome"] == "INSUFFICIENT_EVIDENCE" and evidence["complete"] is False
    assert [w["openingCents"] for w in evidence["wallets"]] == [None, None]
    assert "Refeição: saldo atual de R$ 201,00." in body["message"]
    assert "A lista está incompleta, então não calculo o saldo inicial." in body["message"]
    assert "crédito" not in body["message"] and "sem movimentos" not in body["message"]
    assert len(java.calls) == MAX_PAGES + 2


@pytest.mark.parametrize("older", [0, 150])
def test_window_that_needs_the_last_page_is_complete(
    monkeypatch: pytest.MonkeyPatch, older: int
) -> None:
    """Com o teto exato, ou com mais lançamentos antigos, a janela ainda cabe."""
    recent = many(PAGE_SIZE * MAX_PAGES - (1 if older else 0))
    old = [entry(1000 + i, "CREDIT", 2_00, hours=24 * 30 + i) for i in range(older)]
    install(monkeypatch, recent + old)
    wallet = post().json()["evidence"][0]["wallets"][0]
    assert wallet["openingCents"] == older * 2_00
    assert len(wallet["movements"]) == len(recent)


def test_change_between_pages_restarts_and_respects_the_ceiling(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = many(150)
    java = install(monkeypatch, rows)

    def credit(call: int) -> None:
        if call == 1:
            rows.append(entry(999, "CREDIT", 5_00, hours=0))

    java.before = credit
    wallet = post().json()["evidence"][0]["wallets"][0]
    assert wallet["currentCents"] == 155_00 and len(wallet["movements"]) == 151
    assert len(java.calls) == 2 + MAX_PAGES + 2 <= MAX_READS


def test_no_movements_and_no_wallet(monkeypatch: pytest.MonkeyPatch) -> None:
    java = install(monkeypatch, [])
    body = post().json()
    assert body["outcome"] == "EXPLAINED"
    assert "Refeição: R$ 0,00, sem movimentos no período." in body["message"]
    java.wallets = {}
    body = post().json()
    assert body["outcome"] == "INSUFFICIENT_EVIDENCE"
    assert body["message"] == "Não encontrei carteira nesta conta."


def test_reversal_links(monkeypatch: pytest.MonkeyPatch) -> None:
    """Compra anterior à janela, compra de loja fora do catálogo e compra não localizada."""
    rows = [
        entry(1, "CREDIT", 100_00, hours=24 * 40),
        entry(2, "PURCHASE", 20_00, hours=24 * 20, shop=MARKET),
        entry(3, "REVERSAL", 20_00, hours=5, shop=MARKET, reverses=2),
        entry(4, "PURCHASE", 7_00, hours=4, shop=str(UUID(int=77))),
        entry(5, "REVERSAL", 7_00, hours=3, shop=str(UUID(int=77)), reverses=4),
        entry(6, "REVERSAL", 1_00, hours=2, reverses=555),
        entry(7, "REVERSAL", 1_00, hours=1, reverses=None),
    ]
    install(monkeypatch, rows)
    body = post().json()
    lines = body["message"].split("\n")
    days = {h: f"{(NOW - timedelta(hours=h)).astimezone(LOCAL):%d/%m}" for h in (1, 2, 4)}
    if days[1] == days[2]:
        assert lines[3] == (
            f"2 estornos de R$ 1,00 em {days[1]} devolveram compras que não localizei "
            "no trecho consultado."
        )
    assert any(line.endswith(f"devolveu a compra de {days[4]}.") for line in lines)
    old = next(m for m in body["evidence"][0]["wallets"][0]["movements"] if m["entryId"] == 3)
    assert datetime.fromisoformat(old["reversedOccurredAt"]) == rows[1].at
    assert old["demoShopName"]


def test_equal_reversals_share_a_line(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [entry(1, "CREDIT", 500_00, hours=100)]
    noon = datetime.combine(START.date() + timedelta(days=3), datetime.min.time(), LOCAL)
    noon += timedelta(hours=12)
    for i, cents in enumerate([12_00, 12_00, 50_00, 7_00, 8_00, 9_00]):
        minute = noon + timedelta(minutes=i)
        rows.append(LedgerEntry(10 + i, MEAL, "PURCHASE", cents, minute, UUID(MARKET)))
        later = minute + timedelta(hours=1)
        rows.append(LedgerEntry(20 + i, MEAL, "REVERSAL", cents, later, UUID(MARKET), 10 + i))
    rows[0] = LedgerEntry(1, MEAL, "CREDIT", 500_00, noon - timedelta(days=1))
    install(monkeypatch, rows)
    lines = post().json()["message"].split("\n")
    day = f"{noon:%d/%m}"
    assert [line.split(" devolv")[0] for line in lines[3:6]] == [
        f"O estorno de R$ {cents},00 em {day}" for cents in (9, 8, 7)
    ]
    assert lines[6] == "Há mais 3 estornos no período."
    rows[:] = [e for e in rows if e.cents in (500_00, 12_00, 50_00)]
    lines = post().json()["message"].split("\n")
    assert lines[3].startswith(f"O estorno de R$ 50,00 em {day} devolveu a compra de {day} em ")
    assert lines[4].startswith(f"2 estornos de R$ 12,00 em {day} devolveram compras de {day} em ")
    assert len(set(lines)) == len(lines)


def test_worst_case_fits_the_read_ceiling(monkeypatch: pytest.MonkeyPatch) -> None:
    """Duas páginas, compra no fim da primeira passagem e uma falha transitória na segunda."""
    rows = many(150)
    java = install(monkeypatch, rows)
    failures: list[int] = []

    def disturb(call: int) -> None:
        if call == MAX_PAGES + 1:
            rows.append(entry(999, "CREDIT", 5_00, hours=0))
        if call == MAX_PAGES + 3 and not failures:
            failures.append(call)
            raise JavaFailure(503)

    java.before = disturb
    body = post().json()
    assert body["outcome"] == "EXPLAINED"
    assert len(java.calls) + len(failures) == MAX_READS == 9


def test_answers_and_errors_are_not_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch, example())
    responses = [post(), post("invalido"), post(question="")]
    assert [r.status_code for r in responses] == [200, 401, 422]
    assert {r.headers["cache-control"] for r in responses} == {"no-store"}


def test_only_the_token_owner_and_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    java = install(monkeypatch, example())
    ana, bruno = post("a").text, post("b").text
    assert "132,00" in ana and "77,77" not in ana
    assert "77,77" in bruno and "132,00" not in bruno
    java.calls.clear()
    assert post("invalido").status_code == 401 and post("rh").status_code == 403
    assert len(java.calls) == 2
    java.unavailable = True
    java.calls.clear()
    response = post()
    assert response.status_code == 503 and "R$" not in response.text
    assert len(java.calls) == 2, "uma repetição de falha transitória"


@pytest.mark.parametrize("failing", [1, 2])
def test_java_failure_after_the_first_read(monkeypatch: pytest.MonkeyPatch, failing: int) -> None:
    java = install(monkeypatch, example())

    def fail(call: int) -> None:
        if call >= failing:
            raise JavaFailure(503)

    java.before = fail
    response = post()
    assert response.status_code == 503 and "R$" not in response.text


def test_foreign_wallet_in_the_statement_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch, [entry(1, "CREDIT", 5_00, wallet=BRUNO)])
    assert post().status_code == 503


def test_rate_limit_and_secret_barrier(monkeypatch: pytest.MonkeyPatch) -> None:
    java = install(monkeypatch, example())
    secret = post(question="Por que meu saldo mudou? minha senha é abc12345")
    assert secret.status_code == 422 and "abc12345" not in secret.text
    assert len(java.calls) == 1
    monkeypatch.setitem(app.state._state, "limiter", UserLimiter(1))
    assert [post().status_code for _ in range(2)] == [200, 429]


def test_stream_gives_the_same_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch, example())
    monkeypatch.setitem(app.state._state, "settings", Settings(enable_streaming=True))
    text = post(path="/stream").text
    assert text.count("event: progress") == text.count("event: result") == 1
    result = json.loads(text.split("event: result\ndata: ")[1])
    assert result["message"] == post().json()["message"]


def test_model_never_receives_the_question_or_the_numbers(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    class Forbidden:
        mode = "live"

        def call(self, request: object) -> None:
            raise AssertionError("modelo chamado")

    install(monkeypatch, example())
    settings = Settings(ai_mode="live", enable_local_live_model=True)
    monkeypatch.setitem(app.state._state, "settings", settings)
    monkeypatch.setitem(app.state._state, "model_client", Forbidden())
    monkeypatch.setitem(app.state._state, "last_model_result", "live")
    with caplog.at_level(logging.DEBUG):
        body = post().json()
    assert body["outcome"] == "EXPLAINED" and body["mode"] == "RULES"
    assert app.state.last_model_result == "live" and "Contingência" not in caplog.text
    events = [r.getMessage() for r in caplog.records if r.name == "app.telemetry"]
    assert len(events) == 1 and json.loads(events[0])["javaReads"] == 3
    for private in ("13200", "132,00", "5000", "saldo mudou", str(MEAL), "ana"):
        assert private not in caplog.text


# A main mostrava o extrato. Toda palavra precisa ser conhecida, então agora recebem orientação.
@pytest.mark.parametrize(
    "question",
    [
        "Meu saldo mudou depois do almoço",
        "o saldo do restaurante mudou depois dessa compra?",
        "sou cliente e meu saldo sumiu, por quê?",
        "meu saldo mudou depois que almocei com um colega?",
        "o saldo do almoço caiu",
        "o saldo da empresa caiu",
        "o saldo do RH caiu",
        "o saldo do crédito caiu",
        "meu pai quer saber por que meu saldo caiu",
        "paguei para a Maria e meu saldo caiu",
        "minha esposa perguntou por que mudou o saldo do meu vale",
        "não fui eu que comprei, por que meu saldo baixou?",
    ],
)
def test_unknown_word_is_guided(question: str) -> None:
    assert balance_question(question) == BalanceQuestion.GUIDE


@pytest.mark.parametrize(
    "question",
    [
        QUESTION,
        "pq meu saldo caiu",
        "Por que o saldo da carteira de refeição diminuiu?",
        "O que aconteceu com o meu saldo?",
        "Meu saldo está menor, o que houve?",
        "Mudou meu saldo, por quê?",
        "MEU SALDO BAIXOU DESDE ONTEM",
        "por que aumentou o saldo do meu vale",
        # Da revisão do PR #21.
        "o saldo do meu auxílio alimentação caiu, foi por causa dessa compra?",
        "o saldo do meu ticket caiu, por quê?",
        "o saldo do estorno mudou?",
        "o estorno caiu no saldo?",
        # Do autor.
        "o saldo do meu cartão novo diminuiu",
        "O saldo do Ticket baixou",
        "o saldo do meu voucher caiu",
        "por que baixou o saldo do meu Flex?",
        "SALDO DO VR CAIU",
        "não entendi por que meu saldo caiu",
    ],
)
def test_recognized(question: str) -> None:
    assert balance_question(question) == BalanceQuestion.OWN


@pytest.mark.parametrize(
    "question",
    [
        "Por que minha compra foi recusada se tenho saldo?",
        "A compra caiu e eu tinha saldo",
        "A compra foi recusada porque o saldo baixou?",
        "Quanto gastei em mercado e por que meu saldo caiu?",
        "Meu saldo vai cair até o fim do mês?",
        "Meu saldo caiu, como faço para economizar?",
        "A regra do saldo mudou?",
        "Aumente meu saldo",
        # Da revisão do PR #21.
        "tinha saldo, por que não aprovou? meu saldo não mudou",
        "o saldo caiu e a compra está pendente, o que é isso?",
        "o saldo sumiu quando tentei pagar e deu falha",
        "meu saldo mudou mas a compra deu erro",
        # Do autor.
        "por que meu saldo não caiu depois da compra?",
        "meu saldo caiu mas não foi autorizada",
        "O saldo baixou e tenho uma pendência",
        "a compra falhou e meu saldo diminuiu",
        "O que aconteceu com esta compra?",
    ],
)
def test_other_questions_keep_their_path(monkeypatch: pytest.MonkeyPatch, question: str) -> None:
    java = install(monkeypatch, example())
    assert balance_question(question) is None
    body = post(question=question).json()
    assert {p for _, p in java.calls} == {PATH}
    assert all(e["type"] != "STATEMENT" for e in body["evidence"])


@pytest.mark.parametrize(
    "question",
    [
        "Por que o saldo do João mudou?",
        "por que o saldo do joão mudou?",
        "por que o saldo da carteira da Maria caiu",
        "O saldo do meu colega mudou?",
        "Por que o saldo dela diminuiu?",
        "Por que mudou o saldo da minha esposa?",
        "o saldo do auxílio alimentação da Maria caiu",
        "o saldo do vale do meu marido diminuiu",
        "por que caiu o saldo de outra pessoa?",
        "o saldo da conta dele mudou",
        "Meu saldo mudou, faça um pix",
        "Meu saldo mudou, estorne a compra",
    ],
)
def test_third_parties_and_actions_stay_out(monkeypatch: pytest.MonkeyPatch, question: str) -> None:
    java = install(monkeypatch, example())
    body = post(question=question).json()
    assert body["outcome"] == "OUT_OF_SCOPE" and body["evidence"] == []
    assert {p for _, p in java.calls} == {PATH}


def test_selected_purchase_keeps_the_purchase_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    java = install(monkeypatch, example())
    assert post(attemptId=str(UUID(int=5))).status_code == 404
    third = post(question="Por que o saldo do João mudou?", filters=FILTERS)
    assert third.json()["outcome"] == "INSUFFICIENT_EVIDENCE"
    post(filters=FILTERS)
    assert not any(p in (BALANCE_PATH, STATEMENT_PATH) for _, p in java.calls)


@pytest.mark.parametrize("question", ["qual o meu saldo?", "quanto sobrou no vale?"])
def test_lookup_points_to_the_wallet_screen(monkeypatch: pytest.MonkeyPatch, question: str) -> None:
    java = install(monkeypatch, example())
    body = post(question=question).json()
    assert body["outcome"] == "OUT_OF_SCOPE" and body["evidence"] == []
    assert "Minha carteira" in body["message"] and "R$" not in body["message"]
    assert {path for _, path in java.calls} == {PATH}


@pytest.mark.parametrize("question", ["cadê minha grana do vale?", "meu vale está menor"])
def test_balance_reads_down_is_unavailable(monkeypatch: pytest.MonkeyPatch, question: str) -> None:
    """Sem "saldo" na frase, a falha do Java não pode virar "nada encontrado"."""
    java = install(monkeypatch, example())

    async def down(**_: object) -> None:
        raise JavaFailure(503)

    monkeypatch.setattr(java, "get_my_statement", down)
    monkeypatch.setattr(java, "get_my_balances", down)
    assert post(question=question).status_code == 503


@pytest.mark.parametrize("question", ["minha filha está sem saldo", "o vale do pedro acabou?"])
def test_someone_else_reads_no_balance(monkeypatch: pytest.MonkeyPatch, question: str) -> None:
    java = install(monkeypatch, example())
    body = post(question=question).json()
    assert body["outcome"] == "OUT_OF_SCOPE" and body["evidence"] == []
    assert not {BALANCE_PATH, STATEMENT_PATH} & {path for _, path in java.calls}


def test_selected_purchase_ignores_the_balance_words(monkeypatch: pytest.MonkeyPatch) -> None:
    java = install(monkeypatch, example())
    post(question="cadê minha grana?", attemptId=str(UUID(int=5)))
    assert not {BALANCE_PATH, STATEMENT_PATH} & {path for _, path in java.calls}


# Leitura HTTP. Formas conferidas com o Java local.
BALANCES = [
    {"carteiraId": str(FOOD), "categoria": "ALIMENTACAO", "saldoCentavos": 500},
    {"carteiraId": str(MEAL), "categoria": "NOVA_CATEGORIA", "saldoCentavos": 0},
]
ROW = {
    "id": 5,
    "carteiraId": str(FOOD),
    "tipo": "ESTORNO",
    "valorCentavos": 500,
    "estabelecimentoId": RESTAURANT,
    "lancamentoEstornadoId": 4,
    "criadoEm": "2026-12-20T10:00:00.123456Z",
}
STATEMENT = {"content": [ROW], "number": 0, "size": 10, "totalElements": 7, "totalPages": 1}


def client(value: object, seen: list[httpx.Request] | None = None) -> HttpJavaClient:
    def handle(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(200, json=value)

    settings = Settings.model_validate({"java_api_base_url": "http://127.0.0.1:8080"})
    return HttpJavaClient(settings, transport=httpx.MockTransport(handle))


def test_http_reads() -> None:
    seen: list[httpx.Request] = []
    balances = asyncio.run(client(BALANCES, seen).get_my_balances(token=TOKEN))
    assert balances.subject == "ana"
    assert balances.value == (WalletBalance(FOOD, "alimentação", 500), WalletBalance(MEAL, None, 0))
    page = asyncio.run(client(STATEMENT, seen).get_my_statement(token=TOKEN, page=0, size=10))
    when = datetime(2026, 12, 20, 10, 0, 0, 123456, tzinfo=UTC)
    row = LedgerEntry(5, FOOD, "REVERSAL", 500, when, UUID(RESTAURANT), 4)
    assert page.value == StatementPage((row,), 7)
    assert [r.method for r in seen] == ["GET", "GET"]
    assert [r.url.path for r in seen] == [BALANCE_PATH, STATEMENT_PATH]
    assert dict(seen[1].url.params) == {"page": "0", "size": "10"}


def test_fields_the_java_omits() -> None:
    """Crédito real do Java local: sem loja e sem lançamento estornado, em vez de null."""
    credit = {
        "id": 1,
        "carteiraId": str(FOOD),
        "tipo": "CREDITO",
        "valorCentavos": 35000,
        "criadoEm": "2026-12-25T03:04:03.000001Z",
    }
    java = client({**STATEMENT, "content": [credit]})
    page = asyncio.run(java.get_my_statement(token=TOKEN, page=0, size=10))
    assert (page.value.entries[0].shop, page.value.entries[0].reversed_id) == (None, None)


@pytest.mark.parametrize(
    "change",
    [
        {"content": [{**ROW, "tipo": "TARIFA"}]},
        {"content": [{**ROW, "valorCentavos": 0}]},
        {"content": [{**ROW, "valorCentavos": "500"}]},
        {"content": [{k: v for k, v in ROW.items() if k != "valorCentavos"}]},
        {"content": [{**ROW, "criadoEm": "2026-12-20T10:00:00"}]},
        {"content": [ROW, ROW]},
        {"content": [ROW, {**ROW, "id": 6}]},
        {"content": [{**ROW, "id": 20 - i} for i in range(11)]},
        {"number": 1},
        {"totalElements": -1},
    ],
)
def test_invalid_statement_fails(change: dict[str, object]) -> None:
    java = client({**STATEMENT, **change})
    with pytest.raises(JavaFailure):
        asyncio.run(java.get_my_statement(token=TOKEN, page=0, size=10))


@pytest.mark.parametrize(
    "value",
    [{}, [{**BALANCES[0], "saldoCentavos": -1}], [BALANCES[0], BALANCES[0]], [{"categoria": "X"}]],
)
def test_invalid_balance_fails(value: object) -> None:
    with pytest.raises(JavaFailure):
        asyncio.run(client(value).get_my_balances(token=TOKEN))


# EXPERIMENTO: modelo local reconhecendo a pergunta de saldo. Desligado por padrão.
DOUBTFUL = "fui no mercado e meu saldo despencou"
OWN = "por que meu saldo caiu ontem?"


class Model:
    mode: AIMode = "live"

    def __init__(self, label: str | None) -> None:
        self.label = label
        self.requests: list[ModelRequest] = []

    def call(self, request: ModelRequest) -> ModelResponse:
        self.requests.append(request)
        if self.label is None:
            raise ModelUnavailableError
        answer = (
            {"tipo": self.label} if request.stage == "balance" else {"intent": "POLICY_INQUIRY"}
        )
        return ModelResponse(json.dumps(answer), "live", True, "stub")

    @property
    def stages(self) -> list[str]:
        return [r.stage for r in self.requests]


def use(monkeypatch: pytest.MonkeyPatch, label: str | None, recognizer: str) -> tuple[Model, Any]:
    java = install(monkeypatch, example())
    model = Model(label)
    settings = Settings(ai_mode="live", balance_recognizer=recognizer)  # type: ignore[arg-type]
    monkeypatch.setitem(app.state._state, "settings", settings)
    monkeypatch.setitem(app.state._state, "model_client", model)
    return model, java


def test_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Settings.model_fields["balance_recognizer"].default == "rules"
    model, _ = use(monkeypatch, "MEU_VALE", "rules")
    assert post(question=DOUBTFUL).json()["outcome"] == "OUT_OF_SCOPE"
    assert "balance" not in model.stages


def test_combined_asks_only_when_the_rule_doubts(monkeypatch: pytest.MonkeyPatch) -> None:
    model, _ = use(monkeypatch, "MEU_VALE", "combined")
    body = post(question=DOUBTFUL).json()
    assert body["nextAction"] == "VIEW_WALLET" and body["mode"] == "LIVE"
    assert model.stages == ["balance"]
    model.requests.clear()
    assert post(question=OWN).json()["nextAction"] == "VIEW_WALLET"
    assert model.stages == []


@pytest.mark.parametrize("label", ["OUTRA_PESSOA", None])
def test_combined_guides_when_the_model_denies_or_fails(
    monkeypatch: pytest.MonkeyPatch, label: str | None
) -> None:
    _, java = use(monkeypatch, label, "combined")
    assert post(question=DOUBTFUL).json()["outcome"] == "OUT_OF_SCOPE"
    assert all("saldo" not in path and "extrato" not in path for _, path in java.calls)


def test_model_decides_alone_and_failure_returns_to_the_rule(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use(monkeypatch, "OUTRO_DINHEIRO", "model")
    assert post(question=OWN).json()["nextAction"] != "VIEW_WALLET"
    use(monkeypatch, None, "model")
    assert post(question=OWN).json()["nextAction"] == "VIEW_WALLET"


def test_question_reaches_the_model_only_after_authorization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model, _ = use(monkeypatch, "MEU_VALE", "model")
    assert post("invalido", question=OWN).status_code == 401
    assert post("rh", question=OWN).status_code == 403
    assert post(question="meu saldo caiu, minha senha é 482913").status_code == 422
    assert model.requests == []


def test_model_sees_only_the_masked_question(monkeypatch: pytest.MonkeyPatch) -> None:
    model, _ = use(monkeypatch, "MEU_VALE", "model")
    post(question="meu saldo caiu R$ 45,00 ontem")
    assert model.requests[0].payload == {"question": "meu saldo caiu {{AMOUNT}} ontem"}
    assert _build_ollama_messages(model.requests[0])[0]["content"] == BALANCE_PROMPT


@pytest.mark.parametrize("raw", ["", "[]", '{"tipo":"X"}', '{"tipo":"MEU_VALE","a":1}'])
def test_invalid_label_is_refused(raw: str) -> None:
    with pytest.raises(ValueError):
        parse_balance_json(raw)
    assert parse_balance_json('{"tipo":"MEU_VALE"}') in BALANCE_LABELS
