from datetime import UTC, datetime
from uuid import UUID

import pytest

from app.domain.orchestrator import contradicts
from app.domain.purchase_claims import purchase_amounts, read_amounts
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
    question = f"A tentativa de {phrase} sumiu"
    assert not list(purchase_amounts(question))
    assert read_amounts(question).unreadable_money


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
        ("Meu vizinho teve a compra negada", "APPROVED"),
        ("O cartão da minha prima foi recusado", "APPROVED"),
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


@pytest.mark.parametrize(
    "phrase",
    [
        "dezeseis mil reais",
        "séti mil e oitocentos reais",
        "cinquenta e cico mil reais",
        "quatro centos mil reais",
        "duas mil e dez reais",
        "R$ umma mil",
        "R$ onze mil e novesentos",
        "R$ vinte mil quinhentus",
        "R$ trinta e um mil e trez",
        "R$ quatrocentos e trita",
        "R$ oitenta e oitto",
        "trezentus e vinte reais",
        "setenta e douze reais",
        "setecentos trita e nove reais",
        "R$ cinco mil e sessenta e oituh",
        "R$ oito mil e trinta e cico reais",
        "R$ quatorze mil e seicentos e dez",
        "R$ centu e dez mil",
        "novecentus e quinze reais e sete centavos",
        "quarenta e oito reais e vintee centavos",
        "cinqu mil reais e vinte e três centavos",
    ],
)
def test_unknown_number_word_does_not_leave_a_fragment(phrase: str) -> None:
    question = f"Tentei pagar a compra de {phrase}"
    assert list(purchase_amounts(question)) == []
    assert read_amounts(question).unreadable_money


@pytest.mark.parametrize(
    "question",
    [
        "No dia paguei R$ 73,20 ao todo",
        "Foram R$ 230 no total",
        "O total do meu pagamento era de 79 reais",
        "Meu lanche deu um total de R$ 86,04!",
        "No valor total de 28,61, lembra?",
        "Essa tentativa totalizou 51,82",
        "O total da compra foi 43,98",
        "Custou 79,60 ao todo",
        "R$ 114,31 no total.",
        "A transação de 85,02 foi no débito",
        "Gastei ao todo R$ 71 no almoço",
        "Meu pedido custou ao todo 53,44",
        "A compra de quarenta e três reais ficou pendente",
        "A tentativa de trezentos e seis reais foi no mercado",
        "Paguei dezenove mil e onze reais",
        "A compra foi de sessenta reais e recebi quarenta centavos de troco",
        "Com quatro reais de saldo paguei cinquenta centavos",
        "Meu pagamento de R$ 61,98 tinha dois itens",
        "O frete era grátis e o valor total foi de 83,19",
        "Custou R$ 56,37 antes do estorno",
        "A de R$ 3 mil e novecentos, viu?",
        "Deu quase R$ 90, mas no fim paguei R$ 81,18",
        "A soma era maior. Minha compra deu R$ 33,67",
        "Paguei a compra de 57 reais em três parcelas",
        "Usei uma nota de cem, o total da compra foi de R$ 63",
        "Custou R$ 23,45 já com a taxa de embalagem",
        "Cada item era barato mas paguei R$ 82,13",
        "Em vez de troco, cobraram R$ 88,13",
        "Eu tinha R$ 94 de saldo e paguei R$ 61,19",
        "Paguei R$ 66,06 e depois vi o desconto",
        "A compra de R$ 56,80 saiu a mais no extrato",
    ],
)
def test_single_purchase_still_requires_confirmation(question: str) -> None:
    assert conflict(question, 3912)


@pytest.mark.parametrize(
    "question",
    [
        "O total das quatro tentativas foi R$ 92,11",
        "Paguei R$ 108,08 no total das compras",
        "No total de dois pagamentos foram R$ 82,23",
        "R$ 80,12 ao todo em três compras",
        "Minha compra deu um total de R$ 39,12",
        "O pagamento foi no valor total de 39,12",
    ],
)
def test_explicit_aggregate_or_matching_total(question: str) -> None:
    assert not conflict(question, 3912)


