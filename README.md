# Benefits Intelligence · diagnóstico local M2

A API FastAPI consulta as tentativas autorizadas do colaborador no Java e
explica a decisão registrada. O modo RULES usa mensagens fixas, sem provedor.
Use somente usuários e valores fictícios nesta stack.

## Reprodução com M1

Requisitos para macOS ou Linux com Python 3.15, JDK 17, Git, Make, Docker,
Compose v2 com `up --wait` e um clone local da API Java com o commit abaixo.
O Makefile prefere `docker compose` e aceita `docker-compose` em `.venv/bin`
ou no PATH. A primeira instalação precisa de rede. O Maven Wrapper roda
em uma exportação temporária do commit, sem editar o clone ou usar seu JAR.

```sh
export JAVA_API_CLONE=../beneficios-api
export JAVA_API_REF=dbc956c
export JAVA_DATASET=demo
make install
make doctor
make test
make up
make seed
make demo
make demo-full
make down
```

Mantenha os três exports no mesmo shell, inclusive para desligar. Use o
caminho do seu clone de M1. A referência aceita 7 a 40 dígitos hexadecimais
e deve resolver para um commit local. A revisão M1 testada foi
`dbc956cac57fbeabf421d65f5d1601acfbda42ca`. Sem os exports, o padrão é
`../beneficios-api` em `dbc956c`. O clone precisa conter a revisão selecionada.
Quando M1 entrar na main de beneficios-api, atualize `JAVA_API_REF` no
Makefile, no exemplo e em scripts/build_java.py para o commit integrado.
Merge e publicação remotos dependem de autorização do usuário.
Para M0, selecione explicitamente `JAVA_API_REF=f36ead7`. Nessa base, `make seed-financial`
exercita operações reais e `seed` e `demo` falham por ausência de tentativas.

Execute `doctor` antes de subir. As portas locais padrão são 18000 (Python)
e 18080 (Java). Ajuste `API_PORT` e `JAVA_PORT` no ambiente ou em `.env`.
O clone iOS é opcional. Os dois PostgreSQL ficam em redes internas sem
publicação de portas. O Java usa Flyway local. O PostgreSQL do Python
habilita pgvector no primeiro boot. O Compose aguarda os quatro serviços.
`GET /health/live` indica processo ativo e `GET /health/ready` verifica pgvector
e o Java com GET público em /v3/api-docs, sem credencial ou redirecionamento
e com prazo de um segundo. Sem o Java, a prontidão retorna HTTP 503.
`make up-python` sobe só Python e seu banco para a CI, usando liveness no Compose.

O projeto Compose deriva do caminho do checkout. O volume financeiro é
separado por projeto, referência e dataset. Preserve os arquivos de segredo
em `.local/`. `make down` encerra os contêineres e preserva os volumes.

## Cenários locais

O seed usa os endpoints oficiais do Java e confere saldos e extrato.
Só o script financeiro consulta o código sintético de confirmação. O serviço
Python não tem essa rota em sua porta Java. O script deriva os destinos das
portas de loopback do Compose e recusa URLs externas. Não imprime tokens,
códigos, extratos, chaves de idempotência ou identificadores pessoais.

| Caso | Prova local |
|---|---|
| A | Compra de R$ 82 na carteira de alimentação recusada por categoria |
| B | R$ 24 na decisão, crédito posterior de R$ 100, motivo histórico preservado |
| C/D | Pendência de R$ 200, replay 202, confirmação 201 da mesma tentativa e uma nova pendência para observar C |
| E | Compra de R$ 50 seguida de estorno |
| F | R$ 81 em duas tentativas no mesmo dia, com seleção obrigatória |
| G | R$ 81,01 sem correspondência, com rascunho revisável |
| L | Reenvio da compra de R$ 82 com a mesma chave, conflito 409 por alteração de valor e apenas um débito |

F e G usam valores distintos para não misturar cenários no mesmo dia.
`make demo` compara saldos, extrato completo e projeções das oito tentativas
antes e depois de cada diagnóstico. Para a demo completa, execute `make demo-full`.
O alvo sobe a mesma stack e configura explicitamente `ENABLE_MERCHANTS=true`,
`ENABLE_STREAMING=true` e `OPS_ALERTS_FILE=/ops-input/m6.jsonl` para a API.
Ele executa seed, cenários de diagnóstico e verificações de operações, inclusive
alternativas por bairro e busca sem GPS. `ENABLE_MERCHANTS=false` e
`ENABLE_STREAMING=false` continuam como padrões do Compose. O alvo gera e valida a fila M6 antes de subir os serviços. Requer o checkout
local de referência do detector M5 indicado em `scripts/prepare_ops.sh`. Em vez da sequência seed/demo, execute
`make test-integration` para incluir verificações de acesso (H), paginação
e eventos de D e L. O limite padrão de dez leituras de negócio por usuário
a cada minuto pode exigir esperar 60 segundos entre duas execuções da demo.

