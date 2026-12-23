"""O leitor do Java tolera só o que é novo; valor, estado, identidade e isolamento são estritos.

Os payloads partem dos exemplos sintéticos do contrato. `evals.reader_mutation_check` afrouxa o
código de propósito e exige que esta suíte reprove cada mutação.
"""

import asyncio
import copy
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest
import yaml

from app.config import Settings
from app.diagnosis import _financial_section
from app.domain.limits import JavaFailure
from app.domain.models import Action, Outcome, Status
from app.domain.rules import explain
from app.integrations.java import PATH, Authorized, Page
from app.integrations.java_http import HttpJavaClient
from app.main import app

SPEC = yaml.safe_load(Path("contracts/java-attempts.openapi.yaml").read_text())
TOKEN = "fake.eyJ1aWQiOiJhbmEifQ.signature"  # uid = ana
START = datetime(2026, 12, 15, tzinfo=UTC)
NEW_REASON = "NOVO_MOTIVO"
NEW_CATEGORY = "NOVA_CATEGORIA"
type Payload = dict[str, Any]
type Change = Callable[[Payload], object]


def example(path: str, name: str) -> Payload:
    content = SPEC["paths"][path]["get"]["responses"]["200"]["content"]
    value: Payload = content["application/json"]["examples"][name]["value"]
    return copy.deepcopy(value)


def detail(name: str = "recusaCategoria") -> Payload:
    return example(PATH + "/{attemptId}", name)


def listing() -> Payload:
    examples = SPEC["paths"][PATH]["get"]["responses"]["200"]["content"]["application/json"]
    name = next(k for k, v in examples["examples"].items() if len(v["value"]["items"]) == 3)
    return example(PATH, name)


def client(value: Payload) -> HttpJavaClient:
    return HttpJavaClient(
        Settings.model_validate({"java_api_base_url": "http://127.0.0.1:8080"}),
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=value)),
    )


def read(value: Payload, key: str | None = None) -> Any:
    attempt_id = UUID(key or value["attemptId"])
    return asyncio.run(client(value).get_my_attempt(token=TOKEN, attempt_id=attempt_id))


def read_page(value: Payload, limit: int = 5) -> Authorized[Page]:
    return asyncio.run(
        client(value).list_my_attempts(
            token=TOKEN, start=START, end=START + timedelta(days=1), cursor=None, limit=limit
        )
    )


def set_reason(value: Payload, reason: object) -> None:
    value["reasonCode"] = value["events"][-1]["reasonCode"] = reason


def assert_nothing_affirmed(value: Payload) -> None:
    answer = explain(read(value).value, "r")
    assert answer.outcome == Outcome.INSUFFICIENT_EVIDENCE
    assert answer.status is None and not answer.evidence and "R$" not in answer.message


def ask(
    monkeypatch: pytest.MonkeyPatch, value: Payload, body: Payload
) -> tuple[httpx.Response, Payload]:
    monkeypatch.setitem(app.state._state, "java", client(value))

    async def run() -> httpx.Response:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as http:
            return await http.post(
                "/v1/diagnoses", headers={"Authorization": "Bearer " + TOKEN}, json=body
            )

    response = asyncio.run(run())
    return response, response.json()


# --- O que passa a ser tolerado ---


def test_unknown_fields_are_ignored_everywhere() -> None:
    plain, extended = detail(), detail()
    extended["novoCampo"] = {"interno": [1]}
    extended["events"][0]["novoCampo"] = "x"
    assert read(extended) == read(plain)

    page, extended_page = listing(), listing()
    extended_page["novoCampo"] = 1
    extended_page["items"][0]["novoCampo"] = "x"
    assert read_page(extended_page) == read_page(page)


def test_unknown_reason_keeps_the_decline_without_explaining() -> None:
    value = detail()
    set_reason(value, NEW_REASON)
    decision = read(value).value
    assert decision.reason_code is None and decision.reason_unrecognized
    answer = explain(decision, "r")
    assert (answer.outcome, answer.status) == (Outcome.STATUS_ONLY, Status.DECLINED)
    assert answer.next_action == Action.NONE and answer.reason_code is None
    assert answer.message.endswith("foi recusada. Não foi possível confirmar o motivo.")
    assert NEW_REASON not in answer.model_dump_json()