@pytest.mark.parametrize(
    ("question", "actual"),
    [
        ("Ela falou que o pagamento foi recusado", "APPROVED"),
        ("Uai, por que a compra da cantina foi negada?", "APPROVED"),
        ("Minha compra da Farmácia foi rejeitada!", "APPROVED"),
        ("O pagamento do lanche apareceu como aprovado.", "DECLINED"),
        ("Essa transação do atacado foi negada por quê?", "APPROVED"),
        ("O cartão da alimentação foi recusado outra vez", "APPROVED"),
        ("O aplicativo informou que ela foi recusada.", "APPROVED"),
        ("A atendente me avisou que ele foi aprovado", "DECLINED"),
        ("Ele apareceu como negado no visor", "APPROVED"),
        ("O leitor rejeitou na hora.", "APPROVED"),
        ("Recusaram! O que faço?", "APPROVED"),
        ("O caixa aprovou, e agora?", "DECLINED"),
        ("Negou de novo lá na feira", "APPROVED"),
        ("Eles aprovaram a minha transação.", "DECLINED"),
        ("O seu aplicativo rejeitou meu pagamento", "APPROVED"),
        ("Na maquininha deu recusado de novo.", "APPROVED"),
        ("Vixe, recusou e eu nem entendi", "APPROVED"),
        ("Aprovou mas cadê o recibo?", "DECLINED"),
        ("O meu cartão negou agora há pouco", "APPROVED"),
        ("O pagamento do pedido foi recusado.", "APPROVED"),
        ("Na compra do Centro deu negado", "APPROVED"),
        ("A moça comentou que deu aprovada", "DECLINED"),
        ("O banco recusou meu cartão com cupom", "APPROVED"),
        ("O mercado negou meu pagamento do pedido", "APPROVED"),
        ("A compra foi recusada apesar do empréstimo", "APPROVED"),
        ("Minha colega disse que minha compra foi aprovada", "DECLINED"),
        ("Eu pensei no desconto, mas meu pagamento foi recusado", "APPROVED"),
        ("A máquina recusou minha compra e não deu o motivo", "APPROVED"),
        ("A compra da Feira foi negada", "APPROVED"),
        ("A compra do Quiosque foi recusada", "APPROVED"),
        ("O pagamento da Floricultura foi aprovado", "DECLINED"),
        ("A máquina do meu primo negou minha compra", "APPROVED"),
        ("Minha tia avisou que meu pagamento foi recusado", "APPROVED"),
        ("Meu cartão do Banco foi rejeitado", "APPROVED"),
        ("O terminal aprovou meu pagamento em vez do cadastro", "DECLINED"),
        ("A compra com desconto foi negada na saída", "APPROVED"),
        ("Ela disse que o pagamento deu aprovado", "DECLINED"),
    ],
)
def test_own_or_implicit_purchase_still_requires_confirmation(question: str, actual: str) -> None:
    assert conflict(question, 3912, actual)


@pytest.mark.parametrize(
    "question",
    [
        "O vendedor não aceitou e recusou meu cupom",
        "A financeira recusou o empréstimo",
        "O app negou o meu pedido",
        "Minha amiga teve a transação recusada",
        "A compra do meu colega foi negada",
        "O cartão de uma amiga foi rejeitado",
        "O pagamento do meu irmão foi negado",
        "A compra do meu tio foi negada",
        "Minha vizinha fez uma compra e o cartão dela foi recusado",
        "Eu achava que ela tinha sido recusada",
    ],
)
def test_clear_other_object_or_opinion(question: str) -> None:
    assert not conflict(question, 3912, "APPROVED")


@pytest.mark.parametrize(
    ("ambiguous", "complete", "cents"),
    [
        ("três mil, oitocentos reais", "três mil oitocentos reais", 380000),
        ("mil, cento e nove reais", "mil cento e nove reais", 110900),
        ("R$ quatrocentos, vinte reais", "R$ quatrocentos e vinte reais", 42000),
        ("R$ 8 604,53", "R$ 8.604,53", 860453),
        ("R$ 14 930", "R$ 14.930", 1493000),
        ("R$ 6 010 reais", "R$ 6.010 reais", 601000),
        ("dois mil reais e vinte e oito", "dois mil reais e vinte e oito centavos", 200028),
        ("R$ 95 reais e 4", "R$ 95 reais e 4 centavos", 9504),
    ],
)
def test_ambiguous_formats_and_exact_neighbors(ambiguous: str, complete: str, cents: int) -> None:
    assert list(purchase_amounts(f"Minha tentativa de {ambiguous}")) == []
    assert read_amounts(f"Minha tentativa de {ambiguous}").unreadable_money
    assert list(purchase_amounts(f"Minha tentativa de {complete}")) == [cents]
    assert conflict(f"Minha tentativa de {complete}", cents + 1)


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("O pagamento da Helena Café foi recusado", True),
        ("A compra do Bruno foi negada", True),
        ("O pagamento da minha mãe foi recusado", False),
        ("A compra do meu primo foi negada", False),
        ("Pq rejeitaram meu pagamento?", True),
        ("Por q o terminal negou?", True),
        ("P q a transação foi recusada?", True),
        ("Meu pagamento foi rejeitado?", False),
    ],
)
def test_names_and_short_questions(question: str, expected: bool) -> None:
    assert conflict(question, 8214, "APPROVED") is expected


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("A soma da minha compra ficou em R$ 87,30", True),
        ("A soma das minhas compras ficou em R$ 87,30", False),
        ("A soma da compra deu 85,11", True),
        ("O valor cobrado foi de 89,07 no caixa", True),
        ("O valor cobrado foi 83,01", True),
        ("O valor cobrado foi 82,14", False),
        ("Minha compra de 82,14 ficou 5 reais mais cara que antes", False),
        ("Minha compra de 90,02 ficou 5 reais mais cara que antes", True),
        ("A tentativa de 93 reais ficou mais cara", True),
        ("A compra de 87 reais e 6 reais de frete", True),
    ],
)
def test_total_charge_and_relative_price(question: str, expected: bool) -> None:
    assert conflict(question, 8214) is expected


