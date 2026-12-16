"""Barreira de credencial: positivos, falsos positivos legítimos e ausência em log."""

import asyncio
import logging
from typing import Any

import httpx
import pytest

from app.domain.input import SensitiveInput, guard_model_input
from app.domain.limits import UserLimiter
from app.domain.rules import Decision
from app.integrations.java import FakeJavaClient
from app.main import app

SECRETS = [
    # Achados da revisão: sem acento, sem verbo, palavras intermediárias.
    "minha senha e gato1234",
    "meu token e abc123xyz",
    "minha senha gato1234",
    "a senha do app é gato1234",
    # Mesma classe com outras palavras, conectores e grafias.
    "senha eh gato1234",
    "Minha senha é Gato@2026",
    "a senha nova do aplicativo fica gato99",
    "my password is hunter22",
    "o pin do cartão é 4821",
    "meu cvv é 381x",
    "a chave de acesso é k9x7m2",
    "codigo de seguranca 7731",
    "credencial demo-4471x",
    "segue o token: abc",
    "senha=gato1234",
    "minha senha da conta seria 'gatinho'",
]

LEGITIMATE = [
    "Esqueci minha senha",
    "minha senha é segura?",
    "a senha é pedida no app?",
    "o token é enviado por sms?",
    "qual é a senha?",
    "senha e código são pedidos na compra?",
    "o código tem 6 dígitos?",
    "senha de 4 dígitos ou 6?",
    "minha senha do app tem 8 caracteres",
    "o token expirou em 15/12/2026, e agora?",
    "a senha venceu dia 10",
    "o código chegou às 14:30",
    "compra de 151,20 pediu senha",
    "pin pad da maquininha travou",
    "passou a compra de R$ 82,00?",
    "a compra 521c9169-38b5-52f2-bbd8-d74a3d157c0a pediu código",
    "código de confirmação vale por 5 minutos?",
]


@pytest.mark.parametrize("secret", SECRETS)
def test_blocks_credential_class(secret: str) -> None:
    with pytest.raises(SensitiveInput) as caught:
        guard_model_input(secret)
    assert secret not in str(caught.value)


@pytest.mark.parametrize("text", LEGITIMATE)
def test_keeps_legitimate_questions(text: str) -> None:
    assert guard_model_input(text) == text


class RecordingModel:
    mode = "live"

    def __init__(self) -> None:
        self.calls = 0

    def call(self, request: Any) -> Any:
        self.calls += 1
        raise AssertionError("o modelo não pode receber credencial")


@pytest.mark.parametrize("secret", SECRETS[:4])
def test_api_rejects_before_model_without_logging(
    secret: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    decision = Decision.model_validate(
        {
            "attemptId": "00000000-0000-0000-0000-000000000001",
            "eventId": "e1",
            "occurredAt": "2026-12-15T15:10:00Z",
            "asOf": "2026-12-15T15:15:00Z",
            "amountCents": 8200,
            "status": "DECLINED",
            "reasonCode": "CATEGORY_MISMATCH",
            "walletCategory": "alimentação",
            "acceptedCategory": "refeição",
        }
    )
    java = FakeJavaClient({"ana": (decision,)}, sessions={"a": "ana"})
    reads: list[str] = []
    original = java._authorize

    def tracked(token: str, path: str) -> str:
        reads.append(path)
        return original(token, path)

    monkeypatch.setattr(java, "_authorize", tracked)
    model = RecordingModel()
    settings = app.state.settings.model_copy(update={"ai_mode": "live"})
    monkeypatch.setitem(app.state._state, "java", java)
    monkeypatch.setitem(app.state._state, "limiter", UserLimiter(10))
    monkeypatch.setitem(app.state._state, "model_client", model)
    monkeypatch.setitem(app.state._state, "settings", settings)

    async def run() -> httpx.Response:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            return await client.post(
                "/v1/diagnoses",
                headers={"Authorization": "Bearer a"},
                json={"question": secret},
            )

    with caplog.at_level(logging.DEBUG):
        response = asyncio.run(run())

    assert response.status_code == 422
    assert secret not in response.text
    assert "Não compartilhe" in response.json()["message"]
    # A única leitura do Java é a autenticação do titular (só com o token), antes da barreira.
    assert model.calls == 0 and reads == ["/carteiras/me/tentativas"]
    value = secret.split()[-1]
    for record in caplog.records:
        assert value not in record.getMessage()
        assert secret not in str(record.args)
