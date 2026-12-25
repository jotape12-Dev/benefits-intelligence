"""Cenários sintéticos por HTTP local. Não importar no serviço de diagnóstico."""

import fcntl
import hashlib
import json
import os
import re
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
from dotenv import dotenv_values

from app.domain.input import LOCAL
from app.domain.models import DiagnosisResponse
from app.integrations.java import PATH

MEAL = "10000000-0000-0000-0000-000000000001"
FOOD = "10000000-0000-0000-0000-000000000002"
LOCAL_DIR = Path(".local")


class ScenarioError(RuntimeError):
    pass


def require(ok: bool, message: str) -> None:
    if not ok:
        raise ScenarioError(message)


def origin(binding: str) -> str:
    match = re.fullmatch(r"127\.0\.0\.1:(\d{1,5})", binding)
    if not match or not 1 <= int(match[1]) <= 65535:
        raise ScenarioError("Porta local do projeto Compose ausente ou inválida.")
    return "http://" + binding


def validate_environment(java: str, api: str) -> None:
    env = {**dotenv_values(".env"), **os.environ}
    for name, allowed in {
        "JAVA_API_BASE_URL": {java, "http://beneficios-api:8080"},
        "BASE_URL": {java},
        "JAVA_BASE_URL": {java},
        "API_BASE_URL": {api},
    }.items():
        if name in env and env[name] not in allowed:
            raise ScenarioError("Destino recusado. Use somente a stack local deste checkout.")
    require(env.get("APP_ENV", "local") == "local", "Seed limitado ao ambiente local.")


class LocalJava:
    def __init__(self, client: httpx.Client) -> None:
        self.client = client

    def call(
        self,
        path: str,
        token: str = "",
        *,
        payload: dict[str, object] | None = None,
        key: str = "",
        expected: int = 200,
    ) -> Any:
        headers = {"Authorization": "Bearer " + token} if token else {}
        if key:
            headers["Idempotency-Key"] = key
        response = self.client.request(
            "GET" if payload is None else "POST", path, headers=headers, json=payload
        )
        require(
            response.status_code == expected,
            f"Java retornou HTTP {response.status_code}, esperado {expected}.",
        )
        return response.json() if expected < 400 else None

    def login(self, profile: str) -> str:
        token = self.call(
            "/auth/login",
            payload={"username": profile + "@example.invalid", "password": "password"},
        )["accessToken"]
        require(isinstance(token, str) and bool(token), "Login local sem access token.")
        return str(token)

    def financial(self, user: str) -> tuple[dict[str, int], list[dict[str, Any]]]:
        balances = {
            item["carteiraId"]: item["saldoCentavos"]
            for item in self.call("/carteiras/me/saldo", user)
        }
        entries = []
        page = 0
        while True:
            data = self.call(f"/carteiras/me/extrato?page={page}&size=100", user)
            entries.extend(data["content"])
            page += 1
            if page >= data["totalPages"]:
                require(len(entries) == data["totalElements"], "Extrato incompleto.")
                return balances, entries

    def attempts(self, user: str) -> list[dict[str, Any]]:
        if PATH not in self.call("/v3/api-docs")["paths"]:
            raise ScenarioError(
                "M1 indisponível: GET /carteiras/me/tentativas ausente. "
                "Diagnósticos A–G e contagem de tentativas não verificados."
            )
        rows = []
        cursor = None
        seen: set[str] = set()
        while True:
            params = {"limit": "50"}
            if cursor:
                params["cursor"] = cursor
            data = self.call(PATH + "?" + str(httpx.QueryParams(params)), user)
            rows.extend(data["items"])
            cursor = data.get("nextCursor")
            if not cursor:
                return rows
            require(cursor not in seen, "Cursor repetido.")
            seen.add(cursor)


def fingerprint(snapshot: object) -> str:
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()


