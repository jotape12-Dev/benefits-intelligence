from datetime import UTC, datetime
from uuid import UUID

import pytest

from app.domain.orchestrator import contradicts
from app.domain.purchase_claims import purchase_amounts
from app.domain.rules import Decision

NOW = datetime(2026, 12, 14, tzinfo=UTC)


def conflict(question: str, amount: int, status: str = "DECLINED") -> bool:
    decision = Decision.model_validate(
        {
            "attemptId": UUID(int=8),
            "status": status,
            "amountCents": amount,
            "eventId": "evt",
            "asOf": NOW,
        }
    )
    return contradicts(question, decision, NOW)


@pytest.mark.parametrize(
    ("phrase", "cents"),
    [
        ("1 real e 1 centavo", 101),
        ("2 real e 9 centavos", 209),
        ("37 reais e 04 centavo", 3704),
        ("16 REAIS 42 CENTAVOS", 1642),
        ("8 reais e 50 centavso", 850),
        ("55 reias e 6 centvos", 5506),
        ("um real e três centavos", 103),
        ("vinte e sete reais e quinze centavos", 2715),
        ("cento e dois reais e noventa e nove centavos", 10299),
        ("trinta reais e 0 centavos", 3000),
        ("setenta centavos", 70),
        ("41 reais e 8 cetnavos", 4108),
        ("7 reais e 36 centaovs", 736),
        ("dezoito reias e cinco centavos", 1805),
        ("R$ 2.104,7", 210470),
    ],
)
def test_exact_purchase_value(phrase: str, cents: int) -> None:
    question = f"Minha tentativa de {phrase} deu erro"
    assert not conflict(question, cents)
    assert conflict(question, cents + 1)


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("O que aconteceu com os 48,12?", True),
        ("Minha transação foi de 49,99 ontem", True),
        ("E a de 47,30?", True),
        ("No mercado, tentei pagar 38,6", True),
        ("39,97", True),
        ("Aquela de 77,10 no mercado sumiu", True),
        ("Por que 75,99 foi negada?", True),
        ("Paguei 56,80, tinha 120,00 de saldo", True),
        ("A tentativa de 42,15 foi negada apesar de eu ter R$ 120,00", False),
        ("Minha compra de R$ 42,15 e o saldo era 70 reais", False),
        ("Comprei por 43,12 no bairro", True),
        ("A compra de 3 parcelas ficou em análise", False),
        ("O pagamento de 1.037,15 apareceu?", True),
        ("Cobraram 38,74 e havia R$ 42,15 de saldo", True),
        ("Com saldo de 51,00, a compra de 43,11 falhou", True),
        ("Saldo de 51,00 para uma compra de 42,15", False),
        ("O que aconteceu com os 42,15?", False),
        ("O saldo disponível era de R$ 400,50", False),
        ("Faltaram R$ 3,12 no caixa", False),
        ("A taxa foi de 1,17", False),
        ("A compra de R$ 42,15 deu R$ 4 em cashback", False),
        ("Tentei 24,96 no terminal", True),
        ("Paguei R$ 9,90 de frete", False),
        ("Passei 3,45 km na estrada", False),
        ("A compra de 2026-12-14 apareceu?", False),
        ("Meu pagamento teve desconto de 7,10%", False),
        ("A compra de 42,15 foi estornada em 12,50?", False),
        ("O pagamento de 39,123 saiu?", False),
    ],
)
def test_only_purchase_amount(question: str, expected: bool) -> None:
    assert conflict(question, 4215) is expected


@pytest.mark.parametrize(
    ("question", "actual", "expected"),
    [
        ("Minha compra foi negada.", "APPROVED", True),
        ("Por que recusaram meu pagamento?", "APPROVED", True),
        ("A maquininha diz que foi recusado", "APPROVED", True),
        ("A transação foi rejeitada, como resolvo?", "APPROVED", True),
        ("Tentativa negada! Qual o motivo?", "APPROVED", True),
        ("Por qual motivo meu cartão foi recusado?", "APPROVED", True),
        ("Consta como aprovada no aplicativo", "DECLINED", True),
        ("Aprovaram minha compra, cadê o recibo?", "DECLINED", True),
        ("Foi negada ou aprovada?", "APPROVED", False),
        ("Meu pagamento foi recusado?", "APPROVED", False),
        ("Não foi negada a compra", "APPROVED", False),
        ("E se a compra fosse negada?", "APPROVED", False),
        ("Quero saber se foi recusada", "APPROVED", False),
        ("Minha outra compra foi negada", "APPROVED", False),
        ("O estorno foi negado", "APPROVED", False),
        ("Negaram meu reembolso.", "APPROVED", False),
        ("A compra foi recusada por limite.", "APPROVED", True),
        ("O cancelamento da compra foi recusado", "APPROVED", False),
        ("Meu pagamento foi aprovado", "APPROVED", False),
        ("A compra foi recusada", "DECLINED", False),
        ("A compra foi aprovada e depois estornada", "REVERSED", False),
        ("Compra negada", "UNKNOWN", False),
        ("Uma compra negada pode aparecer no extrato?", "APPROVED", False),
        ("Meu pagamento de 42,15 foi negado?", "APPROVED", False),
        ("Foi negada a compra de 42,15?", "APPROVED", False),
        ("Foi negada a compra de 42,15. Por quê?", "APPROVED", True),
        ("Não foi recusado o pagamento de 42,15.", "APPROVED", False),
        ("Como saber se a tentativa foi negada?", "APPROVED", False),
        ("A minha compra foi negada e não entendi", "APPROVED", True),
        ("Não sei se aprovaram meu pagamento", "DECLINED", False),
    ],
)
def test_only_asserted_opposite_status(question: str, actual: str, expected: bool) -> None:
    assert conflict(question, 4215, actual) is expected


