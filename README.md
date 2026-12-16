# Benefits Intelligence

Uma recusa pode não aparecer no extrato. Esta demonstração explica a tentativa registrada pelo [Java](https://github.com/jotape12-Dev/beneficios-api) e permite investigar sinais agregados de uma rede fictícia. A FastAPI consulta o Java como titular, seleciona evidências e cita regulamentos sintéticos. O painel local tem autenticação própria. O [cliente iOS](https://github.com/jotape12-Dev/beneficios-ios) fica em outro repositório e é opcional para a demo HTTP.

[Descoberta M0](docs/discovery.md) · [Decisões](docs/decisions-m0.md) · [Operação e falhas](docs/runbook.md) · [Validação e limites](docs/product-validation.md)

![Simulador iOS e demo local com recusa por saldo, escolha entre tentativas, falta de evidência e alternativas por bairro](docs/evidence/demo.gif)

O GIF reúne capturas reais do simulador iOS (`36e59f2`, M7) e trechos de uma execução de `make demo-full`. Os dados são fictícios. A busca por bairro mostra exemplos de lojas diferentes no app e no terminal.

## Estado por fase

O serviço Python está em [benefits-intelligence](https://github.com/jotape12-Dev/benefits-intelligence) (privado). **As mudanças desta entrega no [Java](https://github.com/jotape12-Dev/beneficios-api) e no [iOS](https://github.com/jotape12-Dev/beneficios-ios) ainda não foram publicadas nesses repositórios.** Para reproduzir a integração, use clones locais com as revisões necessárias.

| Fase | Disponível localmente | Limites |
|---|---|---|
| Diagnóstico (M0–M4) | Contrato de tentativas, Java integrado, explicação com regras, busca de políticas e modelo local opcional | O [test-v5](evals/results/test-v5-f48e0af/VERDICT.md) simula o Java. Persistem falhas de recuperação e interpretação. |
| Rede (M5–M6) | Detector em lote, relatos agrupados, painel com revisão humana e alternativas por bairro | Rede sintética. O alerta não altera a elegibilidade da loja. |
| iOS (M7) | Tentativas, diagnóstico progressivo e alternativas demonstrados em simulador | Mapa da área sem pinos individuais. VoiceOver ponta a ponta e localização real concedida ainda sem verificação. |

## Instalação e demo completa sem serviço pago

Em macOS ou Linux, use Python 3.15, JDK 17, Git, Make, Docker e Compose v2 com `up --wait`. O Makefile procura `docker compose`, depois `.venv/bin/docker-compose` ou `docker-compose` no PATH. A primeira instalação precisa de rede. Use somente dados fictícios.

A demo requer um clone completo da main com o detector fixado em `6faa597`. Confira com `git cat-file -e '6faa597^{commit}'`. Se faltar, obtenha o histórico completo da main. Um ZIP não inclui os objetos Git.

Aponte `JAVA_API_CLONE` para um clone local que contenha a revisão M1 `dbc956c`. O Maven Wrapper compila uma exportação temporária desse commit. Mantenha os exports no mesmo terminal até desligar.

```sh
export JAVA_API_CLONE=../beneficios-api
export JAVA_API_REF=dbc956c JAVA_DATASET=demo
export AI_MODE=rules
git -C "$JAVA_API_CLONE" cat-file -e "$JAVA_API_REF^{commit}"
make install
make doctor
make test
make demo-full
curl -fsS http://127.0.0.1:18000/health/ready
```

O alvo prepara a fila, sobe os serviços, cria as tentativas, compara o estado financeiro antes e depois das leituras e consulta alternativas por bairro. Abra [o painel](http://127.0.0.1:18000/ops) e siga o [roteiro M6](docs/demo-m6.md). Quando terminar, execute `make down`. Se já houve descarte de alerta, use um projeto novo conforme o [runbook](docs/runbook.md).

Para testar apenas diagnóstico, execute `make up`, `make seed` e `make demo` em sequência. Esses comandos dispensam o histórico do detector. O Java ainda requer seu próprio clone. O modo padrão `rules` dispensa chave e modelo. `replay` simula respostas locais.

## Como ligar o modelo local

Use Ollama no host com `qwen2.5:7b-instruct` já instalado. Confira com `ollama list`. O ambiente Docker precisa resolver `host.docker.internal` e alcançar a porta local do Ollama. Mantenha o serviço em rede privada. No mesmo terminal, depois da demo por regras, execute

```sh
export AI_MODE=live ENABLE_LOCAL_LIVE_MODEL=true LIVE_EXPLANATION=false
export ALLOW_OLLAMA_DOCKER_HOST=true
export OLLAMA_BASE_URL=http://host.docker.internal:11434
export ENABLE_STREAMING=true ENABLE_MERCHANTS=true OPS_ALERTS_FILE=/ops-input/m6.jsonl
make up
```

O transporte só admite loopback por padrão. A autorização adicional libera exclusivamente o endereço Docker acima. Dentro do contêiner, `127.0.0.1` aponta para o próprio contêiner. O modelo recebe a pergunta sanitizada para classificar intenção. O servidor mantém a explicação financeira determinística.

Consulte uma tentativa como colaborador e confira `mode=LIVE` e `realModelStages=["intent"]`. Veja também `lastModelResult` no [health](http://127.0.0.1:18000/health/ready). O [runbook](docs/runbook.md) detalha a contingência e a volta para regras. Os scripts de demo financeira verificam explicitamente `RULES`, por isso use `make up` para ativar live.

## Evidência e limites

No [test-v5](evals/results/test-v5-f48e0af/VERDICT.md), com Java simulado, **o modo padrão (`rules`) corresponde à coluna B**, com regras e busca textual. Ficou abaixo das metas de recuperação (Hit@3 de 76%, meta de 90%) e de intenção (Macro-F1 de 0,491, meta de 0,85). Com modelo local, C atingiu Macro-F1 de 0,860 e Hit@3 de 84%. A fidelidade financeira foi 21/21 em todas as variantes.

A dificuldade com perguntas de política vai além do saldo. Na [conferência independente da Mira](docs/reviews/review-final-a384c38.md), fora do test-v5, o modo padrão respondeu a 5/12 perguntas. Sobre saldo, pode pedir seleção indevida. Em live, pode citar a regra de categoria. Veja [QA-T1 e QA-T2](docs/qa/qa-m6-citacoes-trilho.md).

Na [classificação de relatos (D15)](docs/decisions-m0.md), o Macro-F1 foi 0,688 no teste (52/78 acertos) e 1,000 no desenvolvimento (66/66 acertos). As sugestões exigem revisão humana. Não há validação de impacto comercial. Veja os [limites da avaliação](docs/product-validation.md).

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
`ENABLE_STREAMING=false` continuam como padrões do Compose. O alvo gera e valida a fila M6 antes de subir os serviços. Requer o commit do detector indicado em `scripts/prepare_ops.sh`. Em vez da sequência seed/demo, execute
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

`make test` executa Ruff, mypy estrito e pytest em `tests/unit`, `tests/m5`,
`tests/m6` e `evals`. O Ruff e o mypy ainda não cobrem `evals/`. Com Docker ativo:

| Alvo | O que cobre |
|---|---|
| `make test-db` | PostgreSQL temporário com pgvector: integração da busca, migrações em banco limpo e reaplicação, vigência e paridade API x executor (variante B) |
| `make eval-offline` | Avaliação determinística do split dev (A, B e C em replay) |
| `make mutation-check` | Executa o produto (B) no dev, troca a categoria da fixture do cenário A e, depois, a versão da seção 2.1 numa cópia do corpus. Confere que as duas mudanças são detectadas, que o repositório não mudou e que a reversão reproduz a base. Exige piso na base (fidelidade, Hit@3 e cobertura de fonte em 100% no dev), então uma perda de fonte no corpus ou na busca reprova o alvo e a CI. Grava o resultado agregado em `evals/results/mutation-check/summary.json` |
| `make ci` | Os quatro alvos acima, na ordem da CI |

`evals/run_mutation_check.py` continua como autoteste do avaliador: ele adultera predições, não o produto.

A CI (`.github/workflows/python.yml`) roda `make test`, `test-db`, `eval-offline`
e `mutation-check`, além da saúde com `up-python`. Ficam fora dela:

- `test-integration`, `demo` e `demo-full`, porque exigem o clone Java M1 (`dbc956c`), que não está publicado;
- `eval-live`, a paridade C e o E2E de política (`POLICY_E2E`), porque exigem Ollama com um modelo de 4,7 GB;
- o iOS, que exige macOS e Xcode.

## Avaliação de desenvolvimento

Após `make install`, com Docker ativo, execute `make eval-offline`. A primeira execução pode baixar a imagem de PostgreSQL com pgvector fixada no Compose. O alvo funciona sem a stack da demo, sem Java e sem Ollama.

Os dois alvos usam **somente o split `dev`** e simulam o Java com cenários fictícios. Cada execução cria seu próprio PostgreSQL em memória, publica uma porta temporária em loopback e remove o contêiner ao terminar, inclusive ao receber SIGTERM, SIGHUP ou Ctrl-C. SIGKILL impede a limpeza automática. A aplica regras, B acrescenta busca textual real no banco e C acrescenta o adaptador de modelo.

| Comando | Variante C | Diretório de saída |
|---|---|---|
| `make eval-offline` | Replay de respostas sintéticas versionadas, sem inferência real | `evals/results/dev-offline/` |
| `EVAL_LIVE=1 make eval-live` | Ollama local para intenção, com mensagem financeira determinística | `evals/results/dev-live/` |

O alvo live vem desativado. Para autorizá-lo, use o comando da tabela com `qwen2.5:7b-instruct` instalado e Ollama acessível em `http://127.0.0.1:11434`. O executor roda no host. Se nenhuma inferência real for bem-sucedida, o comando falha. Alguns cenários simulam falhas do modelo deliberadamente.

Cada diretório recebe `summary.json` e `report.md`, substituídos na próxima avaliação desse modo. Consulte o recorte por modo efetivo para distinguir contingência e inferência. O relatório offline omite horário de geração e latência para permitir comparação determinística.

**O replay offline não mede a qualidade do modelo.** Na [revisão de `fef0711`](docs/reviews/review-docs-final-bc19436.md), C entrou em contingência em 26/30 casos de desenvolvimento. Os resultados de qualidade de C repetiram os de B. Use o replay para verificar a integração e o modo live para avaliar a contribuição do modelo. Para resultados do teste congelado, consulte os [vereditos e limitações](docs/product-validation.md).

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
desconhecidos. No modo padrão não há envio ao modelo. A telemetria INFO aceita apenas ID de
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
`OUT_OF_SCOPE_OR_UNSAFE` mesmo quando a pergunta é pertinente.
