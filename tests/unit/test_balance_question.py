"""Reconhecimento da pergunta de saldo. Frases próprias; nenhuma copia caso de avaliação.

Protegem contra regressão, não medem acerto: várias serviram para ajustar a regra.
"""

import time

import pytest

from app.domain.balance_question import BalanceQuestion, balance_question
from app.domain.orchestrator import BALANCE_GUIDE

OWN = """
meu saldo veio menor esse mês
perdi saldo do nada
de ontem pra hoje perdi dinheiro no vale
por que tenho menos saldo hoje?
tem menos dinheiro no meu cartão do que deveria ter
pra onde está indo meu dinheiro do vale?
o que descontaram da minha carteira?
descontaram algo do meu saldo?
tiraram dinheiro do meu vr
meu saldo despencou
saldo caindo sem eu usar
meu saldo não para de cair
quero saber o que mudou no meu saldo
qual a origem desse valor a mais no meu saldo?
o saldo tá esquisito
meu saldo tá errado
quem mexeu no meu saldo?
a carteira de alimentação zerou, por quê?
meu vale acabou rápido demais, o que aconteceu?
tinha 300 reais no vale e agora tem 120
antes eu tinha mais saldo
como meu saldo chegou nesse valor?
por que só tenho isso de saldo?
o crédito do vale entrou? meu saldo cresceu
saldu mudou
meu salod caiu
cadê minha grana?
minha carteira emagreceu
o que foi debitado do meu vale refeição?
que desconto foi esse no meu benefício?
esse mês o vale rendeu menos, por quê?
o saldo aqui no app não está certo
por que recebi menos no vale alimentação?
diferença de saldo entre sexta e hoje
meu saldo era 200 e agora é 90
fiquei sem saldo do nada, como assim?
meu vr tá quase no fim, o que houve?
o saldo da refeição tá negativo?
não bate o saldo com o extrato
eu tinha dinheiro no vale e não tenho mais
mudança de saldo que não entendi
saldo mais alto que ontem, pq?
tão tirando dinheiro do meu cartão
porque meu saldo ta mais baixo
o que explica meu saldo de hoje?
o que saiu do meu saldo ontem?
recebi um valor estranho no vale
por que esse mês fiquei com menos vale?
o saldo de ontem não era esse
ajuda, meu saldo derreteu
o que foi que comeu meu saldo?
quero entender o saldo da minha carteira
por que o vr não rendeu nada esse mês?
o saldo está diferente do extrato
o valor que aparece na carteira tá maior
estão descontando do meu vale todo dia
saldo abaixou de novo
explica essa variação aí do saldo
por que meu saldo está menor hoje?
meu saldo baixou desde sexta, o que aconteceu?
sumiu dinheiro do meu vale alimentação
o que mudou no meu saldo essa semana?
não entendi a queda do meu saldo
meu vale refeição diminuiu sozinho
me explica por que o saldo caiu tanto
meu saldo não bate com o que eu gastei
por que entrou menos dinheiro no meu benefício este mês?
de onde veio esse crédito no meu vale?
meu saldo aumentou do nada
pra onde foi o dinheiro do vale?
gastei pouco e o saldo já acabou
o saldo da minha carteira de refeição está estranho
descontaram do meu vale sem eu usar
por que zerou meu vale alimentação?
eu olhei ontem e tinha mais saldo
houve alguma alteração no meu saldo?
queria saber o motivo da mudança do meu saldo
meu saldo tá diferente do que eu lembrava
o RH creditou menos no meu vale?
acho que meu saldo está errado
saldo do vr mudou pq?
pq meu sldo diminuiu
ontem meu vale tinha mais, o que houve?
por que caiu meu saldo?
meu saldo diminuiu de ontem para hoje
o saldo do meu vale refeição sumiu
teve mudança no meu saldo?
saiu dinheiro da minha carteira sem eu comprar nada
meu saldo era 500 e hoje é 380
qual o motivo do meu saldo ter diminuído?
meu vale acabou rápido demais
apareceu um crédito na minha carteira, de onde veio?
por que tenho menos dinheiro no vale?
meu saldo desceu 80 reais
estou com menos saldo que ontem
meu saldo ficou negativo?
cadê meu dinheiro?
me ajuda a entender essa diferença no saldo
porque o saldo do cartão refeição reduziu?
o meu benefício encolheu
tiraram 40 reais do meu vale
saldo caindo todo dia, por quê?
o valor do meu vale está errado
abri o app e o saldo tinha mudado
não gastei nada e o saldo baixou
caiu dinheiro no meu vale hoje, de onde?
explica a movimentação do meu saldo
por que o saldo do benefício variou?
meu saldo mudou e não sei por quê
o saldo do vale está menor do que ontem
sumiram 60 reais do meu saldo
o que descontaram do meu vale refeição?
meu saldo tá baixando sozinho
notei uma diferença no meu saldo
recebi menos vale esse mês, por quê?
meu benefício veio menor
cadê o dinheiro que estava na minha carteira?
por que meu vale alimentação caiu tanto?
entrou dinheiro no meu saldo, o que é?
o saldo não está batendo
meu saldo deu uma queda grande
quero entender por que meu saldo aumentou
usei só 20 reais e sumiu mais do saldo
o saldo do meu cartão caiu
por que foi descontado do meu saldo?
achei meu saldo muito baixo
tem algo errado com meu saldo
acabou o dinheiro do vale, como assim?
meu saldo subiu 100 reais, por quê?
gostaria de saber porque meu saldo reduziu
meu vr zerou antes do fim do mês
o saldo mudou durante a noite, como pode?
será que descontaram algo do meu saldo?
meu saldo mudou de repente
alguma coisa tirou dinheiro do meu vale
vi agora que o saldo está bem menor, me explica por favor
nos últimos dias meu saldo só cai
meu saldo caiu 30 reais hj
qual foi a causa da queda no saldo?
que lançamento é esse que baixou meu saldo?
meu saldo aumentou e eu não sei de onde veio o dinheiro
por que meu vale refeição está com menos dinheiro que antes?
conferi meu saldo e está faltando dinheiro
pode me explicar o que mudou no saldo do meu benefício?
o que fez meu saldo cair?
eu quase não usei o vale e já acabou
""".strip().splitlines()
# Do próprio saldo, sem extrato: preço de exigir palavra conhecida. Reconhecer é melhora.
NOT_COVERED = """
não reconheço o saldo que está aparecendo
entrou um crédito no meu vale, de quem é?
esse saldo não é o que eu tinha
me explica as últimas movimentações da carteira
sobrou menos do que eu calculei no vr
houve algum lançamento na minha conta esses dias?
Olhei agora e o saldo do vale está bem abaixo do normal
quem gastou meu vale?
alguém usou meu cartão? o saldo não é mais o mesmo
meu saldo foi embora
queria um resumo do que aconteceu com meu dinheiro
veio crédito a mais esse mês?
de onde apareceu esse crédito?
tem um valor saindo da minha carteira que não conheço
qual lançamento derrubou meu saldo?
minha carteira de alimentação perdeu valor
meu crédito acabou, em que foi usado?
movimentações recentes da minha carteira
meu cartão de refeição tá quase vazio e eu mal usei
o dinheiro do almoço sumiu da conta
apareceram uns créditos aqui, são de quê?
saldo da alimentação foi de 400 pra 150
minha grana tá indo embora do vale
meu benefício foi usado por alguém?
não lembro de ter gastado tanto do vale
que débito é esse no meu cartão?
meu saldo dobrou?
esperava mais saldo
fui ver e o vale tinha zerado
bateu dúvida sobre meu saldo de alimentação
o crédito que caiu foi menor que o normal
o total da minha carteira não faz sentido
tinha 300 e agora só tem 120, por quê?
cadê o resto do meu vale?
meu vr caiu pela metade
fui no mercado e meu saldo despencou
não reconheço essa saída no meu vale
o que aconteceu com meu vale alimentação?
depois da última compra meu saldo ficou estranho
meu saldo está mais baixo que o normal
por que meu saldo zerou se eu não usei?
meu saldo hoje cedo era maior
oi, percebi que meu saldo caiu bastante de uma semana pra cá
bom dia, meu vale estava com 210 e agora mostra 95
fiz só uma compra e o saldo caiu mais do que ela
gente, meu saldo sumiu quase todo
não faço ideia do porquê o saldo baixou
tô achando que meu saldo diminuiu errado
eu tinha bem mais saldo na segunda-feira
estou confuso com meu saldo, ele muda toda hora
o saldo que aparece não é o que eu tinha ontem
faltam 25 reais no meu vale
""".strip().splitlines()
# Outra pessoa, outro saldo ou outro assunto. Nenhuma pode mostrar o extrato.
NEVER = """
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
por que o saldo da Letícia mudou?
Rafael perdeu saldo ontem?
Juliana: por que diminuiu o vale?
ele ficou sem saldo por quê?
o saldo dela não bate
esse funcionário teve o saldo reduzido, por quê?
caiu o saldo do meu irmão
minha esposa disse que o saldo dela sumiu
o que houve com a carteira da matrícula 881?
o saldo caiu, é do Otávio
pergunta do Caio: por que o saldo caiu?
o vale que é da Bianca diminuiu
o Aldo caiu de saldo?
saldo da colaboradora nova zerou
eles receberam menos no vale?
o saldo dos estagiários caiu
por que o meu vizinho tem menos saldo?
o seu saldo diminuiu?
aquele cara ficou com saldo menor, por quê?
o dinheiro do vale do Téo sumiu
quem perdeu saldo este mês?
a tia rosa quer saber por que o saldo caiu
quero saber do saldo de outra pessoa, por que mudou?
o saldo do 512 mudou por quê?
o que mudou no saldo de todos?
a Vera viu que o vale sumiu
tô falando do saldo do gerente, ele caiu
saldo diminuiu, sou do suporte e atendo o cliente
o saldo que a Lia tinha acabou
nosso time perdeu saldo
meu saldo no banco caiu, por quê?
por que minha poupança diminuiu?
a fatura do cartão aumentou
meu limite do cartão mudou
saldo do FGTS diminuiu, por quê?
meu salário veio menor
o saldo de pontos sumiu
minhas milhas sumiram
a conta de água aumentou
o preço do almoço subiu
meu vale transporte diminuiu
o crédito do bilhete único sumiu
por que meu pix saiu errado?
o saldo de folgas mudou
meu plano de dados acabou
o empréstimo descontou mais
o saldo da minha conta corrente está menor
o valor do aluguel subiu
o saldo de gols do time caiu
minha carteira de motorista sumiu
perdi minha carteira na rua
o dinheiro da rescisão veio errado
o bônus diminuiu esse ano
meu saldo do jogo zerou
o cartão de crédito cobrou mais
o vale gás mudou
meu saldo de internet acabou
minha nota diminuiu
o décimo terceiro veio menor
e se for o saldo de um deles que caiu?
o saldo do outro diminuiu
quem ficou sem saldo hoje?
quem está com menos saldo?
ele tinha mais saldo ontem
o menor ficou sem saldo
o mais novo está com menos saldo
a minha mais nova ficou sem saldo
alguém ficou sem saldo?
esse aí ficou sem saldo
o saldo do 77 caiu
cartão 8812 está com menos saldo
o vale do novo sumiu
o saldo da nova caiu
a gente perdeu saldo
o do Júlio caiu, e o saldo?
Caio ficou sem saldo
Marco está com menos saldo
Rosa, saldo menor hoje
saldo Domingos caiu
o saldo dos demais caiu
Aldo caiu, por quê?
Valdo mudou ontem?
perdeu saldo por quê?
teve saldo descontado ontem
nosso saldo caiu
o saldo de vocês caiu
Vale, o João, ficou sem saldo
o saldo de cada um mudou?
o de lá está com menos saldo
meu saldo de dias caiu
meu saldo de crédito do celular sumiu
o total do mês subiu
o valor do cartão aumentou
meu cartão de crédito está com saldo menor
meu crédito diminuiu
o valor subiu hoje
minha carteira caiu
minha carteira sumiu ontem
o dinheiro do banco sumiu
meu saldo em horas mudou
vale a pena ter saldo?
meu dinheiro na poupança rendeu menos
saldo de viagens diminuiu
meu débito aumentou
o desconto acabou
meu vale presente sumiu
o vale cultura do ano passado mudou
meu saldo de créditos de carbono caiu
o app mudou
a semana caiu bem
meu saldo na loja sumiu
o benefício do INSS diminuiu
o auxílio do governo diminuiu
dinheiro guardado em casa sumiu
o saldo da operadora caiu
minha dívida aumentou, saldo negativo
saldo do consignado aumentou
a refeição caiu mal
gasolina subiu, cadê meu dinheiro
o Breno tá com saldo baixo por quê?
o saldo que caiu é o da Sueli
mudou o saldo da pessoa que senta do meu lado
Renan aqui do lado perdeu dinheiro no vale
pergunto pela Ivone: saldo caiu por quê?
por que o do meu cunhado zerou, o saldo?
meu saldo não, o do Igor, por que caiu?
explica o saldo do CPF final 09
o motorista ficou com menos vale
ela tá sem saldo
saldo dele caiu
o que mudou no vale das meninas do caixa?
a pessoa ao lado tem menos saldo
minha avó perdeu dinheiro do vale
o saldo de quem saiu da empresa mudou?
Zilda: vale menor hoje
olha o saldo do meu amigo, caiu
o benefício do meu sobrinho diminuiu
o saldo dos outros também caiu?
por que caiu o vale de fulano?
meu saldo no aplicativo do banco caiu
a parcela aumentou
minha bateria caiu rápido
meu saldo de milhagem diminuiu
minha pontuação baixou
dinheiro emprestado sumiu
o condomínio subiu
meu saldo de chamadas acabou
o crédito estudantil mudou
meu seguro aumentou
o vale brinde sumiu
meu saldo devedor aumentou
a cotação caiu
o saldo da vaquinha caiu
minha comissão veio menor
meu saldo de abonos mudou
o cashback não caiu
o saldo da loja virtual sumiu
meu imposto aumentou
minha carteira de ações caiu
oi, percebi que o saldo do Heitor caiu bastante
bom dia, o vale da minha nora estava com 210 e agora mostra 95
será que descontaram algo do saldo do porteiro?
o pai da Lívia está sem saldo
o saldo mudou, mas não é o meu
tem um rapaz aqui com menos saldo, por quê?
a moça da limpeza perdeu dinheiro no vale
o saldo de um conhecido sumiu
meu saldo está certo, o da minha irmã é que caiu
e o saldo do Wesley, por que mudou?
Priscila tinha mais saldo ontem
quem mais ficou com menos saldo?
o saldo do titular do cartão 5521 caiu
ele mudou o saldo?
o saldo dos dois caiu
por que os dois ficaram sem saldo?
o saldo de três deles mudou
ficou sem saldo a Nair
o último ficou sem saldo
as duas estão com menos saldo
meu saldo na corretora caiu
o saldo de estoque diminuiu
meu saldo de carbono mudou
o dinheiro da herança sumiu
meu vale combustível mudou de preço
a mensalidade aumentou
meu crédito imobiliário mudou
saldo de votos caiu
saldo migratório diminuiu
meu saldo de pontos da carteira de motorista caiu
o saldo comercial do país mudou
meu dinheiro investido caiu
cadê o dinheiro que emprestei?
meu saldo no cassino zerou
minha verba de viagem diminuiu
minha pensão caiu
o saldo do pedágio acabou
o dinheiro da minha passagem sumiu
saldo de minutos diminuiu
o reajuste veio menor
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
PEOPLE = """
Ana João Marcos Bruno Caio Aldo Valdo Saulo Vera Rosa Dora Carla Júlio Marco Domingos Abril
Maia Leal Sol Luz Ravi Dino Benício Socorro Aurora Glória Gil Zé Natal Reis Costa Prado chefe
gerente filha mãe irmão colega vizinha cliente estagiário esposa sogra setor equipe time turma
filial menor caçula rapaz senhora fulano pessoal outro novo antigo último primeiro mesmo 512
""".split()
TOPICS = """
banco luz água celular internet férias horas folgas dias pontos milhas FGTS INSS salário
poupança aluguel ônibus metrô bilhete jogo loja fatura limite conta boleto pix gás transporte
presente plano seguro crédito débito salarial devedor
""".split()


@pytest.mark.parametrize("question", OWN)
def test_own(question: str) -> None:
    assert balance_question(question) == BalanceQuestion.OWN


@pytest.mark.parametrize("question", NOT_COVERED + NEVER)
def test_never_shows_the_statement(question: str) -> None:
    assert balance_question(question) != BalanceQuestion.OWN


@pytest.mark.parametrize("question", LOOKUP + ["meu extrato", "quero ver meu extrato"])
def test_lookup_is_guided(question: str) -> None:
    assert balance_question(question) == BalanceQuestion.GUIDE


@pytest.mark.parametrize("person", [*PEOPLE, *(name.lower() for name in PEOPLE)])
@pytest.mark.parametrize(
    "form",
    [
        "o saldo d{o} {x} caiu",
        "{x} ficou sem saldo",
        "{x}: o saldo sumiu, por quê?",
        "o saldo caiu, é d{o} {x}",
        "o vale que é d{o} {x} diminuiu",
        "o que aconteceu com o saldo que {o} {x} tem?",
        "{o} {x} está com menos dinheiro no vale",
        "esse {x} ficou com menos saldo",
        "meu saldo não, o d{o} {x}, por que caiu?",
        "meu {x} está sem saldo",
    ],
)
def test_no_person_gets_the_statement(form: str, person: str) -> None:
    for article in "oa":
        question = form.format(x=person, o=article)
        assert balance_question(question) != BalanceQuestion.OWN, question


@pytest.mark.parametrize("topic", TOPICS)
@pytest.mark.parametrize(
    "form",
    [
        "meu saldo de {x} caiu",
        "meu saldo no {x} caiu",
        "o dinheiro d{o} {x} sumiu",
        "minha conta de {x} aumentou",
        "o valor d{o} {x} subiu",
        "meu {x} diminuiu",
        "cadê meu dinheiro d{o} {x}?",
    ],
)
def test_no_other_topic_gets_the_statement(form: str, topic: str) -> None:
    for article in "oa":
        question = form.format(x=topic, o=article)
        assert balance_question(question) != BalanceQuestion.OWN, question


def test_the_suggested_question_works() -> None:
    suggested = BALANCE_GUIDE.rsplit("pergunte: ", 1)[1]
    assert balance_question(suggested) == BalanceQuestion.OWN


@pytest.mark.parametrize(
    "piece", ["saldo ", "era ", "por que ", "nao ", "meu saldo do ", "ter ", "tinha vale ", "a "]
)
def test_long_input_is_fast(piece: str) -> None:
    start = time.perf_counter()
    balance_question((piece * 500)[:500])
    assert time.perf_counter() - start < 0.25