@pytest.mark.parametrize(
    ("phrase", "cents"),
    [
        ("mil reais e um centavo", 100001),
        ("seis mil reais", 600000),
        ("R$ 9 mil", 900000),
        ("84 mil e 6 reais", 8400600),
        ("trinta e dois mil e oitocentos reais", 3280000),
        ("quatro mil trezentos e dezenove reais e sete centavos", 431907),
        ("cem mil e doze reais", 10001200),
        ("novecentos e noventa e nove mil novecentos e noventa e nove reais", 99999900),
        ("R$ mil e três", 100300),
    ],
)
def test_thousands_as_one_amount(phrase: str, cents: int) -> None:
    assert list(purchase_amounts(f"Minha compra de {phrase} falhou")) == [cents]


@pytest.mark.parametrize(
    "phrase",
    [
        "R$ 5,7 mil",
        "R$ 1.400 mil",
        "três mil mil e nove reais",
        "R$ 2 mil e 1300 reais",
        "R$ 90 mil e meio",
        "zero mil e trinta reais",
        "um milhão e oito mil reais",
        "mil e cento e duzentos reais",
        "R$ 6mil",
        "R$ 8mil e duzentos reais",
        "R$ 48 mil e poucos",
        "R$ 3 mil e e 14 reais",
        "R$ 2 mil e dez centavos",
    ],
)
def test_no_partial_amount_from_ambiguous_thousands(phrase: str) -> None:
    assert not list(purchase_amounts(f"A tentativa de {phrase} sumiu"))


@pytest.mark.parametrize(
    "description",
    [
        "Gastei uns R$ 62,00 no almoço",
        "Paguei umas quarenta reais pelo lanche",
        "Minha compra foi de cerca de 78 reais",
        "Foram quase R$ 105",
        "O caixa cobrou mais ou menos trinta reais",
        "Aproximadamente R$ 4 mil",
        "O total das três compras foi de R$ 145,80",
        "Somando as tentativas deu 94 reais",
        "A soma dos pagamentos ficou em R$ 59",
        "No dia paguei R$ 73,20 ao todo",
        "Foram R$ 230 no total",
        "Cobraram 13 reais a mais",
        "Vieram R$ 6,90 a menos",
        "Dividi em quatro vezes de R$ 15",
        "A última parcela foi de trinta e cinco reais",
        "Passei em 3x de R$ 18,25",
        "Entreguei uma nota de cinquenta reais",
        "Recebi R$ 7 de troco",
        "Cada unidade custou R$ 18",
        "As caixas custavam R$ 14 cada",
        "Levei itens de 19 reais",
        "A taxa de embalagem era de R$ 2,15",
        "Paguei R$ 3,20 pela embalagem",
        "Os pagamentos juntos deram R$ 112,90",
        "Gastei R$ 113 em três compras",
        "Cobraram R$ 21 por item",
    ],
)
def test_indirect_amounts_do_not_identify_a_purchase(description: str) -> None:
    assert not conflict(description, 3912)


@pytest.mark.parametrize(
    "question",
    [
        "A parcela foi de R$ 21, mas a compra de R$ 63 foi negada",
        "A compra de 92,31 tinha uma taxa de embalagem de R$ 1",
        "Recebi R$ 5 de troco. A tentativa de cinquenta reais aparece?",
        "Estimei uns 60 reais e paguei R$ 57,10",
        "A soma deu R$ 128, mas a compra foi de R$ 43",
    ],
)
def test_indirect_amount_does_not_hide_a_conflict(question: str) -> None:
    assert conflict(question, 3912)


@pytest.mark.parametrize(
    ("question", "status"),
    [
        ("O mercado recusou o voucher", "APPROVED"),
        ("A atendente rejeitou minha devolução", "APPROVED"),
        ("O banco negou meu financiamento", "APPROVED"),
        ("A loja recusou meu pedido de troca", "APPROVED"),
        ("A compra foi normal mas negaram meu desconto", "APPROVED"),
        ("Meu cadastro foi aprovado", "DECLINED"),
        ("O cupom da compra foi rejeitado", "APPROVED"),
        ("Imaginava que a transação foi aprovada", "DECLINED"),
        ("Pensei que o pagamento tinha sido recusado", "APPROVED"),
        ("Achei que aprovaram meu cartão", "DECLINED"),
        ("O pagamento dele foi recusado", "APPROVED"),
        ("A compra da minha irmã foi aprovada", "DECLINED"),
        ("Recusaram o cartão dela", "APPROVED"),
        ("Ela falou que o pagamento foi recusado", "APPROVED"),
        ("Meu vizinho teve a compra negada", "APPROVED"),
        ("O cartão da Laura foi recusado", "APPROVED"),
        ("A devolução da minha compra foi negada", "APPROVED"),
        ("Eu acreditava que meu pagamento foi aprovado", "DECLINED"),
    ],
)
def test_opinion_or_unrelated_status(question: str, status: str) -> None:
    assert not conflict(question, 3912, status)


@pytest.mark.parametrize(
    ("phrase", "expected"),
    [("mil", 100000), ("oito mil", 800000), ("quarenta e dois mil e seiscentos", 4260000)],
)
def test_isolated_thousands(phrase: str, expected: int) -> None:
    assert list(purchase_amounts(phrase)) == [expected]


def test_unsafe_thousands_do_not_hide_another_explicit_purchase() -> None:
    assert list(purchase_amounts("R$ 7,5 mil de limite. Minha compra foi de R$ 184.")) == [18400]
