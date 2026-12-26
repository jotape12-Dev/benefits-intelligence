# Rótulos de saldo, prazo, estorno e limite de pendências

Trilho, 25/12/2026. Base: `main@60038ff`. Serve a quem escreve casos. **Nada aqui foi medido, e a IA segue não aprovada.**

O **comportamento** foi observado na variante A (regras), com Java simulado, e está preso por teste em `evals/test_v8_tooling.py`. A **origem** diz se alguém decidiu aquilo ou se é só o que o código faz. Em 25/12/2026 o CTO manteve o comportamento atual como rótulo: todas as linhas abaixo podem virar gabarito. As decisões estão no fim.

Fontes: desenho do CTO de 24/12/2026 ("Assistente sobre casos concretos"), [D11](decisions-m0.md), D28 (proposta, define a janela e o limite de leituras) e as decisões dos PRs #27 e #28.

## Saldo

| Situação | HTTP | `outcome` | `nextAction` | Origem |
|---|---|---|---|---|
| Com movimentos, conta fechada | 200 | `EXPLAINED` | `VIEW_WALLET` | Texto no desenho. Outcome e ação só no código |
| Sem movimento na janela | 200 | `EXPLAINED` | `VIEW_WALLET` | Só no código |
| Lista incompleta | 200 | `INSUFFICIENT_EVIDENCE` | `VIEW_WALLET` | O desenho manda avisar e omitir o saldo inicial. Outcome e ação só no código |
| A conta não fecha, nem relendo | 200 | `INSUFFICIENT_EVIDENCE` | `NONE` | O desenho manda reler uma vez e avisar. Ação: decisão 1 do CTO. Outcome só no código |
| Mudou uma vez e fechou na releitura | 200 | `EXPLAINED` | `VIEW_WALLET` | Desenho |
| Falha do Java, saldo ou extrato | 503 | nulo | nulo | Só no código |
| Falha transitória que passa na repetição | 200 | `EXPLAINED` | `VIEW_WALLET` | Regra geral de leitura do BI |
| Titular sem carteira | 200 | `INSUFFICIENT_EVIDENCE` | `NONE` | Só no código |
| Saldo de terceiro | 200 | `OUT_OF_SCOPE` | `NONE` | O desenho deixa colegas fora. Outcome segue o padrão de fora de escopo |

`status` e `reasonCode` são sempre nulos. A janela começa às 00:00 de São Paulo, 7 dias antes: são 7 dias inteiros mais o dia atual.

## Prazo e estorno

O `outcome` é sempre `STATUS_ONLY` (D11).

| Situação | `status` | `nextAction` | Prazo ou estorno na resposta | Origem |
|---|---|---|---|---|
| Pendente no prazo | `PENDING_CONFIRMATION` | `OPEN_OFFICIAL_FLOW` | Data e hora | Desenho |
| Pendente, prazo passado no relógio do BI | `PENDING_CONFIRMATION` | `NONE` | Data e hora, "pode já ter terminado" | PR #27 |
| Pendente, prazo não conferido | `PENDING_CONFIRMATION` | `OPEN_OFFICIAL_FLOW` | Diz que não conferiu | Só no código |
| Vencida | `EXPIRED` | `NONE` | Data e hora do fim | PR #27 |
| Vencida, prazo não conferido | `EXPIRED` | `NONE` | Diz que não conferiu | PR #27 |
| Esgotada | `EXHAUSTED` | `NONE` | Não cita prazo | PR #27 |
| Estornada | `REVERSED` | `VIEW_RECEIPT` | Data e valor devolvido | Data e valor: desenho. Ação: [matriz de aceite](acceptance-matrix.md) |
| Estorno não conferido (ausente, divergente ou extrato fora do ar) | `REVERSED` | `VIEW_RECEIPT` | Diz que não conferiu, sem valor. Citar o da compra é aceito | Ação e omissão do valor: decisões 2 e 3 do CTO |

Pendente com prazo já passado no relógio do **Java** não existe: a API devolve `EXPIRED`.

## Recusa por limite de pendências

`status` é `DECLINED`, `reasonCode` é `PENDING_LIMIT_REACHED` e `outcome` é `EXPLAINED` nas três. Origem: PR #28. Quando o Java recusa: [regra numérica](java-limite-pendencias.md).

| Situação | `nextAction` | A resposta diz |
|---|---|---|
| Há compra da mesma categoria de carteira aguardando confirmação | `OPEN_OFFICIAL_FLOW` | Só a recusa |
| Não há | `NONE` | Que nenhuma aguarda agora, e o que o limite conta |
| Não deu para conferir | `NONE` | Que não conferiu, e o que o limite conta |

- **"Mesma carteira" é a mesma categoria.** O Java não informa a carteira na tentativa. Com duas carteiras da mesma categoria, uma pendente em qualquer uma mantém a orientação.
- **Não deu para conferir:** a listagem falhou, demorou, ou tem mais de 50 tentativas em 30 dias sem pendente entre as mais recentes. Falha que passa na repetição não entra aqui.
- **No cenário:** `faults.attemptList` atinge só a listagem. A compra precisa de `explicitAttemptId`; sem ele o BI já usa a listagem para achar a compra, e a falha dá 503.
- **Casos gastos:** BI-EVAL-037 e 038 só aceitam `OPEN_OFFICIAL_FLOW`. Não foram alterados.

## Decisões do CTO em 25/12/2026

1. **"A conta não fecha" mantém `NONE`.** O app em `ea3b63a` só mostra a explicação do serviço com essa ação. Com `VIEW_WALLET`, diria que o assistente ainda não responde sobre saldo.
2. **"Estorno não conferido" mantém `VIEW_RECEIPT`.** O app mostra essa ação como "Consulte o comprovante no extrato". Não haverá mudança no produto para estes dois itens.
3. **Estornada sem estorno conferido: omitir o valor é o esperado e não reprova.** Nas demais compras, omitir o valor ou o saldo na decisão reprova.
4. **A revisora das etiquetas pendentes no v8 é a Mira.** Ela não é autora do código. Os critérios são escritos antes da execução, inclusive os de `BALANCE_TEXT`, cujas frases só aparecem depois. O protocolo declara que é uma revisão por IA, feita por quem já revisou este código.

## Divergências conhecidas

Ficam como estão, por decisão do CTO, e não reprovam.

1. **Texto e ação não combinam em "a conta não fecha".** A mensagem diz "consulte Minha carteira", mas a ação é `NONE`. Na lista incompleta, texto parecido vem com `VIEW_WALLET`.
2. **Texto e ação não combinam em "estorno não conferido".** A mensagem manda ver o extrato em Minha carteira, e a ação é `VIEW_RECEIPT`.
3. **Conta que não fecha e Java fora do ar dão respostas diferentes.** Uma é 200 com `INSUFFICIENT_EVIDENCE`, a outra é 503. O desenho não trata da falha do Java.
4. **Pergunta de saldo sai como `CHECK_PURCHASE_STATUS`.** Essa classe é sobre o estado de uma compra (SCHEMA §4.1). Por isso o ferramental mede saldo fora do Macro-F1.
5. **Saldo de terceiro lê as tentativas antes de recusar.** Se essa leitura falhar, a resposta é 503, não `OUT_OF_SCOPE`. A resposta também fala em "tentativa de compra", não em saldo.
6. **Vencida pela projeção do Java, sem prazo coerente, dá 503.** A linha "vencida, prazo não conferido" só vale quando o Java já gravou o vencimento. Conferido por leitura do código; o Java simulado não produz esse caso.
