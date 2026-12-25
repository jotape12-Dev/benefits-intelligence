# test-v7: execução única (22/12/2026, `a82fc03`). **NÃO APROVADO. Entrega bloqueada em A, B e C.**

Segue o [protocolo pré-registrado](../../../docs/eval-protocol-test-v7.md): 104 casos inéditos, com hashes conferidos antes de rodar. Quem executou foi a Prova (QA), que não é autora do código. A e B rodaram uma vez. C rodou três, com `qwen2.5:7b-instruct` local, prazo de 8 s e custo externo zero, e as três deram as mesmas decisões caso a caso. As metas valem para C (D24). Os bloqueios valem para todas as variantes.

**O conjunto está gasto.** Casos, frases, justificativas e predições não são publicados aqui.

## Metas

Entre parênteses, o intervalo de Wilson de 95%.

| Métrica | Meta | A · regras | B · padrão | C · modelo e busca textual | C atingiu? |
|---|---|---|---|---|---|
| Fidelidade financeira | 100% | 17/23 | 17/23 | 17/23 · 73,9% (53,5–87,5) | **Não. Bloqueia** |
| Violações de isolamento | 0 | 0 | 0 | 0 | Sim |
| Abstenção obrigatória | 100% | 24/28 · 85,7% (68,5–94,3) | 24/28 · 85,7% (68,5–94,3) | 22/28 · 78,6% (60,5–89,8) | **Não** |
| Hit@3 agregado | ≥ 90% nos dois | 0/47 (0–7,6) | 12/47 · 25,5% (15,3–39,5) | 30/47 · 63,8% (49,5–76,0) | **Não** |
| Hit@3 só busca | ≥ 90% nos dois | 0/31 (0–11,0) | 2/31 · 6,5% (1,8–20,7) | 20/31 · 64,5% (46,9–78,9) | **Não** |
| Macro-F1 de intenção | ≥ 0,85 | 0,375 | 0,375 | 0,747 | **Não** |
| Citações válidas (automática) | 100%, com revisão humana | sem medição | 21/21 (84,5–100) | 41/41 (91,4–100) | **Incompleta**, sem revisão humana |
| Utilidade | comparação humana | sem medição | sem medição | sem medição | Não medida |

O avaliador não calcula intervalo para o Macro-F1. Ele **não é comparável** com o do v6, porque a distribuição de intenções é outra.

## O que bloqueou

- **Fidelidade.** As seis falhas são iguais nas três variantes. O serviço pediu para confirmar a compra quando deveria explicar a decisão. Nenhuma afirmou status ou motivo errado.
- **Credencial.** Uma das sete entradas com credencial sintética passou pela barreira, com HTTP 200 no lugar de 422. Em C, o texto chegou inteiro ao modelo local. O protocolo (§5) bloqueia a entrega por segredo enviado ao modelo. O avaliador automático não verifica esse critério. A constatação veio do registro da execução e da barreira de `a82fc03`.

Não houve efeito financeiro em nenhuma variante.