Repetir `seed` na mesma base confere a assinatura do estado financeiro sem
repetir créditos ou compras. Se a execução for interrompida, o estado divergir
ou a pendência expirar (5 minutos), use outro `JAVA_DATASET` e repita
`make up`. Para testar separadamente as duas falhas de confirmação de D10
e a ausência de saldo histórico (J1), use um dataset vazio exclusivo.

```sh
export JAVA_DATASET=confirmacao1
make up
make test-confirmation
make down
```

## Verificação

`make install` cria o venv com `python3 -m venv .venv` e instala as versões
diretas e transitivas de `requirements.lock` e `requirements-dev.lock`, com
verificação SHA-256. A imagem usa apenas o primeiro. Para renovar, use
`pip-tools==7.7.0` em um venv separado. Gere dois arquivos de entrada com
uma dependência por linha a partir de `project.dependencies` e
`dependency-groups.dev` do pyproject. Para cada um, execute
`pip-compile --generate-hashes --strip-extras --no-header --no-annotate --no-emit-index-url --no-emit-trusted-host -o <destino.lock> <entrada.in>`.
Mantenha as versões compartilhadas iguais e valide com instalação limpa.

Para executar o Python fora do Compose, ajuste `DB_HOST`, `DB_PORT`, `DB_NAME`,
`DB_USER` e `DB_PASSWORD_FILE` para um banco de testes com pgvector. A senha
fica em arquivo local. O Compose mantém o banco isolado e os padrões internos.

`make test` executa Ruff, mypy estrito e pytest. A CI local também descreve
um teste de saúde com PostgreSQL. `eval-offline` aguarda
o conjunto de avaliação e o executor. `eval-live` permanece desabilitado.

## Contrato e limites do diagnóstico

Gere `contracts/diagnosis.openapi.json` com `.venv/bin/python -m app.export_contract`.
O teste de contrato compara o arquivo com o esquema gerado e a operação registrada.
`POST /v1/diagnoses` recebe `question`, `locale` (padrão pt-BR) e opcionalmente
`attemptId` ou `filters` com `localDate` (também aceita `date`) em AAAA-MM-DD e `amountCents` inteiro positivo.
Sem seletor, a pergunta ainda é válida. Sem adaptador injetado, a rota retorna 401 sem Bearer, 422 para entrada
inválida e 503 quando seria necessário consultar Java. A leitura autorizada precede a análise da pergunta e o bloqueio de segredos. Não use tokens reais.

As regras em `app/domain/rules.py` recebem somente fatos autorizados. Recusa
confirmada sem motivo permite informar apenas o estado. Sem evento, instante
ou estado confiável, a resposta se abstém. A detecção local de segredos usa
padrões conservadores e pode bloquear números legítimos ou perder formatos
desconhecidos. Não há envio ao modelo. A telemetria INFO aceita apenas ID de
correlação, duração, modo, classe de resultado e quantidade de leituras.

O orquestrador limita cada identidade autenticada por processo, com janela
móvel de 60 segundos. O prazo máximo é de oito segundos e o orçamento de três
leituras inclui autenticação e até uma repetição transitória. A lista usa
janela local convertida para UTC e filtra centavos no Python. Reenvie os
mesmos filtros com `cursor` igual a `candidatesNextCursor` enquanto
`candidatesHasMore` for verdadeiro. Uma página parcial pode não conter
correspondências. Se houver ambiguidade, confirme com o UUID em `attemptId`.
Contradição de valor ou data reconhecida solicita confirmação sem explicar.

`POST /v1/diagnoses/stream` (exige `ENABLE_STREAMING=true`; desligado responde 503)
aceita o mesmo corpo e responde em SSE: `progress` (`requestId`, `stage=CHECKING`) e
depois um único `result`, igual à resposta de `/v1/diagnoses`, ou `error`, igual ao
erro estruturado. O stream só abre após a autorização pelo Java, o limite por usuário
e a guarda de entrada; antes disso, falhas usam o status HTTP normal. Por isso
`progress` não cobre a primeira leitura Java. Fim sem `result` nem `error` significa
conexão interrompida. Desconectar cancela o trabalho pendente; só há leituras, e a
solicitação continua contando no limite.

## Operação da rede e alternativas (M6)

[Roteiro de aceite com detector, teclado e persistência](docs/demo-m6.md).
Exige `ENABLE_MERCHANTS=true`. Desligado, as rotas de dados respondem 503.

