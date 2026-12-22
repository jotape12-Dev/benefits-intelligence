"""Barreira de credencial: positivos, falsos positivos legítimos e ausência em log."""

import asyncio
import itertools
import logging
import re
from typing import Any

import httpx
import pytest

from app.domain.input import SensitiveInput, guard_model_input
from app.domain.limits import UserLimiter
from app.domain.rules import Decision
from app.integrations.java import FakeJavaClient
from app.main import app

PURPOSE_SECRETS = [
    "Token para auditoria interna = Urso7az",
    "Anote a senha do site pra validar: lilas",
    "PIN para o terminal: 7826",
    "Minha chave de acesso para revisão: X9lm.",
]

SECRETS = [
    *PURPOSE_SECRETS,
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
    # Revisão de 4882afb: bloqueadas pela regra antiga, nunca podem passar.
    "minha senha é gatinho",
    "o token é abcdefghijk",
    "Authorization: abc123def",
    "meu token é 1b9d6bcd-bbfd-4b2d-9b5d-ab8dfbbd4bed",
    "token: 1b9d6bcd-bbfd-4b2d-9b5d-ab8dfbbd4bed",
    "api key é sk_live_abcdef",
    "minha senha é Gato.2026",
    "minha senha é ab1",
    "minha senha é 12/05/1990",
    # Baixas da revisão: ordem invertida, vírgula, plural, artigo.
    "gato1234 é minha senha",
    "a senha, gato1234",
    "senhas: gato1234",
    "minha senha é a gato1234",
    "minha senha é a gatinho",
    "o token é o ab1",
    # Revisão de 39de584: continuação seguida de valor não é continuação.
    "minha senha é nova gatinho",
    "minha senha é nova, gatinho",
    "minha senha é a nova Borboleta",
    "a senha é igual gato1234",
    "minha senha é pessoal gato1234",
    "password é nova hunter22",
    "senha é única: k9x7m2",
    "a senha é segura: gatinho",
    "Minha senha é igual: 4821",
    "minha senha é a mesma de sempre, gato1234",
    "meu token é válido? é abc123",
    "a senha é igual a gato1234?",
    "minha senha é nova de gatinho1?",
]

LEGITIMATE = [
    "Preciso de senha para consultar o extrato?",
    "Uso token pra pagar. Dúvida: meu limite mudou?",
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
    "código de confirmação vale por 5 minutos?",
    "a senha é a mesma do app?",
    # Falsos positivos da revisão de 4882afb.
    "o token expira em 5min?",
    "o otp vale por 10min?",
    "o otp vale 10min?",
    "por que pediu código na compra de 1500?",
    "pin da compra de 2026",
    "o código da loja é BI-EVAL-001",
]

# Regra de a61d6e9, congelada aqui como referência: a barreira nova não pode liberar
# nada que ela bloqueava, salvo "<chave> é <continuação>" da lista curta do módulo.
_OLD = re.compile(
    r"\bbearer\s+[\w.~/+=-]+"
    r"|\b(?:senha|password|authorization|token|jwt|segredo|api[_ -]?key)\s*(?:[:=]|é\b)\s*\S+"
    r"|\b(?:otp|pin|c[oó]digo(?: de (?:confirmação|acesso))?)\s*(?:[:=]|é)?\s*"
    r"(?:\d[ .-]?){3,7}\d\b"
    r"|\beyJ[\w-]*\.[\w-]+\.[\w-]+"
    r"|(?<!\d)(?:\d[ .-]?){5,}\d(?!\d)"
    r"|\bsk-[\w-]{8,}",
    re.IGNORECASE,
)
_ALLOWED = {
    "pedida",
    "pedido",
    "solicitada",
    "solicitado",
    "enviada",
    "enviado",
    "segura",
    "seguro",
    "obrigatória",
    "obrigatório",
    "necessária",
    "necessário",
    "exigida",
    "exigido",
    "válida",
    "válido",
    "gerada",
    "gerado",
    "mesma",
    "mesmo",
    "igual",
    "diferente",
    "nova",
    "novo",
    "pessoal",
    "única",
    "único",
}


def _old_blocks(text: str) -> bool:
    text = re.sub(r"\b\d{4}-\d{2}-\d{2}\b", " ", text)
    text = re.sub(
        r"R\$\s*\d+(?:\.\d{3})*(?:,\d{1,2})?\b|\b\d+(?:\.\d{3})*(?:,\d{1,2})?\s+reais\b",
        " ",
        text,
        flags=re.I,
    )
    return bool(_OLD.search(text))


def _blocked(text: str) -> bool:
    try:
        guard_model_input(text)
    except SensitiveInput:
        return True
    return False


_KEYS = [
    "senha",
    "password",
    "authorization",
    "token",
    "jwt",
    "segredo",
    "api key",
    "api_key",
    "otp",
    "pin",
    "código",
    "codigo",
    "código de acesso",
    "bearer",
]
_PREFIX = ["", "minha ", "o ", "a ", "meu "]
_CONNECTORS = [":", "=", " é", " é a", " e", "", " do app é", " :"]
_VALUES = [
    "gatinho",
    "gato1234",
    "Gato.2026",
    "ab1",
    "abc123def",
    "4821",
    "482913",
    "12/05/1990",
    "2026-12-15",
    "R$ 15,00",
    "sk_live_abcdef",
    "sk-abcdefgh12",
    "1b9d6bcd-bbfd-4b2d-9b5d-ab8dfbbd4bed",
    "eyJa.b1.c2",
    "segura",
    "pedida",
    "a mesma",
    "enviado por sms?",
    "5min",
    "BI-EVAL-001",
    "x",
]


_PREPOSITIONS = (
    "de do da dos das no na nos nas em por pelo pela para pra com ao aos a à sem quando"
).split()


def _allowed_exception(text: str) -> bool:
    found = re.search(r"\bé\s+(?:(?:a|o|um|uma)\s+)?([^\W\d_]+)(.*)$", text)
    if found is None or found.group(1).lower() not in _ALLOWED:
        return False
    rest = found.group(2).strip()
    if rest == "?":
        return True
    words = rest.split()
    return (
        len(words) > 1
        and words[0].lower() in _PREPOSITIONS
        and rest.endswith("?")
        and not re.search(r"[:;,.!?]", rest[:-1])
        and not re.search(r"\b(?=\w*\d)(?=\w*[^\W\d_])\w+", rest)
    )


def test_never_releases_what_old_rule_blocked() -> None:
    combos = [
        f"{prefix}{key}{connector} {value}"
        for prefix, key, connector, value in itertools.product(_PREFIX, _KEYS, _CONNECTORS, _VALUES)
    ]
    combos += SECRETS + LEGITIMATE
    released = [
        text
        for text in combos
        if _old_blocks(text) and not _blocked(text) and not _allowed_exception(text)
    ]
    assert len(combos) > 5000
    assert released == []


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


@pytest.mark.parametrize("secret", SECRETS[:8])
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