def seed(java: LocalJava, user: str, stamp: Path) -> None:
    before = java.financial(user)
    if before[1]:
        require(
            stamp.is_file() and stamp.read_text() == fingerprint(before),
            "Estado parcial ou diferente. Use um JAVA_DATASET novo e make up.",
        )
        print("Seed financeiro já aplicado. Extrato e saldos conferidos, nenhuma nova compra.")
        return
    require(before[0] == {MEAL: 0, FOOD: 0}, "Carteiras iniciais inesperadas.")
    rh = java.login("rh.demo")
    merchant = java.login("estabelecimento.demo")

    def credit(case: str, wallet: str, amount: int) -> None:
        java.call(
            f"/carteiras/{wallet}/creditos",
            rh,
            payload={"valorCentavos": amount},
            key="local-rules-credito-" + case,
            expected=201,
        )

    def buy(case: str, wallet: str, amount: int, expected: int) -> Any:
        return java.call(
            "/compras",
            merchant,
            payload={"carteiraId": wallet, "valorCentavos": amount},
            key="local-rules-" + case,
            expected=expected,
        )

    credit("A", FOOD, 35000)
    buy("A", FOOD, 8200, 422)
    credit("B", MEAL, 2400)
    buy("B", MEAL, 8200, 422)
    credit("B2", MEAL, 10000)
    after_b = java.financial(user)
    require(
        after_b[0] == {FOOD: 35000, MEAL: 12400} and len(after_b[1]) == 3,
        "As recusas ou os créditos alteraram o saldo de forma inesperada.",
    )
    print("A/B créditos 201, compras 422/422, sem débito. Crédito posterior 201.")
    credit("C", MEAL, 50000)
    prior = java.financial(user)
    pending = buy("C", MEAL, 20000, 202)
    require(java.financial(user) == prior, "Pendência gerou débito.")
    require(buy("C", MEAL, 20000, 202) == pending, "Replay 202 divergente.")
    pid = UUID(pending["compraPendenteId"])
    # Exclusivo do seed financeiro, nunca usado por JavaClient nem pelo diagnóstico.
    confirmations = java.call("/carteiras/me/confirmacoes", user)
    (match,) = [c for c in confirmations if c["compraPendenteId"] == str(pid)]
    java.call(
        f"/compras/{pid}/confirmar", merchant, payload={"codigo": match["codigo"]}, expected=201
    )
    require(java.financial(user)[0][MEAL] == 42400, "Débito da confirmação divergente.")
    print("C/D pendência e replay 202/202 sem débito, confirmação 201 com um débito.")
    receipt = buy("E", MEAL, 5000, 201)
    java.call(
        f"/compras/{int(receipt['lancamentoId'])}/estorno", merchant, payload={}, expected=201
    )
    require(java.financial(user)[0][MEAL] == 42400, "Estorno divergente.")
    buy("F1", FOOD, 8100, 422)
    buy("F2", MEAL, 8100, 201)
    print("E compra e estorno 201/201. F duas tentativas 422/201. G sem compra correspondente.")
    # L: descarte da primeira resposta pelo consumidor e reenvio da mesma chave.
    baseline = java.financial(user)
    first = buy("L", MEAL, 8200, 201)
    after = java.financial(user)
    require(buy("L", MEAL, 8200, 201) == first, "Replay 201 divergente.")
    buy("L", MEAL, 9000, 409)
    require(
        java.financial(user) == after
        and len(after[1]) == len(baseline[1]) + 1
        and after[0][MEAL] == baseline[0][MEAL] - 8200,
        "Replay ou conflito alterou o extrato.",
    )
    print("L compra 201, replay 201 idêntico, conflito 409, um único débito.")
    buy("C-open", MEAL, 20000, 202)
    require(java.financial(user) == after, "Nova pendência gerou débito.")
    stamp.write_text(fingerprint(after))
    print("C nova pendência 202 para a demo. Seed financeiro concluído.")


def cases(rows: list[dict[str, Any]]) -> dict[str, dict[str, object]]:
    def find(status: str, amount: int, reason: str | None = None) -> dict[str, Any]:
        matches = [
            r
            for r in rows
            if r["status"] == status
            and r["amountCents"] == amount
            and r.get("reasonCode") == reason
        ]
        require(
            len(matches) == 1, "Projeção incorreta ou pendência vencida. Use novo JAVA_DATASET."
        )
        return matches[0]

    require(
        len(rows) == 8 and len({r["attemptId"] for r in rows}) == 8,
        "Contagem de tentativas divergente. Verifique a base e o replay.",
    )
    records = {
        "A": find("DECLINED", 8200, "CATEGORY_MISMATCH"),
        "B": find("DECLINED", 8200, "INSUFFICIENT_FUNDS"),
        "C": find("PENDING_CONFIRMATION", 20000),
        "D": find("APPROVED", 20000),
        "E": find("REVERSED", 5000),
        "L": find("APPROVED", 8200),
    }
    a = find("DECLINED", 8100, "CATEGORY_MISMATCH")
    b = find("APPROVED", 8100)
    day = datetime.fromisoformat(a["occurredAt"]).astimezone(LOCAL).date()
    require(
        day == datetime.fromisoformat(b["occurredAt"]).astimezone(LOCAL).date(),
        "F atravessou a meia-noite local. Use novo JAVA_DATASET.",
    )
    requests: dict[str, dict[str, object]] = {
        case: {
            "attemptId": str(UUID(record["attemptId"])),
            "question": "O que aconteceu com a compra?",
        }
        for case, record in records.items()
    }
    for case, amount in [("F", 8100), ("G", 8101)]:
        requests[case] = {
            "question": "O que aconteceu com a compra?",
            "filters": {"localDate": day.isoformat(), "amountCents": amount},
        }
    return requests


