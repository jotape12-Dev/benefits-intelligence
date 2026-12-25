# Reprodução da demo em um comando

> Registro de 21/12/2026, com o Java em `42f0ddb`. A revisão fixada hoje é `f185f8faa014c384900ea3f57f84c7446dbc758c`.

Em 21/12/2026, a main pública do Java estava em `42f0ddb1ae07a419483434d73e6969671740432f`. O PR #1 foi integrado em `b4c9c0515bb6b8cc100f38ea2e10e5347854fb2b`. A API pública do GitHub confirmou que a revisão fixada está um commit à frente desse merge, sem commits atrás. A revisão contém `V9__purchase_attempt_evidence.sql` e o controlador `/carteiras/me/tentativas`.

Execute `make demo` na raiz do BI. `make demo-local` é um alias. O bootstrap aceita Python 3.9 ou superior para conferir a máquina e exige Python 3.15 com venv/pip para executar o projeto. Também exige Git, Make, JDK 17 e Docker acessível com Compose 2 ou superior e `up --wait`. Ele não instala ferramentas de sistema. Se faltar algo, informa o requisito. A instalação inicial baixa dependências, imagens e os repositórios públicos.

O Java fica em `.local/java`, ignorado pelo Git. Cada execução busca a revisão fixada e exporta o código para compilação, sem depender de branch antiga ou de `JAVA_API_CLONE` manual. Um diretório preexistente que não seja clone da origem esperada é recusado e preservado. As variáveis de execução fixam `AI_MODE=rules` e desligam o modelo live. O detector permanece em `6faa597fc39b5284b1c95e821df2cea4f6921c92`; quando falta no checkout, só o objeto necessário é buscado em `.local/detector.git`. A revisão do detector não foi alterada.

A verificação foi feita numa pasta nova em `/Users/jotape/Documents/evolucao/vitral/demo-final-limpa`, copiando o código sem `.git`, `.local` ou `.venv`. Foram usados Python 3.15.3, JDK 17, Docker no Colima e `docker-compose` 5.8.1. Foi necessário instalar Compose nesta máquina e selecionar o socket do daemon já existente. Caches globais de dependências e imagens não foram apagados. Portanto, esta evidência verifica pasta limpa, não máquina sem caches.

Comando executado nessa pasta, com portas locais livres

```sh
export PATH=/opt/homebrew/bin:$PATH
export DOCKER_HOST=unix:///Users/jotape/.colima/default/docker.sock
API_PORT=18783 JAVA_PORT=18784 make demo
```

A seleção do socket é específica desta máquina. Em uma instalação Docker já configurada, basta `make demo`. Não houve export manual das variáveis Java nem acesso à instância hospedada.

Trechos da saída da execução concluída com código zero

```text
Pré-requisitos OK. Python 3.15, JDK 17, Git, Make e Docker Compose v2.
Java da main fixado em 42f0ddb1ae07a419483434d73e6969671740432f
Projeções A–G e L conferidas pelo Java.
A EXPLAINED DECLINED CATEGORY_MISMATCH VIEW_ELIGIBLE_CATEGORY saldos, extrato e 8 tentativas inalterados
B EXPLAINED DECLINED INSUFFICIENT_FUNDS VIEW_WALLET saldos, extrato e 8 tentativas inalterados
C STATUS_ONLY PENDING_CONFIRMATION - OPEN_OFFICIAL_FLOW saldos, extrato e 8 tentativas inalterados
D STATUS_ONLY APPROVED - VIEW_RECEIPT saldos, extrato e 8 tentativas inalterados
E STATUS_ONLY REVERSED - VIEW_RECEIPT saldos, extrato e 8 tentativas inalterados
F NEEDS_SELECTION - - SELECT_ATTEMPT saldos, extrato e 8 tentativas inalterados
G INSUFFICIENT_EVIDENCE - - REVIEW_SUPPORT_DRAFT saldos, extrato e 8 tentativas inalterados
L STATUS_ONLY APPROVED - VIEW_RECEIPT saldos, extrato e 8 tentativas inalterados
HTTP 429 com requestId. Nova leitura em 59 s.
before OK. Saldos, extrato e 8 tentativas conferidos. Versão 1
Demo conferida em modo regras, sem Ollama.
Painel http://127.0.0.1:18783/ops
Para derrubar preservando os volumes: python3 scripts/demo_local.py --down
```

