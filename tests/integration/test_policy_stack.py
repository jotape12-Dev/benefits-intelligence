"""E2E opt-in em stack local isolada, com usuário de demonstração sem compras."""

import json
import os

import httpx
import pytest


@pytest.mark.skipif(os.getenv("POLICY_E2E") != "1", reason="Requer Compose local e SSE")
def test_historical_policy_json_and_stream() -> None:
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
                    "question": (
                        "Qual era o limite de confirmação por código vigente em março de 2026?"
                    )
                },
            )
            assert response.status_code == 200
            if suffix:
                assert response.text.startswith("event: progress\n")
                data = json.loads(response.text.split("event: result\ndata: ")[1])
            else:
                data = response.json()
            assert data["outcome"] == "EXPLAINED"
            assert "150,00" in data["message"]
            (source,) = data["evidence"]
            assert source["type"] == "POLICY"
            assert (source["document"], source["version"], source["section"]) == (
                "beneficios-demo",
                "1",
                "3.1",
            )