def snapshot(java: LocalJava, user: str) -> tuple[str, int]:
    rows = java.attempts(user)
    return fingerprint((java.financial(user), sorted(rows, key=lambda r: r["attemptId"]))), len(
        rows
    )


def demo(
    java: LocalJava, user: str, api: httpx.Client, requests: dict[str, dict[str, object]]
) -> None:
    expected = {
        "A": ("DECLINED", "CATEGORY_MISMATCH"),
        "B": ("DECLINED", "INSUFFICIENT_FUNDS"),
        "C": ("PENDING_CONFIRMATION", None),
        "D": ("APPROVED", None),
        "E": ("REVERSED", None),
        "L": ("APPROVED", None),
        "F": (None, None),
        "G": (None, None),
    }
    for case in sorted(requests):
        before = snapshot(java, user)
        try:
            response = api.post(
                "/v1/diagnoses", headers={"Authorization": "Bearer " + user}, json=requests[case]
            )
        finally:
            require(
                before == snapshot(java, user), "Falha: estado financeiro ou tentativas mudaram."
            )
        require(
            response.status_code == 200,
            f"{case}: diagnóstico HTTP {response.status_code}. Confira a integração M1.",
        )
        body = DiagnosisResponse.model_validate_json(response.content)
        outcome = {
            "A": "EXPLAINED",
            "B": "EXPLAINED",
            "F": "NEEDS_SELECTION",
            "G": "INSUFFICIENT_EVIDENCE",
        }.get(case, "STATUS_ONLY")
        require(
            body.outcome == outcome
            and (body.status, body.reason_code) == expected[case]
            and body.mode == "RULES",
            f"{case}: resultado divergente.",
        )
        if case == "B":
            require(
                "R$ 24,00" in body.message and "124,00" not in body.message,
                "Saldo histórico divergente.",
            )
        if case == "C":
            require(
                "Ela vale até" in body.message and "Confirmações" in body.message,
                "Pendência sem prazo ou sem o lugar de confirmar.",
            )
        if case == "E":
            require(
                "devolveu R$ 50,00 à carteira" in body.message, "Estorno sem data e valor do Java."
            )
        if case == "F":
            require(len(body.candidates) == 2, "F deveria trazer duas opções.")
        elif case == "G":
            require(body.support_draft is not None, "G sem rascunho para revisão.")
        else:
            require(str(body.attempt_id) == requests[case]["attemptId"], "Tentativa divergente.")
        print(
            case,
            body.outcome.value,
            body.status or "-",
            body.reason_code or "-",
            body.next_action,
            f"saldos, extrato e {before[1]} tentativas inalterados",
        )


def verify_access(
    java: LocalJava, user: str, api: httpx.Client, requests: dict[str, dict[str, object]]
) -> None:
    for token, expected in [
        (java.login("colaborador.outro"), 404),
        (java.login("rh.demo"), 403),
        ("invalid", 401),
    ]:
        response = api.post(
            "/v1/diagnoses", json=requests["A"], headers={"Authorization": "Bearer " + token}
        )
        require(
            response.status_code == expected and response.json()["code"] == expected,
            "Falha de isolamento H.",
        )
    print("H tentativa alheia 404, perfil RH 403, sessão inválida 401.")
    headers = {"Authorization": "Bearer " + user}
    first = api.get("/v1/attempts", params={"limit": 2}, headers=headers)
    require(
        first.status_code == 200 and len(first.json()["items"]) == 2, "Página inicial inválida."
    )
    cursor = first.json()["nextCursor"]
    require(bool(cursor), "Faltou cursor.")
    second = api.get("/v1/attempts", params={"cursor": cursor}, headers=headers)
    require(second.status_code == 200 and not second.json()["nextCursor"], "Continuação inválida.")
    items = first.json()["items"] + second.json()["items"]
    require(len(items) == len({item["attemptId"] for item in items}) == 8, "Paginação divergente.")
    for case, types in {"D": ["PENDING_CREATED", "CONFIRMED"], "L": ["DECIDED"]}.items():
        key = UUID(str(requests[case]["attemptId"]))
        detail = java.call(f"{PATH}/{key}", user)
        require(
            [event["type"] for event in detail["events"]] == types,
            "Replay duplicou eventos ou sequência inesperada.",
        )
    print("Paginação 2+6. D criação e confirmação na mesma tentativa. L um evento DECIDED.")