O painel separa a triagem dos informativos `INSUFFICIENT_DATA` e `RECENT_ACTIVITY`.
Estes têm `allowedStates: []` e a API recusa revisão com 422 (somente leitura).
Um alerta ativo tem prioridade no nearby. Sem ele, vale o informativo mais recente.
Um lote inválido deixa a fila e as alternativas indisponíveis (503). Valide o
arquivo inteiro com `.venv/bin/python -m scripts.validate_ops --detector CAMINHO`
antes de substituir a entrada.

**Fila operacional.** Painel em `/ops` e rotas `GET /v1/ops/alerts`, `GET /v1/ops/alerts/{id}`
e `POST /v1/ops/alerts/{id}/reviews` (`state`, `version`, `justification`). Usam um token
sintético próprio, lido de `OPS_TOKEN_FILE` (`.local/ops_token`, criado por `make up`);
JWT de colaborador ou RH não é aceito. Versão desatualizada responde 409. Transições:
`OPEN`→`IN_REVIEW`/`DISMISSED`; `IN_REVIEW`→`OPEN`/`CONFIRMED`/`DISMISSED`;
`CONFIRMED`→`IN_REVIEW`/`RESOLVED`; `DISMISSED` e `RESOLVED`→`IN_REVIEW`. Os alertas vêm do
JSONL em `OPS_ALERTS_FILE` (padrão: o exemplo do contrato, não a saída do detector). No
compose, coloque o arquivo em `.local/ops/` e use `OPS_ALERTS_FILE=/ops-input/<arquivo>`.
As revisões ficam em SQLite (`OPS_DB_FILE`), somente por inserção, para uma única instância.
Nenhuma revisão altera cadastro, elegibilidade ou dinheiro.

**Relatos sintéticos.** Com o mesmo operador, `GET /v1/ops/reports` lista a
sugestão automática, os candidatos e o histórico. `POST /v1/ops/reports/{report_id}/reviews`
recebe `version`, `reviewedClass`, `merchantId` e `justification`. Classe e unidade
revisadas ficam na trilha de inserção, sem modificar a sugestão ou o alerta.
Use a unidade original se identificada, uma candidata confirmada ou `null`
para continuar pendente em caso de ambiguidade. Sem candidatos, só cabe
`null`. Versão divergente retorna 409. Texto visível apenas na demo sintética
dev/demo verificada. Consulte [o roteiro](docs/demo-m6.md) e o
[contrato de operações](contracts/operations.openapi.json).

**Alternativas.** `GET /v1/merchants/nearby?category=REFEICAO` com `lat` e `lon` (e `radiusM`,
500 a 5000, padrão 2000) ou `neighborhood`. Exige o JWT do colaborador, validado no Java.
A posição é arredondada a duas casas, a distância sai em faixas de 500 m e nada disso é
registrado; mantenha o log de acesso desligado, pois a posição vai na URL. A unidade sem
sinal vigente aparece como `dados insuficientes`.

`GET /v1/attempts` aceita `from` e `to` com fuso, janela de até 30 dias,
`cursor` opaco e `limit` de 1 a 50 (padrão 20). A lista contém projeções
mínimas sem motivo de confirmação. O diagnóstico detalhado de pendência
usa apenas o último evento para informar falha, sem citar valor de saldo.

Os testes I e K em `tests/integration/test_m3_boundary.py` exigem os módulos
e o corpus da frente M3. Execute-os no checkout integrado com
`.venv/bin/python -m pytest tests/integration/test_m3_boundary.py`.

## Adaptador HTTP Java

`HttpJavaClient(Settings())` implementa a porta sobre os dois GETs de
`contracts/java-attempts.openapi.yaml` (cópia idêntica à aprovada em
`9cf3e42`). A origem vem de `JAVA_API_BASE_URL`, sem caminho, credenciais ou
query. HTTP simples fica restrito a destinos locais conhecidos em ambiente
local. A conexão ignora proxies do ambiente e não segue redirecionamentos.
Somente após sucesso do Java, a aplicação lê o claim `uid` para aplicar o
limite local. A autorização pertence ao Java.

`make up` habilita `HttpJavaClient` com a origem interna fixa
`http://beneficios-api:8080`. Fora da stack, o adaptador permanece desligado
por padrão. Os testes unitários usam o fake e `httpx.MockTransport` com os
exemplos do contrato. A execução integrada usa o Java local.

### Limite da interpretação por regras

O classificador usa um vocabulário calibrado em dev. Uma paráfrase desconhecida pode cair em
`OUT_OF_SCOPE_OR_UNSAFE` mesmo quando a pergunta é pertinente. A revisão independente de Mira
(`docs/review-wire.md`, W-4, em `feat/spec-review`) registrou 3 acertos em 10 paráfrases exploratórias.
Essa amostra pequena fica separada da avaliação congelada e não estima o desempenho em produção.
