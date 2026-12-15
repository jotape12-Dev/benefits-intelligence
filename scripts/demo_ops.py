"""Verificações de leitura da demo local antes/depois de uma revisão humana."""

import json
import sys
import time
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx

from app.operations.contract import UNITS
from scripts.scenarios import (
    LocalJava,
    fingerprint,
    origin,
    require,
    snapshot,
    validate_environment,
)

BASE = "/v1/ops/alerts"
CHECK = Path(".local/m6-check.json")


def get(client: httpx.Client, path: str, token: str, **params: str) -> Any:
    headers = {"Authorization": "Bearer " + token}
    response = client.get(path, params=params, headers=headers)
    if response.status_code == 429:
        delay = int(response.headers["Retry-After"])
        require(
            1 <= delay <= 60 and UUID(response.json()["requestId"]).version == 4,
            "Limite sem espera ou identificador válido",
        )
        print("HTTP 429 com requestId. Nova leitura em", delay, "s.")
        time.sleep(delay)
        response = client.get(path, params=params, headers=headers)
    require(response.status_code == 200, f"{path} retornou HTTP {response.status_code}")
    return response.json()


def verify(java: LocalJava, api: httpx.Client, phase: str) -> None:
    operator = Path(".local/ops_token").read_text().strip()
    user = java.login("colaborador.demo")
    before, count = snapshot(java, user)
    require(count > 0, "Execute make seed.")
    rows = get(api, BASE, operator)["items"]

    def find(code: str, signal: str) -> dict[str, Any]:
        found = [
            r
            for r in rows
            if r["displayStatus"] == "UNDER_VERIFICATION"
            and UNITS[r["merchantId"]]["unitCode"] == code
            and r["signal"] == signal
        ]
        require(len(found) == 1, f"Esperado um episódio para {code} / {signal}")
        return dict(found[0])

    incident = find("unit-007", "TECHNICAL_FAILURE_RATE")
    false = find("unit-010", "ACTIVITY_DROP")
    groups = [r for r in rows if r["signal"] == "REPORT_CLUSTER"]
    require(
        len(groups) == 20 and all(r["evidence"]["reportCount"] >= 2 for r in groups),
        "Grupos incompletos",
    )
    (group,) = (r for r in groups if "NÃO é avaliação" in r["observedFact"])
    require(group["evidence"]["reportCount"] == 2, "Grupo de demonstração divergente")
    small = next(
        r
        for r in rows
        if r["displayStatus"] == "INSUFFICIENT_DATA"
        and UNITS[r["merchantId"]]["unitCode"] == "unit-038"
        and 0 < r["sampleSize"] < 20
    )
    healthy = next(
        r
        for r in rows
        if r["displayStatus"] == "RECENT_ACTIVITY"
        and UNITS[r["merchantId"]]["unitCode"] == "unit-047"
        and r["evidence"]["windowStartUtc"].startswith("2026-12-09")
        and r["evidence"].get("personalDeclines")
    )
    require(incident["displayStatus"] == "UNDER_VERIFICATION", "Incidente ausente")
    require(small["evidence"]["observedValue"] is None, "Taxa sem base suficiente")
    require(
        healthy["evidence"]["confirmedTechnicalFailures"] == 0 and healthy["sampleSize"] >= 20,
        "Controle de saldo divergente",
    )
    for row in (incident, small, false, healthy, group):
        print(
            row["unitName"],
            row["id"],
            row["evidence"]["windowStartUtc"],
            row["signal"],
            row["displayStatus"],
            row["sampleSize"],
            row["state"] if row["allowedStates"] else "somente leitura",
        )
    eligible = []
    for row in (incident, false, healthy):
        items = get(
            api,
            "/v1/merchants/nearby",
            user,
            category=row["category"],
            neighborhood=row["neighborhood"],
        )["items"]
        require(
            items
            and all(
                m["approximateDistanceM"] is None
                and m["category"] == row["category"]
                and m["neighborhood"] == row["neighborhood"]
                for m in items
            ),
            "Busca por bairro divergente",
        )
        unit = next(m for m in items if m["merchantId"] == row["merchantId"])
        eligible.append((unit["merchantId"], unit["category"]))
        print("Sem GPS", unit["name"], unit["statusLabel"])
    detail = get(api, BASE + "/" + false["id"], operator)
    require(snapshot(java, user) == (before, count), "Estado financeiro alterado")
    checks = {
        "java": before,
        "catalog": fingerprint(UNITS),
        "eligible": fingerprint(eligible),
        "alert": false["id"],
    }
    if phase == "before":
        require(detail["state"] in {"OPEN", "IN_REVIEW"}, "Use um volume novo para a demonstração")
        checks["version"] = str(detail["version"])
    else:
        saved = json.loads(CHECK.read_text())
        require(
            all(saved[k] == v for k, v in checks.items()),
            "Cadastro, alternativas, alerta ou Java divergiram",
        )
        require(
            detail["state"] == "DISMISSED" and detail["reviews"][-1]["state"] == "DISMISSED",
            "Descarte ausente",
        )
        checks.update(version=str(detail["version"]), history=fingerprint(detail["reviews"]))
        if phase == "after":
            require(int(checks["version"]) > int(saved["version"]), "Versão não avançou")
        else:
            require(saved == checks, "Histórico diferente após reinício")
    if phase != "restart":
        CHECK.write_text(json.dumps(checks))
    print(phase, "OK. Saldos, extrato e", count, "tentativas conferidos. Versão", detail["version"])


if __name__ == "__main__":
    phase, java_binding, api_binding = sys.argv[1:]
    require(phase in {"before", "after", "restart"}, "Fase inválida")
    java_url, api_url = origin(java_binding), origin(api_binding)
    validate_environment(java_url, api_url)
    with (
        httpx.Client(base_url=java_url, trust_env=False) as j,
        httpx.Client(base_url=api_url, trust_env=False) as api,
    ):
        verify(LocalJava(j), api, phase)
