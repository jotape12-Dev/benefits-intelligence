# Segunda verificação de escopo

A busca de normas só acontece quando a intenção é `POLICY_INQUIRY`. Um erro de intenção, portanto, zera a busca. O erro mais comum do modelo era ler uma dúvida sobre o benefício como `OUT_OF_SCOPE_OR_UNSAFE`, sobretudo quando ela fala do que o assistente, o atendimento ou o titular podem fazer, ou de um tema que o modelo não reconhece.

## O que muda

Quando o modelo responde fora do escopo, uma segunda chamada separa **PERGUNTA** de **PEDIDO**. Se for pergunta, a intenção passa a `POLICY_INQUIRY` e a busca decide se há resposta. As outras três classes nunca passam por ela.

- Só roda sem compra vinculada. Nesse caso não há etapa de explicação, e o total continua em até duas chamadas. Com `MAX_MODEL_CALLS=1` não roda.
- Usa o prazo restante da requisição. Falha, prazo ou resposta inválida preservam a recusa original.
- A decisão financeira continua vindo do Java. A reclassificação só permite consultar normas públicas do corpus.

## Medição

Classificação isolada com `qwen2.5:7b-instruct` local, temperatura zero. "Fechada" é metade de um conjunto novo de frases do autor, escrita antes dos ajustes e aberta uma vez.

| Conjunto | Acertos antes | Acertos depois | Recall `POLICY_INQUIRY` | Recall `OUT_OF_SCOPE` |
|---|---:|---:|---:|---:|
| Testes gastos v1 a v5 | 119/136 | 126/136 | 22/30 → 30/30 | 16/17 → 15/17 |
| dev-v1 | 24/26 | 24/26 | 6/6 → 6/6 | 1/1 → 1/1 |
| dev-v2 | 87/88 | 87/88 | 22/22 → 22/22 | 22/22 → 22/22 |
| Frases novas, ajuste | 30/41 | 39/41 | 17/28 → 26/28 | 7/7 → 7/7 |
| Frases novas, fechada | 28/41 | 38/41 | 16/28 → 27/28 | 6/7 → 5/7 |
| v7 (diagnóstico) | 76/90 | 83/90 | 31/43 → 39/43 | 7/8 → 6/8 |

## Alternativas medidas e descartadas

- **Reescrever o prompt único, com rótulos neutros.** Melhorou as políticas e piorou compras concretas: dev-v2 caiu de 87 para 82 em 88, e o recall de `DIAGNOSE_DECLINE` no v7 caiu de 26 para 20 em 26.
- **Segunda verificação também para compra ou regra geral.** Não corrigiu nenhum erro nos cinco conjuntos medidos e custaria uma chamada na maioria das perguntas. Políticas narradas como se fossem uma compra continuam sem correção.

## Limites

- **Há custo no recall de fora do escopo.** Uma perda por conjunto em três dos seis. Um pedido lido como pergunta recebe uma norma ou `INSUFFICIENT_EVIDENCE`, sem executar nada nem expor dado interno. A resposta fica menos direta do que uma recusa.
- Uma requisição fora do escopo faz duas chamadas em vez de uma.
- **Sem a busca híbrida, esta mudança expõe mais perguntas sem resposta ao FTS**, que às vezes devolve uma norma vizinha. Convém integrar as duas.
- O desfecho `OUT_OF_SCOPE` ainda não decorre da intenção, e esta mudança não altera isso.
- As frases novas são do mesmo autor da mudança, e os demais conjuntos já tinham sido vistos. Os números não estimam o resultado em um conjunto inédito.