@pytest.mark.parametrize("name", ["estornada", "expiradaProjetada"])
def test_unknown_reason_outside_a_decline_affirms_nothing(name: str) -> None:
    value = detail(name)
    if name == "expiradaProjetada":
        # Expiração gravada: a projetada continua exigindo o motivo exato.
        value["statusSource"] = "RECORDED"
        value["events"][-1].update(status="EXPIRED", type="EXPIRED")
    set_reason(value, NEW_REASON)
    assert_nothing_affirmed(value)


def test_unknown_confirmation_reason_affirms_nothing() -> None:
    value = detail("pendenteSemSaldoNaConfirmacao")
    value["events"][-1]["reasonCode"] = NEW_REASON
    assert_nothing_affirmed(value)


@pytest.mark.parametrize("status", ["APPROVED", "PENDING_CONFIRMATION", "EXHAUSTED"])
def test_unknown_reason_on_the_deciding_event(status: str) -> None:
    value = detail()
    set_reason(value, NEW_REASON)
    value["status"] = value["events"][-1]["status"] = status
    assert_nothing_affirmed(value)


@pytest.mark.parametrize("field", ["walletCategory", "acceptedCategory"])
def test_unknown_category_is_not_named_nor_explained(field: str) -> None:
    value = detail()
    value[field] = NEW_CATEGORY
    answer = explain(read(value).value, "r")
    assert answer.outcome == Outcome.STATUS_ONLY and answer.reason_code == "CATEGORY_MISMATCH"
    decision_evidence = answer.evidence[0]
    assert decision_evidence.type == "DECISION" and field not in decision_evidence.fields
    assert NEW_CATEGORY not in answer.model_dump_json()
    assert _financial_section(answer) is None
    assert _financial_section(explain(read(detail()).value, "r")) == "2.1"


def test_unknown_category_does_not_hide_an_unrelated_reason() -> None:
    value = detail("recusaSaldo")
    before = explain(read(value).value, "r")
    value["walletCategory"] = value["acceptedCategory"] = NEW_CATEGORY
    assert explain(read(value).value, "r") == before
    assert before.outcome == Outcome.EXPLAINED


def test_one_new_item_does_not_take_the_page_down(caplog: pytest.LogCaptureFixture) -> None:
    value = listing()
    expected = read_page(value)
    value["items"][0]["reasonCode"] = NEW_REASON
    value["items"][1]["walletCategory"] = NEW_CATEGORY
    with caplog.at_level(logging.WARNING):
        assert read_page(value) == expected
    assert "2 tentativa(s)" in caplog.text
    assert not any(s in caplog.text for s in (NEW_REASON, NEW_CATEGORY, TOKEN))


def test_new_reason_only_in_the_confirmation_event_warns(
    caplog: pytest.LogCaptureFixture,
) -> None:
    value = detail("pendenteSemSaldoNaConfirmacao")
    value["events"][-1]["reasonCode"] = NEW_REASON
    with caplog.at_level(logging.WARNING):
        read(value)
    assert "1 tentativa(s)" in caplog.text and NEW_REASON not in caplog.text


