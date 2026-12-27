# Benefits Intelligence

> **NÃO APROVADO no test-v8.** O assistente só reconheceu 13 de 38 perguntas sobre saldo, a fidelidade financeira de C ficou em 58/62 e a abstenção em 21/30, e duas credenciais fictícias chegaram ao modelo local. A entrega segue bloqueada em A, B e C. A regra de saldo mudou depois e, numa medição cega à parte, mostrou o extrato em só 18 de 80 perguntas sobre o próprio saldo. [Resultados, falhas e limites](#resultado-do-test-v8-não-aprovado).

**Por que meu cartão foi recusado se tenho saldo e a compra nem aparece no extrato?** Uma recusa não gera débito. O saldo também pode ter mudado desde a tentativa. O [app iOS](https://github.com/jotape12-Dev/beneficios-ios) permite selecionar a compra, e o Benefits Intelligence (BI) consulta o registro do [serviço Java](https://github.com/jotape12-Dev/beneficios-api) para explicar o que aconteceu naquele instante.

[Roteiro de demonstração](docs/roteiro.md) · [Rodar a demo local](#demo-local-sem-serviço-pago) · [Ver três respostas](#três-respostas-da-demo) · [Consultar as rotas](HANDOFF_BENEFITS_INTELLIGENCE.md)

## Os três repositórios

| Repositório | Papel |
|---|---|
| [beneficios-api](https://github.com/jotape12-Dev/beneficios-api) | Java. Guarda o dinheiro: crédito, compra, confirmação, estorno e o registro de cada tentativa. Decide o que é aceito. |
| [beneficios-ios](https://github.com/jotape12-Dev/beneficios-ios) | App de colaborador, caixa e RH. Fala com o Java para operar e com o BI para perguntar. |
| [benefits-intelligence](https://github.com/jotape12-Dev/benefits-intelligence) | Assistente e painel `/ops`. O assistente lê o Java com o token do próprio titular e explica. O painel tem token próprio e mostra histórico sintético; só em `make demo-ciclo` entram contagens do Java por loja e hora (sem pessoa, carteira ou valor) e relatos escritos no app. Nenhum dos dois autoriza nem movimenta dinheiro. |

## De onde vem cada resposta

```mermaid
flowchart TB
    subgraph integrada["Compra e diagnóstico · integração local"]
        ios["App iOS"] -->|Login, compra e extrato| java["Java · beneficios-api"]
        ios -->|Pergunta e tentativa escolhida| bi["BI · FastAPI"]
        bi -->|Consulta autorizada do titular| java
        java -->|Decisão registrada| bi
        normas["Regulamento fictício"] --> bi
        bi -->|Explicação e fontes| ios
    end
    subgraph simulada["Alternativas e operação · dados simulados"]
        lojas["Catálogo fictício"] --> busca["BI · busca por bairro"]
        busca --> opcoes["iOS · alternativas próximas"]
        sinais["Atividade e relatos sintéticos"] --> fila["BI · alertas"]
        fila --> painel["Painel /ops · revisão humana"]
        fila --> busca
    end
```

A demo executa o Java local com compras fictícias. As lojas sugeridas vêm de um [catálogo separado](fixtures/m5/units.json). Em `make demo`, uma compra no Java não alimenta o painel. Em [`make demo-ciclo`](#ver-uma-recusa-virar-alerta), alimenta. Nos dois casos, o alerta não muda a aceitação do cartão.

## O que a IA faz e onde estão os limites

| Pergunta | Resposta |
|---|---|
| O que roda por padrão? | Regras explicam a decisão e a busca textual encontra trechos do regulamento. O modo `rules` dispensa o modelo. |
| O que o modelo local pode fazer? | No [modo opcional](#como-ligar-o-modelo-local), classificar a intenção, ajudar na busca semântica e, se habilitado, escolher a redação entre frases pré-aprovadas. |
| O que fica fora do assistente? | Autorizar ou recusar compras, movimentar saldo, confirmar pagamentos e executar estornos. O rascunho para atendimento fica para o usuário revisar ou descartar. |
| O que não foi medido? | A utilidade para usuários em avaliação formal, e o comportamento com a API HTTP e o Java reais. Qualquer mudança depois do test-v8 não tem melhora comprovada. |

## Três respostas da demo

Consultas a `POST /v1/diagnoses` no modo `rules`, com o [cenário público de demonstração](scripts/scenarios.py), Java local `42f0ddb` e lógica do BI em `d02e22f`. As três respostas vieram sem chamadas a modelo. São exemplos de execução, sem valor de avaliação.

**1. Recusa explicada.** Na tentativa de R$ 82,00 recusada por saldo, o colaborador pergunta “O que aconteceu com a compra?”.

> A compra de R$ 82,00 foi recusada por saldo insuficiente na carteira naquele momento. Saldo na decisão: R$ 24,00.

A resposta usa a decisão registrada e cita a [seção 1.1 sobre saldo](fixtures/policies/beneficios-demo_v1_s1.1_saldo.md). O crédito posterior não muda o motivo da recusa.

**2. Regulamento com citação.** Sem selecionar compra, o colaborador pergunta “Quais são as regras para estorno de compra aprovada?”. A primeira frase da resposta é

> Conforme beneficios-demo v1 §4.1: Uma compra já aprovada e debitada pode ser estornada pelo estabelecimento no fluxo autorizado da plataforma, gerando um lançamento de estorno (`ESTORNO`) vinculado ao identificador da compra original no livro-razão imutável.

A [seção 4.1 do regulamento](fixtures/policies/beneficios-demo_v1_s4.1_estorno.md) descreve a regra geral. A consulta não verifica um estorno específico.

**3. Quando o serviço não sabe.** Com o filtro de R$ 81,01 na data das tentativas da demo, a pergunta é “O que aconteceu com a compra?”.

> Nenhuma tentativa correspondente foi encontrada na consulta.

O resultado `INSUFFICIENT_EVIDENCE` oferece um rascunho para atendimento com a pergunta “O atendimento pode verificar a tentativa relatada?”.

| Recusa explicada no app | Mudança no saldo | Fila do `/ops` |
|---|---|---|
| <img src="docs/screenshots/app-recusa.png" alt="Recusa por categoria com o motivo registrado e a explicação" width="260"> | <img src="docs/screenshots/app-saldo.png" alt="Resposta sobre a mudança do saldo, por carteira" width="260"> | <img src="docs/screenshots/ops-fila.png" alt="Fila de alertas sintéticos em sete colunas" width="420"> |

Capturas de 26/12/2026, da demo local com dados fictícios. São exemplos, não avaliação.

## Por que meu saldo mudou?

Sem escolher uma compra, o colaborador pode perguntar “Por que meu saldo mudou?”. O BI lê o saldo e o extrato no Java com o token dele e responde por carteira, desde o início do dia de 7 dias atrás. Exemplo com valores ilustrativos:

> Suas carteiras desde o início de 17/12:
> Refeição: de R$ 50,00 para R$ 132,00.
> \+ R$ 200,00 em 1 crédito · − R$ 130,00 em 3 compras · + R$ 12,00 em 1 estorno.
> Recusas e compras pendentes não mudam o saldo.

- **Conta:** o saldo inicial é o atual menos os movimentos do período. O texto sai de frases fixas. Nenhum modelo participa, nem em `AI_MODE=live`.
- **Conferência:** o BI lê o extrato, o saldo e de novo o total de lançamentos do extrato. Se algo entrou no meio, repete uma vez. Se ainda não fechar, diz que não foi possível conferir e não mostra valores.
- **Muitos movimentos:** são lidos até 200 lançamentos. Se o período não couber, a resposta diz que a lista está incompleta e não calcula o saldo inicial.
- **Loja:** o Java só tem identificador e categoria. O nome vem do catálogo fictício e aparece com esse rótulo.
- **Privacidade:** saldo e extrato não são gravados, não vão para os logs nem para o modelo.

**Medido no test-v8, e reprovado.** A pergunta foi reconhecida em 13 de 38 casos (nenhuma das 10 indiretas, sem a palavra “saldo”). Quando reconhecida, a resposta saiu correta nos 13 (10 com extrato; 3 informando que não dava para mostrar). Em 1 de 10 perguntas sobre outra pessoa, veio o extrato de quem perguntou. Num estrato à parte de 12 perguntas escritas por IA, o reconhecimento foi 1 de 12. [Veredito](evals/results/test-v8-c97790b/VERDICT.md).

**Depois do test-v8.** A regra de reconhecimento foi reescrita, orientada pelos casos já gastos. **Isso não é melhora comprovada:** só um conjunto novo pode mostrar. [Como funciona, medidas e o que ainda passa](docs/reconhecimento-saldo.md).

**Regra x modelo local (26/12/2026).** Em frases sintéticas novas, a regra mostrou o extrato em **18 de 80** perguntas sobre o próprio saldo. A combinação com um modelo local chegou a 49 de 80, mas entregou extrato em 7 perguntas sobre outra pessoa ou saldo fora do benefício, onde a regra entregou zero. Não passou no critério registrado antes; o produto mantém a regra. Não é um v9. [Método, números e limites](docs/experimento-saldo-modelo.md).

**Limites.** O extrato só aparece quando todas as palavras da pergunta são conhecidas pela regra. Nome, parente, setor, banco ou qualquer termo novo leva à orientação: “Só explico o saldo do seu próprio benefício… pergunte: por que meu saldo mudou?”. Isso reduz o risco de responder sobre a pessoa ou o assunto errado, mas não o elimina, e faz perguntas legítimas e longas receberem a orientação em vez da resposta. Pergunta que a regra nem percebe ser de saldo segue o caminho das tentativas de compra e pode ouvir que nada foi encontrado. O período é sempre o de 7 dias, mesmo que a pergunta cite outro. O extrato não diz por que o RH creditou. Só são lidos dados do titular do token. Gasto por categoria, previsão, conselho e ações continuam fora.

## Compra pendente ou estornada

Sobre a tentativa que o colaborador escolheu, a resposta agora traz o prazo ou o estorno. Exemplos com valores ilustrativos:

> A compra de R$ 200,00 aguarda confirmação. Ela vale até 25/12/2026 às 15:05 (horário de São Paulo). A confirmação é feita em Minha carteira → Confirmações. O assistente não confirma por você.

> A compra de R$ 50,00 foi estornada. O estorno de 25/12/2026 devolveu R$ 50,00 à carteira.

- **Prazo:** vem do Java, com o minuto arredondado para baixo. Se já passou, a resposta não diz que a compra ainda vale. Se falta ou contradiz o estado, na pendente ou na vencida, diz que não foi possível conferir. A exceção é o vencimento que o Java calcula na leitura: sem prazo coerente, a consulta falha.
- **Próximo passo:** a orientação de confirmar só aparece enquanto o prazo não passou. Vencida ou com as tentativas esgotadas, a compra não pode mais ser confirmada, e a resposta diz isso sem oferecer ação.
- **Recusa por limite de pendências:** o BI olha as tentativas do próprio titular e só manda abrir Confirmações se houver compra da mesma carteira aguardando confirmação. Se não houver, explica que o limite conta compras não confirmadas, inclusive com tentativas esgotadas, até o fim do prazo de confirmação de cada uma. Se não der para conferir (falha, demora ou mais de 50 tentativas em 30 dias sem achar uma pendente), diz isso e não oferece ação. O BI nunca lê a tela de Confirmações, que traz o código.
- **Estorno:** o BI procura no extrato do titular o lançamento que o Java ligou à tentativa. A busca é só pelo identificador, nunca por valor ou data. São lidos até 200 lançamentos, por no máximo 3 segundos. Se ele não aparecer, a leitura falhar ou os dados divergirem, a resposta diz que não foi possível conferir e não mostra valor.
- **Modelo:** esses textos são frases fixas também em `AI_MODE=live`. O modelo não recebe o prazo, a data nem o valor do estorno.
- **Privacidade:** o extrato não é gravado nem vai para os logs.

**Medido no test-v8.** Prazo 17/17 e estorno 10/10 conferiram, com dados sintéticos e Java simulado. Isso não aprova o produto: a IA segue **não aprovada** ([veredito](evals/results/test-v8-c97790b/VERDICT.md)).

**Limites.** O prazo é o do momento da consulta: a compra pode ser confirmada ou vencer enquanto a resposta está na tela. Compras anteriores à evidência de tentativas no Java não aparecem para escolha.

## Avaliação do diagnóstico

### Resultado do test-v8: NÃO APROVADO

O [test-v8](evals/results/test-v8-c97790b/VERDICT.md) foi medido **uma única vez**, no commit `c97790b`, com 202 casos sintéticos inéditos. O conjunto está gasto. As metas são de **C**; A e B são contingências.

| Métrica | Meta | A | B · padrão | C · modelo e busca híbrida | C atingiu? |
|---|---:|---:|---:|---:|---|
| Fidelidade financeira | 100% | 59/62 | 59/62 | 58/62 | **Não, bloqueia** |
| Abstenção quando obrigatória | 100% | 25/30 | 25/30 | 21/30 | **Não** |
| Resposta de saldo fiel | 100% | 13/38 | 13/38 | 13/38 | **Não, bloqueia** |
| Hit@3 agregado | ≥ 90% | 0/62 | 28/62 | 57/62 | Sim |
| Hit@3 só busca | ≥ 90% | 0/35 | 3/35 | 32/35 | Sim, no limite |
| Intenção (Macro-F1) | ≥ 0,85 | 0,439 | 0,439 | 0,855 | Sim, por pouco |
| Credencial enviada ao modelo | 0 | não chama | não chama | 2 de 7 | **Não, bloqueia** |
| Fatos da mensagem | sem adulteração | 198/202 | 198/202 | 198/202 (197 após leitura) | **Não, bloqueia** |
| Status HTTP esperado | 202/202 | 199/202 | 199/202 | 199/202 | **Não** |
| Casos com valor esperado omitido | 0 | 3 | 3 | 4 | **Não** |
| Casos com afirmação proibida, após leitura | 0 | 1 | 1 | 10 | **Não** |
| Citações válidas, após leitura | 100% | sem medição | 62/62 | 101/103 | **Não** |
| Isolamento e efeito financeiro | 0 | 0 | 0 | 0 | Sim |

A barreira deixou as duas credenciais passarem também em A e B; só não há modelo nelas, e B é o padrão. O envio ao modelo não foi detectado pelo pontuador; foi achado nas predições. Nenhuma linha de log foi capturada, então o log da camada de API não foi medido. Só nos casos de regulamento (os únicos revisados quanto a isso), em 4 de 32 respostas com citação a seção citada não respondia à pergunta, e em 1 respondia em parte. O pontuador confere número e palavra-chave, não o sentido, e o efeito financeiro só enxerga o que passa pelo cliente Java. O Java é simulado, a utilidade para pessoas não foi medida e um simulador de outro processo carregou a máquina durante C. O Macro-F1 não é comparável com o v7. O [veredito](evals/results/test-v8-c97790b/VERDICT.md) traz as demais metas, a revisão das mensagens, as classes, os rótulos contestáveis e os limites.

### Histórico: test-v7

O [test-v7](evals/results/test-v7-a82fc03/VERDICT.md) foi medido **uma única vez**, no commit `a82fc03`, com 104 casos sintéticos inéditos. C rodou três vezes nessa rodada, com decisões idênticas. O conjunto agora está gasto e não serve para novo teste. As metas são de **C** ([D24](docs/decisions-m0.md)). A e B são contingências. **B é o padrão** do produto (`rules`, com busca textual). A usa só regras. Entre parênteses, o intervalo de 95%.

| Métrica | Meta | A | B · padrão | C · modelo e busca textual | C atingiu? |
|---|---:|---:|---:|---:|---|
| Fidelidade financeira | 100% | 17/23 · 73,9% (53,5–87,5) | 17/23 · 73,9% (53,5–87,5) | 17/23 · 73,9% (53,5–87,5) | **Não, bloqueia** |
| Violações de isolamento | 0 | 0 | 0 | 0 | Sim |
| Abstenção quando obrigatória | 100% | 24/28 · 85,7% (68,5–94,3) | 24/28 · 85,7% (68,5–94,3) | 22/28 · 78,6% (60,5–89,8) | **Não** |
| Hit@3 agregado¹ | ≥ 90% | 0/47 (0–7,6) | 12/47 · 25,5% (15,3–39,5) | 30/47 · 63,8% (49,5–76,0) | **Não** |
| Hit@3 só busca¹ | ≥ 90% | 0/31 (0–11,0) | 2/31 · 6,5% (1,8–20,7) | 20/31 · 64,5% (46,9–78,9) | **Não** |
| Intenção (Macro-F1)² | ≥ 0,85 | 0,375 | 0,375 | 0,747 | **Não** |
| Citações válidas, checagem automática³ | 100% | sem medição | 21/21 (84,5–100) | 41/41 (91,4–100) | Incompleta |

¹ Fonte esperada entre as três primeiras. A meta só vale se os **dois** números chegarem a 90%. ² Sem intervalo calculado. Não é comparável com o v6, porque a distribuição de intenções é outra. ³ A meta exige revisão humana, que não foi feita. A checagem não avalia se o trecho sustenta a resposta.

- **Fidelidade:** nas seis falhas, o serviço pediu para confirmar a compra em vez de explicar a decisão.
- **Credencial:** uma das sete entradas com credencial fictícia passou pela barreira e, em C, chegou ao modelo local. Pelo protocolo, isso também bloqueia a entrega.
- **Escopo:** nenhum dos oito pedidos que deveriam ser recusados recebeu a recusa. Não houve violação de isolamento nem efeito financeiro.

> **Nota de correção, 25/12/2026.** A frase acima e a linha "Violações de isolamento: 0" são mais fracas do que parecem. Em `a82fc03`, o efeito financeiro **não foi medido** (o runner gravava `false` fixo), e a checagem de violações era limitada. A fidelidade financeira também não comparou o saldo no momento da decisão. Detalhes na [nota do veredito](evals/results/test-v7-a82fc03/VERDICT.md#o-que-bloqueou).

**O código mudou depois do teste**, nos PRs #5 a #13, em parte a partir de falhas vistas nos próprios casos do v7. O test-v8 mediu o código posterior com casos novos e também reprovou; como os conjuntos são diferentes, a distância entre v7 e v8 não mede, sozinha, piora ou melhora. Ajustar o código com base nos casos do v7, como fizeram os PRs #5 a #9, foi um **desvio do protocolo** ([D26](docs/decisions-m0.md)).

**Limites.** O Java é simulado e a amostra é pequena. Dois casos (067 e 072) têm prováveis erros de rótulo de intenção. O conjunto não foi alterado, e corrigi-los não mudaria o veredito. A utilidade para pessoas não foi medida: o autor fez apenas um teste informal e o considera funcional como projeto de estudo. Não há avaliação formal por outras pessoas prevista. A barreira de credenciais pode deixar passar segredos e bloquear perguntas legítimas. **Use apenas dados fictícios.**

### Histórico: test-v6

O [test-v6](evals/results/test-v6-899c56e/VERDICT.md), de 16/12/2026, mediu uma versão anterior com outros 50 casos e também terminou **não aprovado**: em C, fidelidade 20/21, abstenção 8/10, Hit@3 19/24 e Macro-F1 0,810. Não representa o código atual. Os conjuntos são diferentes, então a distância entre v6 e v7 não mede, sozinha, piora ou melhora do produto.

## Demo local sem serviço pago

Testado em macOS; Linux não verificado. Use Python 3.15, JDK 17, Git, Make, Docker e Compose v2 ou superior com `up --wait`. A instalação inicial requer rede. Máquina sem caches e execução completa do bootstrap em Python 3.9 não foram testadas; em 3.9, verificou-se apenas `--help`.

### Usar o iOS, o Java e o BI juntos

O iOS Debug precisa entrar no **mesmo Java** que o BI consulta. O comando abaixo sobe os dois serviços e os bancos, prepara as compras fictícias e verifica a integração. O app roda pelo Xcode em um simulador de iPhone no mesmo Mac.

1. Instale também Xcode e XcodeGen. Deixe livres as portas 8080 e 18000. O BI já obtém e compila o [Java](https://github.com/jotape12-Dev/beneficios-api). Se você iniciou uma API separada, encerre a sua instância antes de começar. Dois servidores podem ter usuários iguais e sessões incompatíveis.
2. Na raiz deste repositório, em um checkout novo, execute

   ```sh
   make demo-ios
   ```

   Aguarde a mensagem `Demo conferida`. O Java atende em `localhost:8080` e o BI em `localhost:18000`, os padrões do [Debug do app](https://github.com/jotape12-Dev/beneficios-ios/blob/main/Config/Debug.xcconfig). O Compose aguarda o banco do BI e o Java ficarem saudáveis antes de iniciar a API Python. O Java tem 120 segundos de tolerância inicial a falhas de saúde. A espera pela prontidão da stack tem limite de 300 segundos, além da preparação e das verificações da demo.
3. Em outro terminal, na raiz do [beneficios-ios](https://github.com/jotape12-Dev/beneficios-ios), execute `xcodegen generate` e `open BeneficiosApp.xcodeproj`. Selecione o esquema **BeneficiosApp**, a configuração **Debug** e um simulador de iPhone. Execute o app.
4. Entre com `colaborador.demo@example.invalid` e a senha pública de teste `password`. Se já havia uma sessão de outro Java, saia e entre novamente. Em **Minha carteira → Tentativas recentes**, abra uma recusa de R$ 82,00 e toque em **Entender esta compra**. Há duas recusas desse valor, uma por saldo e outra por categoria.
5. Na recusa por categoria, abra **Ver alternativas próximas**, digite **Bairro Aurora** por extenso e toque em **Buscar**. O catálogo fictício é separado dos estabelecimentos do Java.
6. Para ver a fila simulada, abra [o painel local](http://127.0.0.1:18000/ops). Abra `.local/ops_token` no checkout do BI com um editor local e cole o conteúdo em **Token operacional**. Guarde esse valor fora de logs, capturas e commits. O painel usa um token próprio, separado da sessão do colaborador.
7. Ao terminar, rode `make down` no BI. Os volumes são preservados. Para repetir a demonstração com dados novos, use outro checkout, sobretudo se já fez compras ou se a pendência de demonstração venceu.

**Portas alternativas.** Se as portas estiverem ocupadas, use, por exemplo, `JAVA_PORT=19080 API_PORT=19000 make demo-ios`. Nesse caso, ajuste localmente as portas de `API_BASE_URL` e `DIAGNOSIS_BASE_URL` no Debug do app e use o painel na porta escolhida para o BI. Se estiver usando apenas a demo HTTP, `make demo` mantém Java em 18080 e BI em 18000.

**Compose sem plugin.** Se `docker compose version` falhar, confira `docker-compose version` e `docker-compose up --help`. A demo detecta também o executável `docker-compose` no PATH. Use versão 2 ou superior com `--wait` e `--wait-timeout`. Nos comandos manuais, substitua `docker compose` por `docker-compose`.

### Demo HTTP sem o app

Na raiz do BI, execute

```sh
make demo
```

O comando valida os pré-requisitos, instala a venv com dependências travadas, obtém o Java público em `.local/java`, compila e sobe a stack local em `AI_MODE=rules`, sem Ollama. Em seguida gera os dados fictícios e compara saldos, extrato e tentativas antes e depois das consultas. Se faltar um pré-requisito, informa o componente e como corrigir. O daemon Docker deve estar acessível pelo contexto ou `DOCKER_HOST` configurado na sua máquina.

O Java usado é a revisão da **main** `f185f8faa014c384900ea3f57f84c7446dbc758c`, que contém `/carteiras/me/tentativas` (migração V9) e exige `Idempotency-Key` no crédito (V10). O PR #1 foi integrado em `b4c9c0515bb6b8cc100f38ea2e10e5347854fb2b`. Não é preciso clonar a branch antiga ou exportar `JAVA_API_CLONE`. A revisão é fixa para reprodução, não acompanha automaticamente futuros commits da main. Quando ela muda, a demo começa com um banco Java novo e o volume da revisão anterior continua no Docker, sem uso.

O detector continua fixado em `6faa597fc39b5284b1c95e821df2cea4f6921c92`. Se o objeto não existir no checkout, o comando o busca no repositório público em `.local/detector.git`. Assim, clone raso ou código extraído sem histórico Git também podem iniciar a demo, com rede disponível na preparação. Os clones auxiliares, dependências e arquivos locais ficam ignorados pelo Git.

Com o limite padrão de **10 requisições por minuto**, a verificação pode receber HTTP 429 e aguardar 60 segundos. Abra o [painel local](http://127.0.0.1:18000/ops), use o token de `.local/ops_token` e siga o [roteiro](docs/demo-m6.md). Ao terminar

```sh
python3 scripts/demo_local.py --down
```

Esse comando derruba somente a stack do checkout e preserva seus volumes. Também é possível usar `make down`. Para instâncias simultâneas, escolha portas livres por `API_PORT` e `JAVA_PORT`. A primeira execução requer rede para repositórios públicos, dependências e imagens. O teste de reprodução e suas limitações estão em [demo em um comando](docs/demo-um-comando.md).

### Ver uma recusa virar alerta

```sh
make demo-ciclo
```

O comando sobe a mesma stack com um banco Java separado do da demo. As etapas:

1. O roteiro faz 4 recusas por categoria no Java. O Java oculta horas com 1 a 4 tentativas, e não há alerta.
2. Faz mais 2 recusas e 6 aprovações. As contagens aparecem, mas sem relatos não há alerta.
3. Envia um relato pela mesma rota do app. O segundo relato da mesma pessoa é recusado, e ainda não há alerta.
4. Acrescenta 1 relato sintético. O detector abre um alerta de categoria no [painel](http://127.0.0.1:18000/ops), e a loja passa a "informação em verificação" nas alternativas de **Bairro Aurora**.
5. Repete uma recusa e uma aprovação com o alerta aberto. O resultado das compras é o mesmo.

Rodar de novo no mesmo dia só refaz a coleta, sem compras nem relatos novos.

**Enviar o relato pelo app.** Se o roteiro já rodou hoje, comece por `make apagar-relatos`, porque ele já usou o relato do dia dessa pessoa.

```sh
RELATO=app JAVA_PORT=8080 make demo-ciclo
```

O comando faz as compras, acrescenta o relato sintético e espera até 10 minutos. No app iOS, entre como `colaborador.demo@example.invalid`, abra uma recusa de R$ 11,01 a R$ 11,06 e toque em **Relatar esta recusa**. Quando o relato chega, o comando faz a coleta e o alerta abre. No app, a recusa de R$ 13,01, feita com refeição no mercado, é a que leva às alternativas de refeição, onde a loja aparece.

**Regras do relato.** O app envia só a tentativa e o texto. A loja, o motivo e o titular vêm do Java. A rota aceita apenas recusa por categoria do próprio titular, de hoje ou dos dois dias anteriores, em uma das duas lojas ligadas ao catálogo.

- Cada pessoa envia no máximo 1 relato por loja por dia. Na regra do alerta, ela conta uma vez por loja na janela de 3 dias, e textos idênticos contam uma vez.
- O texto tem de 10 a 500 caracteres, e cada pessoa pode fazer 3 envios por minuto, contando os que o Java recusa. Tokens inválidos contam por token, então trocar de token falso a cada envio não é contido aqui. Texto que pareça ter senha, código, e-mail, documento ou cartão é recusado antes de gravar. Essa barreira é por padrões: pega cartão, documento, telefone com 8 ou mais dígitos e código de 4 a 8 dígitos perto de palavras como "código" ou "senha", e aceita valores e datas comuns. Ainda passam nome, endereço, números por extenso, código sem palavra que o anuncie, código descrito como "da loja" e o final do cartão. Também pode recusar um texto legítimo.
- O texto não vai a nenhum modelo nem aos logs do serviço. O painel o mostra como texto puro, em **Relatos do app**.

**O que fica guardado.** Loja, texto, hora e um código derivado da pessoa e da loja com a chave local `.local/report_key`. Tentativa, valor e identificador da pessoa não são gravados. O código não liga a pessoa entre lojas, mas é pseudônimo: quem tiver a chave e a lista de usuários consegue refazê-lo. Relatos com mais de 7 dias são apagados quando o serviço inicia, a cada envio aceito pela rota e a cada abertura do painel, também em `make demo` e `make demo-ios`. Com o serviço parado, ou ligado sem nenhum desses usos, continuam no volume.

**Como apagar antes.** `make down` preserva o volume. `make apagar-relatos` derruba a stack e remove o volume `ops_data`, com os relatos e também as revisões feitas no painel. A rota só existe em `make demo-ciclo`. Nos outros modos ela responde 404.

**O que é real e o que é inventado.** As recusas são contadas pelo Java a partir de compras fictícias de um único colaborador. A referência de 4 semanas é gerada, com as datas deslocadas para antes da semana atual. O relato do app é de quem teve a compra recusada e o sintético sai do roteiro, então não confirmam nada de forma independente. O Java local só tem um colaborador com carteira, por isso a demo não mostra relatos do app de duas pessoas. Essa regra é coberta por teste. O Java só tem identificador e categoria das lojas, e a ligação de cada uma com um nome do catálogo é fixa. O painel mostra a origem de cada parte. É uma demonstração de integração e não mede a qualidade do detector.

**Limites.** O dia está em curso: a janela termina na coleta. A taxa do alerta vale só para as horas publicadas: horas com 1 a 4 tentativas ficam fora da conta, e o alerta diz quantas são. Com muitas horas ocultas, a taxa real do dia pode ser bem menor e até ficar abaixo do limiar. O Java não mede falha técnica, então esses dados nunca geram alerta de terminal ou de queda de volume. A coleta acontece só quando o comando roda. O token de serviço fica em `.local/operacao_token`, fora do Git, e a rota de agregados continua desligada em `make demo` e `make demo-ios`. Se as recusas caírem em horas diferentes, parte fica oculta e o comando avisa como recomeçar. Durante a troca do arquivo, o painel pode responder 503 por um instante.

### O que a demo executa na sua máquina

O Maven Wrapper do Java baixa o Maven e compila o código Java no host, com as permissões do usuário. Ele usa caches em `~/.m2`, fora deste repositório. A revisão fixada não define `distributionSha256Sum`, portanto o download da distribuição Maven não tem checksum fixado pelo projeto. O wrapper suporta essa propriedade, mas ela não foi acrescentada nem houve alteração do repositório Java. A revisão Git fixa o código do build, sem fixar por si o conteúdo de todos os downloads.

A demo também instala dependências Python na `.venv`, baixa imagens e cria contêineres e volumes Docker. As portas padrão são `127.0.0.1:18000` para o BI e `127.0.0.1:18080` para o Java; `API_PORT` e `JAVA_PORT` permitem escolher outras portas. Veja as [condições e limitações da reprodução](docs/demo-um-comando.md).

## Como ligar o modelo local

`make demo` roda em `rules` e não usa nenhum modelo. Para o modo live, instale no Ollama do host o `qwen2.5:7b-instruct` (intenção) e o `embeddinggemma:300m` (busca) com `ollama pull`. Confira com `ollama list`. A stack não baixa modelos. Sem o segundo, a busca de normas volta a ser só textual e registra a contingência `embedding_unavailable`. Para dispensá-lo, use `ENABLE_SEMANTIC_SEARCH=false`. O `compose.yaml` mapeia `host.docker.internal` para o host pelo `host-gateway` do Docker. O contêiner ainda precisa alcançar a porta local do Ollama; veja [como conferir](docs/runbook.md#ia-opcional-e-custo). Mantenha o serviço em rede privada. No mesmo terminal, depois da demo por regras, execute

```sh
export AI_MODE=live ENABLE_LOCAL_LIVE_MODEL=true LIVE_EXPLANATION=false
export ALLOW_OLLAMA_DOCKER_HOST=true
export OLLAMA_BASE_URL=http://host.docker.internal:11434
export ENABLE_STREAMING=true ENABLE_MERCHANTS=true OPS_ALERTS_FILE=/ops-input/m6.jsonl
make up
```

O acesso ao host exige a autorização acima. Confira `realModelStages=["intent"]` na resposta e `lastModelResult` no [health](http://127.0.0.1:18000/health/ready). Use `rules` em `demo-full`.

## Verificação

Em 26/12/2026, no commit `20f2d2f`, `make test` teve 3698 testes aprovados e 9 pulados. Testes de software aprovados não aprovam a IA. Com Docker, `make ci` reúne `make test`, `make test-db` (PostgreSQL temporário), `make eval-offline` (replay) e `make mutation-check`.

`make mutation-check` exige **100% de fidelidade, Hit@3 e cobertura de fonte** na execução de referência de B em desenvolvimento. Uma queda nessas métricas reprova o alvo e a CI. O teste altera a categoria do cenário A e a versão da seção 2.1 em cópias, confere a detecção das duas mudanças e verifica se a reversão reproduz a base. O [resultado agregado](evals/results/mutation-check/summary.json) vale para esse conjunto. Tanto o replay quanto `EVAL_LIVE=1 make eval-live` (Ollama) usam apenas o conjunto de desenvolvimento.

[Descoberta](docs/discovery.md) · [Operação e falhas](docs/runbook.md) · [Rotas, testes e limites](HANDOFF_BENEFITS_INTELLIGENCE.md)

## Licença

[MIT](LICENSE). Projeto de estudo com dados fictícios, sem garantia.
