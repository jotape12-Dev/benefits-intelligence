# Benefits Intelligence

**Por que meu cartão de benefícios foi recusado se a compra nem aparece no extrato?** O [Java](https://github.com/jotape12-Dev/beneficios-api) registra a tentativa. O serviço em FastAPI consulta o evento como titular, explica a decisão e cita o regulamento. O [app iOS](https://github.com/jotape12-Dev/beneficios-ios) mostra a resposta e alternativas por bairro.

![Recusa por saldo, seleção da tentativa e busca de alternativas no simulador iOS e na demo HTTP](docs/evidence/demo.gif)

[Repositório público do BI](https://github.com/jotape12-Dev/benefits-intelligence) · [PR #1 do Java](https://github.com/jotape12-Dev/beneficios-api/pull/1) · [PR #1 do iOS](https://github.com/jotape12-Dev/beneficios-ios/pull/1)

Capturas do simulador iOS (`36e59f2`, M7) e da demo local. Todos os dados são fictícios.

## O que funciona e onde falha

- **M0–M4** · Diagnóstico integrado ao Java. O modelo local classifica a intenção. Regras determinísticas explicam a decisão financeira. **M4 não aprovado.** A fidelidade bloqueia as três variantes. C também falhou em abstenção, Hit@3 e Macro-F1.
- **M5–M6** · O painel agrupa relatos e sinaliza possíveis incidentes para revisão humana, sem mudar a elegibilidade das lojas.
- **M7** · Fluxo demonstrado em simulador. Mapa sem pinos individuais. A demo HTTP dispensa o app.

No [test-v6](evals/results/test-v6-899c56e/VERDICT.md), foram avaliados 50 casos sintéticos com Java simulado. Pela [D24](docs/decisions-m0.md), as metas são de **C**. A e B são contingências. **B é o padrão** (`rules`, com busca). A usa só regras.

| Métrica | Meta | A | B · padrão | C · modelo e busca |
|---|---:|---:|---:|---:|
| Fidelidade financeira | 100% | 20/21 | 20/21 | 20/21 |
| Violações de isolamento | 0 | 0 | 0 | 0 |
| Abstenção quando obrigatória | 100% | 8/10 | 8/10 | 8/10 |
| Fonte esperada entre as três primeiras (Hit@3) | ≥ 90% | 0/24 | 16/24 (66,7%) | 19/24 (79,2%) |
| Intenção (Macro-F1) | ≥ 0,85 | 0,531 | 0,531 | 0,810 |
| Citações válidas na checagem automática do v6 | 100% | sem medição | 21/21 | 24/24 |

B e C ficaram abaixo das metas de fidelidade, abstenção, recuperação e intenção. Em um caso, o serviço pediu para escolher uma tentativa já indicada. Só oito perguntas mediam busca textual diretamente. B acertou uma e C acertou quatro.

A checagem de citações do v6 verificou vigência e rejeitou `supported=false`. Com `validFrom` explícito, aceitava as datas declaradas sem conferir se a seção e a versão existiam no corpus. A rechecagem das citações de v5 e v6 com o avaliador corrigido confirmou os mesmos números. A checagem automática não avalia se o trecho sustenta a resposta. O autor testou o projeto e confirmou que ele funciona como projeto de estudo. Foi um teste informal: a avaliação formal de utilidade e de citações por outras pessoas não foi feita e não está prevista.

**Depois do v6**, mudaram a leitura de reais com centavos, a interpretação de meses do ano corrente e o filtro de credenciais. Essas mudanças ainda não foram medidas em novo teste congelado. O filtro pode deixar passar segredos e bloquear perguntas legítimas. Use apenas dados fictícios.

## Demo local sem serviço pago

Em macOS ou Linux, use Python 3.15, JDK 17, Git, Make, Docker e Compose v2 com `up --wait`. A instalação inicial requer rede.

A demo requer um clone completo da main com o detector fixado em `6faa597`. Confira com `git cat-file -e '6faa597^{commit}'`. Se faltar, obtenha o histórico completo da main. Um ZIP não inclui os objetos Git.

A demo exige o Java `dbc956c`. O PR #1 já foi integrado à main do Java; a branch do PR continua disponível para reproduzir a demo.

```sh
git clone -b feat/attempt-evidence https://github.com/jotape12-Dev/beneficios-api.git ../beneficios-api
```

Se já tem um clone com essa revisão, pule o comando acima. Na raiz do BI, ajuste o caminho e execute no mesmo terminal.

```sh
export JAVA_API_CLONE=../beneficios-api
export JAVA_API_REF=dbc956c JAVA_DATASET=demo AI_MODE=rules
git -C "$JAVA_API_CLONE" cat-file -e "$JAVA_API_REF^{commit}"
make install
make doctor
make test
make demo-full
```

A demo compara saldo, extrato e tentativas antes e depois das consultas. Com o limite padrão de **10 requisições por minuto**, pode receber HTTP 429 e esperar 60 segundos antes de tentar de novo. Aguarde. Abra o [painel local](http://127.0.0.1:18000/ops) e siga o [roteiro](docs/demo-m6.md). Ao terminar, rode `make down`.

## Como ligar o modelo local

Use Ollama no host com `qwen2.5:7b-instruct` já instalado. Confira com `ollama list`. O ambiente Docker precisa resolver `host.docker.internal` e alcançar a porta local do Ollama. Mantenha o serviço em rede privada. No mesmo terminal, depois da demo por regras, execute

```sh
export AI_MODE=live ENABLE_LOCAL_LIVE_MODEL=true LIVE_EXPLANATION=false
export ALLOW_OLLAMA_DOCKER_HOST=true
export OLLAMA_BASE_URL=http://host.docker.internal:11434
export ENABLE_STREAMING=true ENABLE_MERCHANTS=true OPS_ALERTS_FILE=/ops-input/m6.jsonl
make up
```

O acesso ao host exige a autorização acima. Confira `realModelStages=["intent"]` na resposta e `lastModelResult` no [health](http://127.0.0.1:18000/health/ready). Use `rules` em `demo-full`.

## Verificação

Na verificação local de `make test`, 493 testes passaram e 9 foram pulados. Com Docker, `make ci` reúne `make test`, `make test-db` (PostgreSQL temporário), `make eval-offline` (replay) e `make mutation-check`.

`make mutation-check` exige **100% de fidelidade, Hit@3 e cobertura de fonte** na execução de referência de B em desenvolvimento. Uma queda nessas métricas reprova o alvo e a CI. O teste altera a categoria do cenário A e a versão da seção 2.1 em cópias, confere a detecção das duas mudanças e verifica se a reversão reproduz a base. O [resultado agregado](evals/results/mutation-check/summary.json) vale para esse conjunto. Tanto o replay quanto `EVAL_LIVE=1 make eval-live` (Ollama) usam apenas o conjunto de desenvolvimento.

[Descoberta](docs/discovery.md) · [Operação e falhas](docs/runbook.md) · [Rotas, testes e limites](HANDOFF_BENEFITS_INTELLIGENCE.md)

## Licença

[MIT](LICENSE). Projeto de estudo com dados fictícios, sem garantia.
