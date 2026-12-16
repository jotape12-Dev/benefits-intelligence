"""E2E opt-in em stack local isolada, com usuário de demonstração sem compras."""

import json
import os

import httpx
import pytest


@pytest.mark.skipif(os.getenv("POLICY_E2E") != "1", reason="Requer Compose local e SSE")
@pytest.mark.parametrize(
    ("period", "version", "amount"),
    [
        ("em março de 2026", "1", "150,00"),
        ("em 12/02/2026", "1", "150,00"),
        ("antes de 01/07/2026", "1", "150,00"),
        ("em 2026-07-01", "2", "200,00"),
    ],
)
def test_historical_policy_json_and_stream(period: str, version: str, amount: str) -> None:
    api_port = int(os.environ["API_PORT"])
    java_port = int(os.environ["JAVA_PORT"])
    with httpx.Client(trust_env=False, timeout=10) as client:
        login = client.post(
            f"http://127.0.0.1:{java_port}/auth/login",
            json={"username": "colaborador.demo@example.invalid", "password": "password"},
        )
        token = login.raise_for_status().json()["accessToken"]
        for suffix in ("", "/stream"):
            response = client.post(
                f"http://127.0.0.1:{api_port}/v1/diagnoses{suffix}",
                headers={"Authorization": "Bearer " + token},
                json={
                    "question": (f"Qual era o limite de confirmação por código vigente {period}?")
                },
            )
            assert response.status_code == 200
            if suffix:
                assert response.text.startswith("event: progress\n")
                data = json.loads(response.text.split("event: result\ndata: ")[1])
            else:
                data = response.json()
            assert data["outcome"] == "EXPLAINED"
            assert amount in data["message"]
            (source,) = data["evidence"]
            assert source["type"] == "POLICY"
            assert (source["document"], source["version"], source["section"]) == (
                "beneficios-demo",
                version,
                "3.1",
            )