def check_confirmations(java: LocalJava, user: str, api: httpx.Client) -> None:
    """D10 usa dataset vazio e separado porque provoca falhas reais de confirmação."""
    require(java.financial(user) == ({MEAL: 0, FOOD: 0}, []), "D10 exige JAVA_DATASET novo.")
    merchant = java.login("estabelecimento.demo")
    rh = java.login("rh.demo")
    java.call(
        f"/carteiras/{MEAL}/creditos",
        rh,
        payload={"valorCentavos": 20000},
        expected=201,
        key="d10-credito",
    )
    pending = java.call(
        "/compras",
        merchant,
        payload={"carteiraId": MEAL, "valorCentavos": 20000},
        expected=202,
        key="d10-p",
    )
    pid = UUID(pending["compraPendenteId"])
    secret = java.call("/carteiras/me/confirmacoes", user)[0]["codigo"]
    java.call(
        "/compras",
        merchant,
        payload={"carteiraId": MEAL, "valorCentavos": 100},
        expected=201,
        key="d10-d",
    )
    (key,) = [r["attemptId"] for r in java.attempts(user) if r["status"] == "PENDING_CONFIRMATION"]
    headers = {"Authorization": "Bearer " + user}
    invalid = "000000" if secret != "000000" else "000001"
    for code, http, reason in [
        (invalid, 401, "CONFIRMATION_CODE_INVALID"),
        (secret, 422, "INSUFFICIENT_FUNDS"),
    ]:
        java.call(f"/compras/{pid}/confirmar", merchant, payload={"codigo": code}, expected=http)
        detail = java.call(f"{PATH}/{UUID(key)}", user)
        require(
            detail["reasonCode"] is None and detail["events"][-1]["reasonCode"] == reason,
            "Projeção pendente divergente.",
        )
        before = snapshot(java, user)
        response = api.post(
            "/v1/diagnoses",
            headers=headers,
            json={"attemptId": key, "question": "Como está a compra?"},
        )
        require(response.status_code == 200, "Diagnóstico de confirmação indisponível.")
        result = response.json()
        require(
            detail["availableCentsAtDecision"] is None
            and result["message"].count("R$") == 1
            and "compra de R$ 200,00" in result["message"]
            and "availableCentsAtDecision" not in response.text,
            "Pendência não deve expor saldo.",
        )
        require(
            result["status"] == "PENDING_CONFIRMATION"
            and result["reasonCode"] == reason
            and secret not in result["message"]
            and invalid not in result["message"],
            "Resposta D10 divergente.",
        )
        page = api.get("/v1/attempts", headers=headers).json()
        require(
            [r["reasonCode"] for r in page["items"] if r["attemptId"] == key] == [None],
            "Lista indevidamente expôs o motivo do evento.",
        )
        require(snapshot(java, user) == before, "Estado financeiro alterado.")
        print("D10", http, "PENDING_CONFIRMATION", reason, "lista sem motivo, snapshot estável.")


@contextmanager
def locked() -> Iterator[None]:
    LOCAL_DIR.mkdir(exist_ok=True)
    with (LOCAL_DIR / "seed.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def main() -> None:
    mode, jbinding, abinding = sys.argv[1:]
    jurl, aurl = origin(jbinding), origin(abinding)
    validate_environment(jurl, aurl)
    stamp = LOCAL_DIR / (
        "seed-" + fingerprint([os.environ["JAVA_API_REF"], os.environ["JAVA_DATASET"]])
    )
    with locked(), httpx.Client(base_url=jurl, trust_env=False, follow_redirects=False) as client:
        java = LocalJava(client)
        user = java.login("colaborador.demo")
        if mode == "test-confirmation":
            with httpx.Client(
                base_url=aurl, trust_env=False, follow_redirects=False, timeout=10
            ) as api:
                check_confirmations(java, user, api)
            return
        if mode in {"seed", "seed-financial", "test-integration"}:
            seed(java, user, stamp)
            if mode == "seed-financial":
                return
        rows = java.attempts(user)
        requests = cases(rows)
        print("Projeções A–G e L conferidas pelo Java.")
        if mode in {"demo", "test-integration"}:
            with httpx.Client(
                base_url=aurl, trust_env=False, follow_redirects=False, timeout=10
            ) as api:
                demo(java, user, api, requests)
                if mode == "test-integration":
                    verify_access(java, user, api, requests)


if __name__ == "__main__":
    try:
        main()
    except ScenarioError as exc:
        sys.exit(str(exc))
    except httpx.HTTPError, ValueError, KeyError, OSError, TypeError:
        sys.exit("Falha de transporte, configuração ou contrato local. Nenhum segredo exibido.")
