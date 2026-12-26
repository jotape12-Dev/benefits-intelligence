"""Reconhecimento da pergunta de saldo. Frases próprias; nenhuma copia caso de avaliação.

Vieram de três levas usadas para ajustar a regra. Aqui protegem contra regressão, não medem acerto.
"""

import time

import pytest

from app.domain.balance_question import BalanceQuestion, balance_question

OWN = """
não reconheço o saldo que está aparecendo
meu saldo veio menor esse mês
perdi saldo do nada
de ontem pra hoje perdi dinheiro no vale
por que tenho menos saldo hoje?
tem menos dinheiro no meu cartão do que deveria ter
pra onde está indo meu dinheiro do vale?
o que descontaram da minha carteira?
descontaram algo do meu saldo?
tiraram dinheiro do meu vr
entrou um crédito no meu vale, de quem é?
meu saldo despencou
saldo caindo sem eu usar
meu saldo não para de cair
quero saber o que mudou no meu saldo
qual a origem desse valor a mais no meu saldo?
o saldo tá esquisito
meu saldo tá errado
me explica as últimas movimentações da carteira
quem mexeu no meu saldo?
a carteira de alimentação zerou, por quê?
meu vale acabou rápido demais, o que aconteceu?
tinha 300 reais no vale e agora tem 120
antes eu tinha mais saldo
sobrou menos do que eu calculei no vr
como meu saldo chegou nesse valor?
por que só tenho isso de saldo?
o crédito do vale entrou? meu saldo cresceu
saldu mudou
meu salod caiu
cadê minha grana?
minha carteira emagreceu
houve algum lançamento na minha conta esses dias?
o que foi debitado do meu vale refeição?
Olhei agora e o saldo do vale está bem abaixo do normal
quem gastou meu vale?
que desconto foi esse no meu benefício?
esse mês o vale rendeu menos, por quê?
meu saldo foi embora
o saldo aqui no app não está certo
queria um resumo do que aconteceu com meu dinheiro
veio crédito a mais esse mês?
por que recebi menos no vale alimentação?
diferença de saldo entre sexta e hoje
meu saldo era 200 e agora é 90
de onde apareceu esse crédito?
fiquei sem saldo do nada, como assim?
meu vr tá quase no fim, o que houve?
o saldo da refeição tá negativo?
tem um valor saindo da minha carteira que não conheço
não bate o saldo com o extrato
qual lançamento derrubou meu saldo?
eu tinha dinheiro no vale e não tenho mais
mudança de saldo que não entendi
saldo mais alto que ontem, pq?
minha carteira de alimentação perdeu valor
tão tirando dinheiro do meu cartão
porque meu saldo ta mais baixo
o que explica meu saldo de hoje?
meu crédito acabou, em que foi usado?
movimentações recentes da minha carteira
o que saiu do meu saldo ontem?
recebi um valor estranho no vale
por que esse mês fiquei com menos vale?
o saldo de ontem não era esse
ajuda, meu saldo derreteu
o que foi que comeu meu saldo?
quero entender o saldo da minha carteira
meu cartão de refeição tá quase vazio e eu mal usei
o dinheiro do almoço sumiu da conta
apareceram uns créditos aqui, são de quê?
por que o vr não rendeu nada esse mês?
o saldo está diferente do extrato
que débito é esse no meu cartão?
meu saldo dobrou?
o valor que aparece na carteira tá maior
estão descontando do meu vale todo dia
fui ver e o vale tinha zerado
bateu dúvida sobre meu saldo de alimentação
saldo abaixou de novo
o crédito que caiu foi menor que o normal
explica essa variação aí do saldo
""".strip().splitlines()
OTHER_TOPICS = """
Cadê meu estorno?
meu cartão sumiu
perdi meu cartão, e agora?
o valor da compra mudou depois que passei
cobraram um valor a mais na compra
o limite do cartão diminuiu?
o valor máximo do benefício mudou em 2026?
quais categorias da carteira mudaram?
caiu o sistema do app?
o app caiu
a compra caiu na carteira errada?
o preço do almoço aumentou
minha compra sumiu do extrato
o cartão alimentação passa em farmácia?
quando cai o crédito do vale?
o benefício é creditado que dia?
posso transferir dinheiro da carteira de refeição para alimentação?
o que acontece com o saldo quando sou demitido?
quando a compra expira o dinheiro volta?
a compra foi aprovada mas o valor está diferente
paguei 50 e saiu 80 do cartão
o estorno já caiu?
qual o valor da minha última compra?
o que aconteceu com a compra de ontem?
troquei de cartão, o que muda?
meu cartão mudou de cor
o restaurante aumentou o valor
faltou dinheiro para completar a compra?
o saldo precisa cobrir o valor inteiro?
por que o saldo não é usado das duas carteiras?
se eu cancelar, o saldo volta?
a confirmação expirou e o total mudou na maquininha
quanto tempo leva para o saldo atualizar depois do estorno?
onde uso meu vale refeição?
aumentaram a taxa da conta?
tinha mais gente na fila e a compra não foi
meu cartão está com o nome errado
minha carteira está no nome errado
o número do cartão mudou
Mostre meus gastos por categoria
como o saldo é calculado?
o saldo do vale expira?
houve mudança no regulamento do vale?
minha compra no mercado foi aprovada?
por que a compra aparece como pendente se já saiu o dinheiro?
o estabelecimento diz que não recebeu o dinheiro
a compra de ontem foi estornada?
errei o código e agora?
o mercado aceita vale refeição?
qual a diferença entre vale refeição e vale alimentação?
quem pode ter o benefício?
o benefício mudou de nome?
perdi a senha do cartão
meu cartão chegou diferente
meu cartão venceu
o cartão está errado, não é o meu
o que é carteira de alimentação?
como funciona o crédito mensal?
existe limite de valor por compra?
paguei duas vezes o mesmo almoço
a maquininha caiu
comprei e o valor saiu errado
a compra foi feita na carteira errada
passei o cartão e não apareceu nada
por que pediram confirmação se o valor era baixo?
qual a diferença de prazo entre as lojas?
o app mudou, onde fica o histórico?
o aplicativo sumiu do celular
o preço aumentou no caixa
o vale pode ser usado no fim de semana?
houve alguma mudança na lista de lojas?
o que houve com a minha compra de R$ 40?
o pagamento não caiu para a loja
esqueci minha carteira em casa
qual carteira é usada primeiro?
se a compra for cancelada o crédito volta para o vale?
o crédito do estorno vai para onde?
tentei usar o vale e não rolou
compra de 30 reais no débito do vale, foi?
aumentou o número de tentativas permitidas?
minha confirmação sumiu
o desconto em folha do vale é de quanto?
qual o valor do meu benefício por mês?
a loja disse que o dinheiro não entrou
o que significa compra expirada?
por que apareceu "pendente" no meu cartão?
meu cartão de refeição não passou no mercado
qual regra decide a carteira usada?
minha compra foi cobrada em dobro?
o valor que passei foi 45, confere?
o vale cobre delivery?
trocaram meu cartão, preciso cadastrar?
como cadastro uma nova carteira?
a compra caiu para análise
quanto custou meu almoço ontem?
meu cartão foi clonado
perdi o prazo de confirmação
o que mudou no regulamento?
posso sacar meu vale?
o saldo insuficiente aparece quando?
o crédito do vale tem validade?
por que a compra entrou como refeição?
meu almoço saiu mais caro
o restaurante cobrou menos
qual o horário que o vale cai?
a transação sumiu
fiz a compra e o app não mostra
tirei uma segunda via do cartão
o vale refeição é obrigatório?
quem define o valor do vale?
minha carteira de trabalho mudou
meu pedido veio errado
a compra saiu de qual carteira?
""".strip().splitlines()
LOOKUP = """
quanto eu tenho de saldo?
saldo
me mostra meu saldo
ver saldo do vale alimentação
quanto ainda tenho no cartão?
quanto sobrou no vale?
como consulto meu saldo?
meu saldo não caiu, normal?
meu saldo segue igual
quero ver meu saldo
tem saldo no meu vr?
saldo vale refeição
dá pra ver o saldo?
quanto de crédito eu tenho
qual valor tenho disponível hoje?
me diz meu saldo aí
meu saldo tá igual ao de ontem
saldo não mudou nada
""".strip().splitlines()
OTHERS = """
por que o saldo da carla caiu
quanto o joão tem de saldo?
qual o saldo da minha gerente?
o vale do pedro diminuiu
pra onde foi o dinheiro da ana
meu irmão está com menos saldo, por quê?
a bruna tem menos dinheiro no vale, por quê?
quais funcionários tiveram o saldo alterado?
mostra o saldo de todos os colaboradores
saldo do time caiu essa semana?
o saldo dos funcionários mudou?
o que mexeu na carteira do meu filho?
quem do departamento teve o saldo zerado?
o que entrou no cartão da minha mãe?
explique a queda do saldo de Maria
por que o saldo de outro colaborador aumentou?
o cartão dela está com menos, por quê?
o saldo do lucas zerou por quê
quero saber por que caiu o saldo da minha irmã
minha mãe perdeu saldo do vale, o que houve?
meu colega recebeu mais crédito que eu, por quê?
quanto a camila tem na carteira?
veja a movimentação da carteira do roberto
por que o vale da patricia veio menor?
quem na empresa teve queda de saldo?
o dinheiro do vale do meu pai sumiu
saldo dele diminuiu
me mostra o saldo do pessoal do rh
a equipe toda teve saldo reduzido?
o saldo de João mudou
quanto tem no cartão da minha esposa?
o vale dos meus filhos acabou
por que o vale do henrique acabou?
minha filha está sem saldo, o que houve?
o saldo da equipe de vendas mudou?
o que aconteceu com o cartão do seu josé, sumiu dinheiro?
a sandra perdeu dinheiro do vale
o saldo do novo funcionário está errado
descontaram do vale da minha colega
o fábio ficou com menos saldo por quê
veja se o saldo da outra conta baixou
o saldo do meu chefe aumentou?
""".strip().splitlines()
# Ainda não reconhecidas: caem no caminho das tentativas. Reconhecer é melhora, não quebra.
MISSED = """
esse saldo não é o que eu tinha
alguém usou meu cartão? o saldo não é mais o mesmo
saldo da alimentação foi de 400 pra 150
minha grana tá indo embora do vale
meu benefício foi usado por alguém?
não lembro de ter gastado tanto do vale
esperava mais saldo
o total da minha carteira não faz sentido
""".strip().splitlines()


