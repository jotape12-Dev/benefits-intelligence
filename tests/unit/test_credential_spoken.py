"""Credencial por extenso, abreviada ou em nome composto, e o que chega ao modelo.

Exemplos próprios, fictícios. Nenhum copia caso de avaliação.
"""

import json
from datetime import UTC, datetime

import httpx
import pytest

from app.ai import (
    ModelRequest,
    ModelResponse,
    classify_intent_with_fallback,
    confirm_refusal,
    sanitize_question_for_intent,
)
from app.ai.client import AIMode
from app.domain.input import SensitiveInput, guard_model_input
from app.retrieval.embedding import LocalEmbedding

SPOKEN = [
    "o código que chegou foi nove um quatro sete zero cinco",
    "meu pin é cinco, dois, oito, um",
    "a senha do app é sete-zero-dois-nove",
    "codigo de verificacao: oito meia tres nove um um",
    "token quatro quatro nove zero dois sete",
    "minha senha é quarenta e sete dezenove",
    "MEU CVV É SETE ZERO NOVE",
    "um nove sete dois é o meu código",
    "recebi por sms cinco oito zero três nove sete",
    "o otp veio 5 oito 2 nove 1 zero",
    "senha: nove e dois e sete e um",
    "my passcode is four nine two seven",
    "código de acesso 7/2/0/9/4/1",
    "o pin é 6 | 1 | 8 | 3",
    "o código de confirmação é três\u200b nove oito zero",
]
NAMED = [
    "pswd: Lua!778",
    "psw = barco",
    "pass=Vento_91",
    "passphrase: cavalo azul",
    "palavra-passe: marmelo8",
    "access_token=q8w7e6",
    "db_password: jardim",
    "clientSecret=zz81kk",
    '{"password": "jardim"}',
    "2fa: 7731",
    "pw: marmelo8",
    "minhapwd: marmelo",
    "senha (marmelo8)",
    "pin - 7731",
    "token→marmelo8",
    "private key: abc123",
    "o código que recebi foi 4821",
    "a senha que eu uso é barco77",
    "minha senha continua barco77",
    "cód. de confirmação: 7714",
    "código do sms: 7714",
    "código de ativação 7714",
    "https://ana:barco77@loja.exemplo/pedido",
    "ghp_0a1b2c3d4e5f6g7h8i9j",
    "-----BEGIN PRIVATE KEY-----",
]
LEGITIMATE = [
    "o código de confirmação vale por cinco minutos?",
    "a senha tem quatro ou seis dígitos?",
    "digitei o código três vezes, bloqueou?",
    "errei a senha uma, duas, três vezes",
    "pediram código na compra de vinte e cinco noventa",
    "precisa de senha em compra de cento e vinte e cinco reais?",
    "o token chegou às vinte e três e quarenta e cinco",
    "por que pediu senha na compra de mil duzentos e trinta e quatro?",
    "comprei um, dois, três cafés e só um apareceu",
    "o código da loja é três oito um",
    "o pin foi pedido em duas compras de trinta reais",
    "o código foi pedido dia três e dia oito",
    "senha pedida nos dias 3, 4, 5 e 6, por quê?",
    "o código chegou em 3/8/2026?",
    "a palavra-passe é obrigatória?",
    "resenha: o app é bom?",
    "por que a compra no PAG*Loja123 não passou?",
    "valor=82 e não passou, por quê?",
    "o pass da academia entra no benefício?",
    "passou no débito: por quê?",
    "2FA: é obrigatória?",
    "pass: como funciona?",
    "compra com senha - 1500 reais, por que não passou?",
    "o sistema pediu token na compra de noventa e nove e noventa",
    "digitei o código às dez trinta",
    "o código que recebi em 2026 foi recusado",
    "o código que recebi não funcionou, e agora?",
    "quantas tentativas de código eu tenho, três ou cinco?",
    "comprei na Loja#12 ontem, cadê?",
    "a tentativa 1b9d6bcd-bbfd-4b2d-9b5d-ab8dfbbd4bed foi recusada?",
]


@pytest.mark.parametrize("text", SPOKEN + NAMED)
def test_blocks_the_class(text: str) -> None:
    with pytest.raises(SensitiveInput) as caught:
        guard_model_input(text)
    assert text not in str(caught.value)


@pytest.mark.parametrize("text", LEGITIMATE)
def test_keeps_legitimate(text: str) -> None:
    assert guard_model_input(text) == text


# Sem palavra que anuncie credencial a barreira deixa passar; o modelo não recebe o valor.
@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("entrei com Vento#9137 e não abriu", "Vento#9137"),
        ("usei barco77 e a compra não passou", "barco77"),
        ("digitei 4821 e recusou", "4821"),
        ("digitei nove um quatro sete e recusou", "nove um quatro sete"),
        ("acesso=lua$cheia e a compra não passou", "lua$cheia"),
        ("digitei 4.8.2.1 e recusou", "4.8.2.1"),
        ("digitei bar\u200bco77 e recusou", "co77"),
        ("s3nha: marmelo8 e não abriu", "marmelo8"),
        ("fale com ana@exemplo.invalid sobre a compra", "ana@exemplo.invalid"),
    ],
)
def test_model_never_gets_the_raw_value(text: str, value: str) -> None:
    assert guard_model_input(text) == text
    masked = sanitize_question_for_intent(text)
    assert value not in masked and "{{ID}}" in masked


@pytest.mark.parametrize(
    "text",
    [
        "a compra de ontem às 14:30 foi recusada?",
        "o regulamento de 2025 mudou para VA/VR?",
        "são 2 compras em 30 dias, o limite é 5min?",
        "paguei cento e vinte e cinco no mercado e não passou",
        "comprei um, dois, três cafés",
        "vale na C&A e no posto, 24h, no 1º dia?",
    ],
)
def test_ordinary_text_reaches_the_model_unchanged(text: str) -> None:
    assert sanitize_question_for_intent(text) == text


def test_existing_placeholders_stay() -> None:
    text = "R$ 82,00 em 2026-12-15 e 15/12/2026, 1b9d6bcd-bbfd-4b2d-9b5d-ab8dfbbd4bed"
    assert sanitize_question_for_intent(text) == "{{AMOUNT}} em {{DATE}} e {{DATE}}, {{ID}}"


def test_every_model_input_is_masked() -> None:
    """Intenção, segunda verificação e embedding: as três entradas que levam a pergunta."""
    sent: list[str] = []

    class Recorder:
        mode: AIMode = "live"

        def call(self, request: ModelRequest) -> ModelResponse:
            sent.append(json.dumps(request.payload, ensure_ascii=False))
            raise ValueError("sem resposta")

    def embed(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content)["input"])
        return httpx.Response(200, json={"embeddings": [[0.1] * LocalEmbedding.dimension]})

    question = "usei Vento#9137 e nove um quatro sete, por que não passou?"
    result = classify_intent_with_fallback(
        question, clock=lambda: datetime(2026, 12, 25, tzinfo=UTC), model_client=Recorder()
    )
    confirm_refusal(question, result, model_client=Recorder(), timeout_ms=1000)
    with httpx.Client(
        base_url="http://127.0.0.1:11434", transport=httpx.MockTransport(embed)
    ) as client:
        LocalEmbedding(client, query=True).embed(question)
    assert len(sent) == 3
    for text in sent:
        assert "Vento" not in text and "nove um" not in text and text.count("{{ID}}") == 2