def test_known_payload_does_not_warn(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        read_page(listing())
        read(detail())
    assert not caplog.records


def test_http_answer_for_new_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    value = detail()
    set_reason(value, NEW_REASON)
    response, body = ask(
        monkeypatch, value, {"question": "Por quê?", "attemptId": value["attemptId"]}
    )
    assert response.status_code == 200 and body["outcome"] == "STATUS_ONLY"
    assert body["status"] == "DECLINED" and body["reasonCode"] is None
    assert NEW_REASON not in response.text


# --- O que continua estrito ---

ITEM_FAULTS: dict[str, Change] = {
    "valor zero": lambda v: v.update(amountCents=0),
    "valor negativo": lambda v: v.update(amountCents=-8200),
    "valor decimal": lambda v: v.update(amountCents=8200.0),
    "valor em texto": lambda v: v.update(amountCents="8200"),
    "valor nulo": lambda v: v.update(amountCents=None),
    "valor ausente": lambda v: v.pop("amountCents"),
    "moeda nova": lambda v: v.update(currency="USD"),
    "moeda ausente": lambda v: v.pop("currency"),
    "estado novo": lambda v: v.update(status="NOVO_ESTADO"),
    "estado ausente": lambda v: v.pop("status"),
    "id inválido": lambda v: v.update(attemptId="1"),
    "id ausente": lambda v: v.pop("attemptId"),
    "loja ausente": lambda v: v.pop("merchantId"),
    "data sem fuso": lambda v: v.update(occurredAt="2026-12-15T12:00:00"),
    "motivo ausente": lambda v: v.pop("reasonCode"),
    "motivo não textual": lambda v: v.update(reasonCode=7),
    "motivo em texto livre": lambda v: v.update(reasonCode="saldo insuficiente"),
    "motivo longo": lambda v: v.update(reasonCode="A" * 65),
    "motivo de evento no resumo": lambda v: v.update(reasonCode="CONFIRMATION_CODE_INVALID"),
    "categoria ausente": lambda v: v.pop("walletCategory"),
    "categoria nula": lambda v: v.update(acceptedCategory=None),
    "categoria em texto livre": lambda v: v.update(walletCategory="vale novo"),
    "loja inválida": lambda v: v.update(merchantId="loja"),
    "versão em texto": lambda v: v.update(version="1"),
    "versão zero": lambda v: v.update(version=0),
}


@pytest.mark.parametrize("fault", ITEM_FAULTS)
def test_strict_item(fault: str) -> None:
    page = listing()
    ITEM_FAULTS[fault](page["items"][0])
    with pytest.raises(JavaFailure):
        read_page(page)

    value = detail()
    key = value["attemptId"]
    ITEM_FAULTS[fault](value)
    with pytest.raises(JavaFailure):
        read(value, key)


def test_pending_with_known_reason_is_still_invalid() -> None:
    page = listing()
    pending = next(i for i in page["items"] if i["status"] == "PENDING_CONFIRMATION")
    pending["reasonCode"] = "INSUFFICIENT_FUNDS"
    with pytest.raises(JavaFailure):
        read_page(page)


DETAIL_FAULTS: dict[str, tuple[str, Change]] = {
    "estado diverge do evento": (
        "recusaCategoria",
        lambda v: v.update(status="APPROVED"),
    ),
    "motivo diverge do evento": (
        "recusaCategoria",
        lambda v: v.update(reasonCode="PENDING_LIMIT_REACHED"),
    ),
    "motivo novo só no resumo": ("recusaCategoria", lambda v: v.update(reasonCode=NEW_REASON)),
    "motivo novo só no evento": (
        "recusaCategoria",
        lambda v: v["events"][-1].update(reasonCode=NEW_REASON),
    ),
    "motivos novos diferentes": (
        "recusaCategoria",
        lambda v: (
            v.update(reasonCode=NEW_REASON),
            v["events"][-1].update(reasonCode=NEW_REASON + "_B"),
        ),
    ),
    "evento de tipo novo": ("recusaCategoria", lambda v: v["events"][-1].update(type="NOVO_TIPO")),
    "evento de estado novo": (
        "recusaCategoria",
        lambda v: v["events"][-1].update(status="NOVO_ESTADO"),
    ),
    "sem eventos": ("recusaCategoria", lambda v: v.update(events=[])),
    "contagem de eventos": ("recusaCategoria", lambda v: v.update(version=2)),
    "sequência de eventos": ("recusaCategoria", lambda v: v["events"][0].update(sequence=2)),
    "saldo negativo": ("recusaSaldo", lambda v: v.update(availableCentsAtDecision=-1)),
    "saldo em texto": ("recusaSaldo", lambda v: v.update(availableCentsAtDecision="2400")),
    "saldo ausente": ("recusaSaldo", lambda v: v.pop("availableCentsAtDecision")),
    "saldo com motivo novo": ("recusaSaldo", lambda v: set_reason(v, NEW_REASON)),
    "saldo com outro motivo": ("recusaSaldo", lambda v: set_reason(v, "CATEGORY_MISMATCH")),
    "saldo fora da decisão": (
        "recusaSaldo",
        lambda v: v["events"][-1].update(type="PENDING_CREATED"),
    ),
    "sequência em texto": ("recusaCategoria", lambda v: v["events"][0].update(sequence="1")),
    "evento sem fuso": (
        "recusaCategoria",
        lambda v: v["events"][0].update(occurredAt="2026-12-15T12:00:00"),
    ),
    "registro do evento sem fuso": (
        "recusaCategoria",
        lambda v: v["events"][0].update(recordedAt="2026-12-15T12:00:00"),
    ),
    "id de evento inválido": ("recusaCategoria", lambda v: v["events"][0].update(eventId="1")),
    "leitura sem fuso": ("recusaCategoria", lambda v: v.update(asOf="2026-12-15T12:00:00")),
    "projeção de outro estado": ("expiradaProjetada", lambda v: v.update(status="DECLINED")),
    "projeção sobre evento não pendente": (
        "expiradaProjetada",
        lambda v: v["events"][-1].update(status="APPROVED"),
    ),
    "projeção antes do prazo": (
        "expiradaProjetada",
        lambda v: v.update(pendingExpiresAt="2099-01-01T00:00:00Z"),
    ),
    "confirmação com estado novo": (
        "pendenteSemSaldoNaConfirmacao",
        lambda v: v["events"][-1].update(status="NOVO_ESTADO"),
    ),
    "origem nova": ("recusaCategoria", lambda v: v.update(statusSource="NOVA_ORIGEM")),
    "projeção com motivo novo": ("expiradaProjetada", lambda v: v.update(reasonCode=NEW_REASON)),
    "projeção sem prazo": ("expiradaProjetada", lambda v: v.update(pendingExpiresAt=None)),
    "confirmação com motivo trocado": (
        "pendenteSemSaldoNaConfirmacao",
        lambda v: v["events"][-1].update(reasonCode="CATEGORY_MISMATCH"),
    ),
    "confirmação sem motivo": (
        "pendenteSemSaldoNaConfirmacao",
        lambda v: v["events"][-1].update(reasonCode=None),
    ),
}


@pytest.mark.parametrize("fault", DETAIL_FAULTS)
def test_strict_detail(fault: str) -> None:
    name, change = DETAIL_FAULTS[fault]
    value = detail(name)
    read(value)  # o exemplo original é válido, então a falha vem só da mudança
    change(value)
    with pytest.raises(JavaFailure):
        read(value)


def test_identity_comes_from_the_request_and_the_token() -> None:
    value = detail()
    # Campos novos que imitam identidade não podem trocar o titular.
    value |= {"uid": "bruno", "subject": "bruno", "titularId": "bruno"}
    page = listing() | {"uid": "bruno", "subject": "bruno"}
    assert read(value).subject == read_page(page).subject == "ana"
    with pytest.raises(JavaFailure):
        read(value, str(UUID(int=1)))


def test_new_reason_does_not_relax_identity() -> None:
    value = detail()
    set_reason(value, NEW_REASON)
    with pytest.raises(JavaFailure):
        read(value, str(UUID(int=1)))


@pytest.mark.parametrize(
    ("field", "value"),
    [("asOf", "2026-12-15T12:00:00"), ("nextCursor", ""), ("nextCursor", "x" * 201)],
)
def test_strict_page(field: str, value: str) -> None:
    with pytest.raises(JavaFailure):
        read_page(listing() | {field: value})


def test_page_never_exceeds_the_requested_limit() -> None:
    with pytest.raises(JavaFailure):
        read_page(listing(), limit=2)


def test_similar_name_does_not_replace_a_known_field() -> None:
    value = detail()
    value["amount_cents"] = value.pop("amountCents")
    with pytest.raises(JavaFailure):
        read(value)


def test_strict_failure_stays_generic_over_http(monkeypatch: pytest.MonkeyPatch) -> None:
    value = detail()
    value["currency"] = "USD"
    response, body = ask(
        monkeypatch, value, {"question": "Por quê?", "attemptId": value["attemptId"]}
    )
    assert response.status_code == 503 and body["code"] == 503
    assert "USD" not in response.text and "DECLINED" not in response.text
