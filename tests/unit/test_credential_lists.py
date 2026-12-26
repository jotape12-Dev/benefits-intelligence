"""Código ditado em lista de algarismos, CVV e senha de palavra comum. Exemplos fictícios."""

import pytest

from app.ai import sanitize_question_for_intent
from app.domain.input import SensitiveInput, guard_model_input

# As quatro primeiras são da revisão (M1); as demais são variações da mesma classe.
LISTS = [
    "o código é 4, 9, 2 e 1",
    "meu código de confirmação é 4, 9, 2, 1, 7 e 3",
    "código: 4 e 9 e 2 e 1",
    "o código que chegou é 4, 9, 2, 1, 7, 3",
    "o codigo e 4, 9, 2 e 1",
    "codigo 5,8,0,3",
    "o pin que recebi foi 5; 8; 0; 3",
    "a senha do app é 5, 8, 0, e 3",
    "o código veio assim: 5, 8, 0, 3",
    "o código de acesso é 58, 03, 71",
    "o otp é 580 e 371",
    "errei porque o código, digitei 5, 8, 0 e 3",
    "5, 8, 0 e 3 é o meu código",
    "o código é o 5, o 8, o 0 e o 3",
    "o código: 5, depois 8, depois 0, depois 3",
    "os códigos\n5, 8, 0, 3",
    "o token é 5, oito, 0 e três",
]
CARD = [
    "cvv 123",
    "cvc 987",
    "o cvv do cartão 987",
    "código de segurança: 456",
    "987 é o cvv",
    "código do cartão: 456",
]
WORDS = [
    "a palavra secreta é pipoca",
    "meu segredo de acesso é pipoca",
    "a resposta secreta é rex",
    "senha da conta é rex",
    "a senha do app é marmelo, pode entrar",
]
LEGITIMATE = [
    "senha pedida nos dias 3, 4, 5 e 6, por quê?",
    "o código deu erro nos dias 3 4 5 6",
    "as compras 1, 2, 3 e 4 pediram código",
    "paguei 5, 8, 7 e 9 e não pediu senha",
    "fiz compras de 5, 8, 12 e 20 reais e o código não veio",
    "o código vale 5, 10 ou 15 minutos?",
    "o código vale 5, 10, 15 e 20 minutos conforme a loja?",
    "errei a senha 1, 2, 3, 4 vezes",
    "pediram a senha e 12, 15 dias depois também",
    "o código chegou em 10/12, 11/12 e 12/12",
    "o código veio às 14:30, 15:10 e 16:20",
    "a senha tem 4, 6 ou 8 dígitos?",
    "o código é pedido em 5, 8, 7 e 9?",
    "pediu código e 10,50 e 20,30 não passaram",
    "o código da loja é 4, 9, 2 e 1",
    "comprei um, dois, três pães e o código não veio",
    "digitei a senha, deu erro três, quatro, cinco",
    "as parcelas 1, 2, 3 e 4 pedem token?",
    "o cvv tem 3 números?",
    "o código falhou nas lojas 5, 8, 0 e 3",
    "digitei o código e 10, 20 segundos depois caiu",
    "o código de acesso é inválido",
    "o código de confirmação é sms, certo?",
    "o código foi usado em 3 compras: 20, 35 e 40",
    "o cvv é pedido em compra de 150 reais?",
    "a senha do app é fraca",
    "a senha do cartão é obrigatória.",
    "a senha do app é a mesma, e agora?",
    "a senha da conta é pedida, mas não chega",
    "a palavra secreta é obrigatória?",
]


@pytest.mark.parametrize("text", LISTS + CARD + WORDS)
def test_blocks(text: str) -> None:
    with pytest.raises(SensitiveInput):
        guard_model_input(text)


@pytest.mark.parametrize("text", LEGITIMATE)
def test_keeps_legitimate(text: str) -> None:
    assert guard_model_input(text) == text


def test_list_without_announcement_is_masked() -> None:
    masked = sanitize_question_for_intent("digitei 5, 8, 0 e 3 e recusou")
    assert masked == "digitei {{ID}} e recusou"


@pytest.mark.parametrize(
    "text",
    [
        "senha pedida nos dias 3, 4, 5 e 6",
        "paguei 5, 8, 7 e 9 no mercado",
        "comprei 2kg em 12/2026 por 1500,00",
    ],
)
def test_ordinary_numbers_reach_the_model(text: str) -> None:
    assert sanitize_question_for_intent(text) == text