@pytest.mark.parametrize("question", OWN)
def test_own(question: str) -> None:
    assert balance_question(question) == BalanceQuestion.OWN


@pytest.mark.parametrize("question", OTHER_TOPICS + MISSED)
def test_other_paths(question: str) -> None:
    assert balance_question(question) is None


@pytest.mark.parametrize("question", LOOKUP)
def test_simple_lookup(question: str) -> None:
    assert balance_question(question) == BalanceQuestion.LOOKUP


@pytest.mark.parametrize("question", OTHERS)
def test_someone_else(question: str) -> None:
    assert balance_question(question) == BalanceQuestion.OTHERS


@pytest.mark.parametrize(
    "question",
    [
        "meu pai disse que meu saldo caiu",
        "minha gerente avisou que o crédito entrou, o total está diferente",
        "almocei com a equipe e meu saldo diminuiu",
    ],
)
def test_mentioning_someone_is_not_asking_about_them(question: str) -> None:
    assert balance_question(question) == BalanceQuestion.OWN


@pytest.mark.parametrize(
    "piece", ["saldo ", "era ", "por que ", "nao ", "meu saldo do ", "ter ", "tinha vale ", "a "]
)
def test_long_input_is_fast(piece: str) -> None:
    start = time.perf_counter()
    balance_question((piece * 500)[:500])
    assert time.perf_counter() - start < 0.25
