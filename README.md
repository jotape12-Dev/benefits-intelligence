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

Testado em macOS; Linux não verificado. Use Python 3.15, JDK 17, Git, Make, Docker e Compose v2 ou superior com `up --wait`. A instalação inicial requer rede. Máquina sem caches e execução completa do bootstrap em Python 3.9 não foram testadas; em 3.9, verificou-se apenas `--help`.

Na raiz do BI, execute

```sh
make demo
```

O comando valida os pré-requisitos, instala a venv com dependências travadas, obtém o Java público em `.local/java`, compila e sobe a stack local em `AI_MODE=rules`, sem Ollama. Em seguida gera os dados fictícios e compara saldos, extrato e tentativas antes e depois das consultas. Se faltar um pré-requisito, informa o componente e como corrigir. O daemon Docker deve estar acessível pelo contexto ou `DOCKER_HOST` configurado na sua máquina.

O Java usado é a revisão da **main** `42f0ddb1ae07a419483434d73e6969671740432f`, que contém a migração V9 e `/carteiras/me/tentativas`. O PR #1 foi integrado em `b4c9c0515bb6b8cc100f38ea2e10e5347854fb2b`. Não é preciso clonar a branch antiga ou exportar `JAVA_API_CLONE`. A revisão é fixa para reprodução, não acompanha automaticamente futuros commits da main.

O detector continua fixado em `6faa597fc39b5284b1c95e821df2cea4f6921c92`. Se o objeto não existir no checkout, o comando o busca no repositório público em `.local/detector.git`. Assim, clone raso ou código extraído sem histórico Git também podem iniciar a demo, com rede disponível na preparação. Os clones auxiliares, dependências e arquivos locais ficam ignorados pelo Git.

Com o limite padrão de **10 requisições por minuto**, a verificação pode receber HTTP 429 e aguardar 60 segundos. Abra o [painel local](http://127.0.0.1:18000/ops) e siga o [roteiro](docs/demo-m6.md). Ao terminar

```sh
python3 scripts/demo_local.py --down
```

Esse comando derruba somente a stack do checkout e preserva seus volumes. Também é possível usar `make down`. Para instâncias simultâneas, escolha portas livres por `API_PORT` e `JAVA_PORT`. A primeira execução requer rede para repositórios públicos, dependências e imagens. O teste de reprodução e suas limitações estão em [demo em um comando](docs/demo-um-comando.md).

### O que a demo executa na sua máquina

O Maven Wrapper do Java baixa o Maven e compila o código Java no host, com as permissões do usuário. Ele usa caches em `~/.m2`, fora deste repositório. A revisão fixada não define `distributionSha256Sum`, portanto o download da distribuição Maven não tem checksum fixado pelo projeto. O wrapper suporta essa propriedade, mas ela não foi acrescentada nem houve alteração do repositório Java. A revisão Git fixa o código do build, sem fixar por si o conteúdo de todos os downloads.

A demo também instala dependências Python na `.venv`, baixa imagens e cria contêineres e volumes Docker. As portas padrão são `127.0.0.1:18000` para o BI e `127.0.0.1:18080` para o Java; `API_PORT` e `JAVA_PORT` permitem escolher outras portas. Veja as [condições e limitações da reprodução](docs/demo-um-comando.md).

## Como ligar o modelo local

`make demo` roda em `rules` e não usa nenhum modelo. Para o modo live, instale no Ollama do host o `qwen2.5:7b-instruct` (intenção) e o `embeddinggemma:300m` (busca) com `ollama pull`. Confira com `ollama list`. A stack não baixa modelos. Sem o segundo, a busca de normas volta a ser só textual e registra a contingência `embedding_unavailable`. Para dispensá-lo, use `ENABLE_SEMANTIC_SEARCH=false`. O ambiente Docker precisa resolver `host.docker.internal` e alcançar a porta local do Ollama. Mantenha o serviço em rede privada. No mesmo terminal, depois da demo por regras, execute

```sh
export AI_MODE=live ENABLE_LOCAL_LIVE_MODEL=true LIVE_EXPLANATION=false
export ALLOW_OLLAMA_DOCKER_HOST=true
export OLLAMA_BASE_URL=http://host.docker.internal:11434
export ENABLE_STREAMING=true ENABLE_MERCHANTS=true OPS_ALERTS_FILE=/ops-input/m6.jsonl
make up
```

O acesso ao host exige a autorização acima. Confira `realModelStages=["intent"]` na resposta e `lastModelResult` no [health](http://127.0.0.1:18000/health/ready). Use `rules` em `demo-full`.

## Verificação

Na verificação local original do autor deste PR, 496 testes passaram e 9 foram pulados. A Mira reproduziu parte da verificação, incluindo a demo limpa, repetição, desligamento e falhas de pré-requisitos; essa revisão não é uma reprodução independente dos 496 testes. Com Docker, `make ci` reúne `make test`, `make test-db` (PostgreSQL temporário), `make eval-offline` (replay) e `make mutation-check`.

`make mutation-check` exige **100% de fidelidade, Hit@3 e cobertura de fonte** na execução de referência de B em desenvolvimento. Uma queda nessas métricas reprova o alvo e a CI. O teste altera a categoria do cenário A e a versão da seção 2.1 em cópias, confere a detecção das duas mudanças e verifica se a reversão reproduz a base. O [resultado agregado](evals/results/mutation-check/summary.json) vale para esse conjunto. Tanto o replay quanto `EVAL_LIVE=1 make eval-live` (Ollama) usam apenas o conjunto de desenvolvimento.

[Descoberta](docs/discovery.md) · [Operação e falhas](docs/runbook.md) · [Rotas, testes e limites](HANDOFF_BENEFITS_INTELLIGENCE.md)

## Licença

[MIT](LICENSE). Projeto de estudo com dados fictícios, sem garantia.