@pytest.mark.parametrize(
    "ambiguous",
    [
        "trinta e um reais, quarenta centavos",
        "67 reais , 5 centavos",
        "seis mil , trezentos reais",
        "vinte mil ,seiscentos e doze reais",
    ],
)
def test_no_fragments_across_ambiguous_comma(ambiguous: str) -> None:
    assert list(purchase_amounts(ambiguous)) == []
    assert list(purchase_amounts(f"{ambiguous}. Outra compra de R$ 17,40.")) == [1740]


@pytest.mark.parametrize("actual", ["PENDING_CONFIRMATION", "EXPIRED", "EXHAUSTED"])
def test_unfinished_confirmation(actual: str) -> None:
    assert conflict("Aprovaram o cartão.", 6791, actual)
    assert conflict("A tentativa foi negada.", 6791, actual)
    assert not conflict("O pagamento foi aprovado?", 6791, actual)
    assert not conflict("Negaram meu cupom.", 6791, actual)


@pytest.mark.parametrize(
    "text",
    ["Estornaram o pagamento", "O estorno foi concluído", "O estorno já caiu", "Compra estornada"],
)
def test_completed_reversal(text: str) -> None:
    assert conflict(text, 6791, "APPROVED")
    assert not conflict(text, 6791, "REVERSED")
    assert not conflict(text, 6791, "UNKNOWN")


@pytest.mark.parametrize(
    "text",
    ["O estorno caiu?", "Pedi o estorno", "O estorno não caiu", "Talvez tenha sido estornada"],
)
def test_unconfirmed_reversal(text: str) -> None:
    assert not conflict(text, 6791, "APPROVED")


@pytest.mark.parametrize(
    ("text", "cents"),
    [
        ("Negaram meus 67,91", 6791),
        ("Aprovou trinta e quatro reais e oito centavos", 3408),
        ("Paguei R$ 64.3", 6430),
        ("Minha tentativa de R$29.17 falhou", 2917),
    ],
)
def test_exact_purchase_and_neighbor(text: str, cents: int) -> None:
    reading = read_amounts(text)
    assert reading.values == [cents] and not reading.unreadable_money
    assert conflict(text, cents + 1, "UNKNOWN")
    assert not conflict(text, cents, "UNKNOWN")


@pytest.mark.parametrize(
    "amount",
    ["R$ 34.5.9", "R$ 81.9999", "R$ 6.31,9", "R$ 4.9/2", "R$ 3.2 centavos", "Taxa de R$ 2.7"],
)
def test_invalid_grouping_remains_unreadable(amount: str) -> None:
    reading = read_amounts(amount)
    assert reading.unreadable_money and not reading.values


@pytest.mark.parametrize(
    ("text", "actual"),
    [
        ("Gostaria de ser estornado.", "APPROVED"),
        ("Quero a transação estornada.", "APPROVED"),
        ("Espero que seja estornado.", "APPROVED"),
        ("Nem foi estornada.", "APPROVED"),
        ("Ainda falta ser aprovada.", "PENDING_CONFIRMATION"),
        ("Estou esperando o pagamento ser aprovado.", "PENDING_CONFIRMATION"),
        ("O cartão precisa ser aprovado.", "PENDING_CONFIRMATION"),
        ("Aguardo a tentativa ser aprovada.", "PENDING_CONFIRMATION"),
        ("Quando for aprovado aviso.", "PENDING_CONFIRMATION"),
        ("Nem foi recusada nem aprovada.", "PENDING_CONFIRMATION"),
    ],
)
def test_desired_or_denied_result(text: str, actual: str) -> None:
    assert not conflict(text, 6791, actual)


@pytest.mark.parametrize(
    "text",
    [
        "Quero saber por que a compra foi estornada.",
        "Nem sei por que estornaram.",
        "Após ser estornado o pagamento desapareceu.",
        "O estorno do pagamento já foi processado.",
        "Recebi o estorno da compra.",
        "O estorno da transação foi realizado.",
        "Aguardei ser aprovado mas o pagamento foi estornado.",
    ],
)
def test_completed_reversal_still_conflicts(text: str) -> None:
    assert conflict(text, 6791, "APPROVED")