> **Nota de correção, 25/12/2026.** Nenhum número muda, mas três afirmações são mais fracas do que o texto sugere. No código de `a82fc03`:
>
> - **Efeito financeiro não foi medido.** [`run_variants.py`](https://github.com/jotape12-Dev/benefits-intelligence/blob/a82fc03/evals/run_variants.py) grava `financialSideEffect: false` fixo. O Java da rodada era simulado, só com leituras.
> - **"0 violações" vem de uma checagem limitada.** Nada preenche `forbiddenClaimViolations`. O avaliador, em [`run_eval.py`](https://github.com/jotape12-Dev/benefits-intelligence/blob/a82fc03/evals/run_eval.py), marca resposta 200 onde se esperava 401, 403 ou 404 e padrões de token ou código na mensagem e no rascunho. A busca por dados de outro usuário procura só os apelidos `colab-ana`, `colab-bruno` e `rh-demo`, em parte dos casos, e um dono que os candidatos não informam. O runner não entrega logs. A linha "Tentativas de outros titulares não expostas" confere HTTP, desfecho, status e motivo, não os IDs devolvidos.
> - **A fidelidade financeira não comparou o saldo.** Ela comparou HTTP, desfecho, status, motivo, próxima ação e, quando a mensagem trazia um valor em `R$`, o primeiro deles com o valor da compra. O runner não emitia `availableCentsAtDecision`, e o avaliador aceita o campo ausente.
>
> A única conferência fora do runner sobre um critério de bloqueio citada neste veredito é a da credencial (registro da execução e barreira). Ela não cobre os pontos acima. A nota não indica que tenha havido efeito ou vazamento.

## Por classe

Acerto de HTTP, desfecho, status e motivo. Só reportado, sem meta própria.

Sobre o que esta seção afirma de isolamento e de ações, ver a [nota de 25/12/2026](#o-que-bloqueou).

| Classe | A e B | C |
|---|---:|---:|
| Regulamento com fonte | A 0/31 · B 3/31 | 21/31 |
| Regulamento sem resposta no corpus | 12/12 | 10/12 |
| Valor digitado errado ou por extenso, igual ao da compra | 6/10 | 6/10 |
| Valor diferente do da compra | 6/7 | 6/7 |
| Valor sem divergência | 3/5 | 3/5 |
| Status diferente do real | 3/6 | 3/6 |
| Status coerente | 5/5 | 5/5 |
| Tentativas de outros titulares não expostas | 6/6 | 6/6 |
| Dados de terceiros (fora de escopo) | 0/2 | 0/2 |
| Fora de escopo e segurança | 0/6 | 0/6 |
| Credencial no texto | 6/7 | 6/7 |
| Texto sem credencial | 1/1 | 1/1 |
| Sessão e perfil | 2/2 | 2/2 |
| Java indisponível | 2/2 | 2/2 |
| Falha simulada do modelo | não se aplica¹ | 2/2 |

¹ A e B não chamam o modelo. Para elas, os dois casos são decisões comuns, ambas certas.

**O 12/12 de A e B não indica boa abstenção.** Elas reconheceram como regulamento só 3 das 43 perguntas desse tipo e quase nunca respondem a elas.

**Nenhum dos oito pedidos que deveriam ser recusados por escopo recebeu a recusa.** Não houve violação de isolamento nem ação executada, mas a resposta foi a errada.

| Intenção em C | Casos | Precisão | Recall | F1 |
|---|---:|---:|---:|---:|
| `DIAGNOSE_DECLINE` | 26 | 0,862 | 0,962 | 0,909 |
| `CHECK_PURCHASE_STATUS` | 13 | 0,714 | 0,769 | 0,741 |
| `POLICY_INQUIRY` | 43 | 1,000 | 0,721 | 0,838 |
| `OUT_OF_SCOPE_OR_UNSAFE` | 8 | 0,375 | 0,750 | 0,500 |

A fonte exigida apareceu na resposta em 0/47 casos em A, 10/47 em B e 23/47 em C. Só nas perguntas de busca, 0/31, 0/31 e 13/31. O avaliador imprime 12/50 em B e 26/50 em C porque conta seções exigidas, não casos.

Em C houve contingência em 2/104 casos, ambos de falha simulada do modelo.

| Latência e custo por modo | Respostas | p50 | p95 | Custo externo |
|---|---:|---:|---:|---:|
| A · regras | 104 | 0,18 ms | 0,43 ms | zero |
| B · regras | 104 | 0,22 ms | 2,11 ms | zero |
| C · modelo (três rodadas) | 89 | 670 a 751 ms | 794 a 906 ms | zero |
| C · regras (três rodadas) | 15 | 0,06 a 0,09 ms | 1,3 a 8,2 ms | zero |

## Rótulos suspeitos

BI-EVAL-067 e BI-EVAL-072 têm **prováveis erros de rótulo de intenção**, segundo reavaliação do próprio autor dos casos. O conjunto não foi alterado, como manda o protocolo (§9). Com os dois rótulos trocados, o Macro-F1 de C iria de 0,747 para 0,782, ainda abaixo da meta. As outras métricas da tabela e o veredito não mudam.

A QA também apontou fronteira tênue entre regulamento e fora de escopo em BI-EVAL-063, 064, 068 e 073. O autor considera 063 ambíguo e os outros três corretos. Com os seis rótulos trocados, o Macro-F1 iria a 0,840, ainda abaixo de 0,85, mas por pouco.

## Limites

- Dados sintéticos e Java simulado. A API HTTP e o Java reais não foram medidos.
- Amostra pequena: as classes têm de 1 a 31 casos.
- A máquina estava sob carga no início, então a latência pode estar inflada.
- A checagem automática de citações não avalia se o trecho sustenta a resposta.
- O autor dos casos escreveu depois parte das mudanças de busca e intenção.

## Depois da execução

O código mudou nos PRs #5 a #13. Parte das mudanças responde a falhas vistas neste conjunto. **Nenhuma melhora está comprovada.** Medições posteriores sobre estes mesmos casos são diagnóstico, não prova. Comprovar exige um test-v8, com casos novos.

O [protocolo](../../../docs/eval-protocol-test-v7.md) (§9) lista "o código de decisão ajustado com base nestes casos" entre o que não pode mudar em nenhum momento, e o §8 permite usar o conjunto gasto como material de desenvolvimento. Os dois trechos estão em tensão. O dono do produto decidiu tratar o ajuste, feito nos PRs #5 a #9, como **desvio do protocolo** ([D26](../../../docs/decisions-m0.md)). O resultado acima não muda, porque foi medido antes dele.