Além das verificações da demo, o painel respondeu HTTP 200. A revisão na etiqueta do contêiner Java coincidiu com o SHA fixado e a consulta à tabela Flyway retornou `9|t`, confirmando a aplicação da V9 nessa stack. O comando `python3 scripts/demo_local.py --down` concluiu com código zero e removeu os contêineres e as redes do checkout, preservando os volumes.

`make test` passou com Ruff, mypy e `496 passed, 9 skipped`. Os testes novos verificam mensagens para Git e Compose ausentes e preservação de diretório Java preexistente. O teste antigo que exigia histórico Git completo foi substituído por uma verificação de falha clara antes de buscar qualquer objeto quando falta a venv. A execução sem `.git` acima verifica a obtenção automática do detector.

Os dados são fictícios. A verificação compara os snapshots financeiros e as tentativas antes e depois das consultas. Não demonstra qualidade de IA, funcionamento do app iOS, desempenho sob carga ou comportamento em outras máquinas. A demo conserva os limites e os resultados de avaliação existentes do produto. Nenhum arquivo de `app/` ou `evals/` foi alterado. Nenhuma implantação foi executada.


## O que a demo executa na sua máquina

O script executa o Maven Wrapper exportado da revisão Java fixada, no host e com as permissões do usuário. Ele baixa o Maven e executa o build de código de outro repositório. O wrapper e as dependências Maven usam `~/.m2`, fora deste checkout. A configuração fixada aponta para Maven 3.10.2 e não contém `distributionSha256Sum`.

Verifiquei no `mvnw` dessa revisão que há suporte à propriedade `distributionSha256Sum` e validação por `sha256sum` ou `shasum` quando ela está preenchida. Fixá-la é tecnicamente possível, mas exige um checksum de distribuição verificado e uma revisão explícita da configuração do build. Nenhum checksum foi presumido, nenhuma validação desse download foi alegada e não houve alteração do wrapper ou do repositório Java neste delta. Fixar o SHA Git não equivale a fixar o conteúdo de todos os downloads do Maven.

O comando instala dependências na `.venv`, usa caches locais de pacotes e cria contêineres, redes e volumes Docker. Expõe o BI em `127.0.0.1:18000` e o Java em `127.0.0.1:18080` por padrão. As portas podem ser trocadas com `API_PORT` e `JAVA_PORT`. O desligamento preserva os volumes.

## Alcance da revisão

A Mira aprovou com ressalvas e reproduziu a demo em pasta limpa, uma segunda execução sem reclonar, desligamento preservando volumes e falhas de pré-requisitos. Isso não significa que tenha repetido os 496 testes registrados pelo autor. A execução ponta a ponta foi verificada em macOS. Linux e máquina sem caches não foram verificados. O bootstrap foi iniciado em Python 3.15; em Python 3.9 só se executou `--help`, sem validar o fluxo completo.

No delta de testes, foram acrescentados casos para Compose sem `--wait`, ajuda de Compose que falha, versão antiga de Compose, remoto Java divergente, Python sem a versão exigida, versões de java/javac incompatíveis e o caminho `--down` sem instalar ou clonar. Duas mutações executadas em cópias temporárias, retirando a exigência de `--wait` e ignorando a origem divergente, foram mortas pela suíte específica, ambas com falhas de asserção e código 1 do pytest.

Após o delta, `make test` passou com Ruff, mypy e `505 passed, 9 skipped`. A suíte específica do bootstrap teve 12 testes aprovados. Não há alvo `make lint` na main consultada; o lint executado é o Ruff incluído em `make test`. Não foi repetido o ponta a ponta neste delta de testes e documentação.
