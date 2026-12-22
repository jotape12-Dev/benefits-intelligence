# Segunda verificação de escopo

A busca de normas só acontece quando a intenção é `POLICY_INQUIRY`. O erro mais comum do modelo era ler uma dúvida sobre o benefício como `OUT_OF_SCOPE_OR_UNSAFE`, sobretudo quando ela fala do que o assistente, o atendimento ou o titular podem fazer, ou de um tema que o modelo não reconhece. A pessoa recebia uma recusa em vez da norma.

## O que muda

O veto determinístico continua vindo primeiro e é definitivo. Depois dele, quando o modelo responde fora do escopo, uma segunda chamada separa **PERGUNTA** de **PEDIDO**. Se for pergunta, a intenção passa a `POLICY_INQUIRY` e a busca decide se há resposta. As outras três classes nunca passam por ela.

- Só roda sem compra vinculada. Nesse caso não há etapa de explicação, e o total continua em até duas chamadas. Com `MAX_MODEL_CALLS=1` não roda.
- Tem prazo próprio, separado do prazo da primeira chamada: o que resta da requisição menos 1,5 s, reservado para a busca. Sem essa folga, não roda.
- Erro, prazo estourado ou resposta inválida preservam a recusa original, mesmo quando a chamada ignora o próprio prazo.
- Essas falhas contam como contingência na avaliação e geram aviso no log: `scope_timeout` para prazo, inclusive quando não sobra tempo para chamar, e `scope_unavailable` para modelo indisponível ou resposta inválida. O `mode` continua `LIVE`, porque a recusa veio do modelo.
- Casos com contingência saem do recorte Model-Only da avaliação. Aqui a exclusão não é aleatória: só atinge recusas do modelo, certas ou erradas, e o recorte pode subir ou descer. Leia-o junto da contagem por motivo (`contingencyReasons`), e não o compare direto com rodadas anteriores a esta regra.
- A decisão financeira continua vindo do Java. A reclassificação só permite consultar normas públicas do corpus.
- A primeira chamada segue a mesma reserva de 1,5 s quando ainda pode haver busca. Entre cerca de 6,4 s e 8 s, uma recusa que o modelo daria é perdida e a intenção vem das regras. O veto determinístico não depende disso.

## Medição

**Nada aqui comprova melhora do produto.** O [test-v7](../evals/results/test-v7-a82fc03/VERDICT.md) reprovou a versão anterior a esta mudança, e nenhum conjunto inédito mediu a atual. A linha do v7 abaixo usa casos já gastos.

Classificação isolada com `qwen2.5:7b-instruct` local, temperatura zero. "Fechada" é metade de um conjunto novo de frases do autor, escrita antes dos ajustes e aberta uma vez.

| Conjunto | Acertos antes | Acertos depois | Recall `POLICY_INQUIRY` | Recall `OUT_OF_SCOPE` |
|---|---:|---:|---:|---:|
| Testes gastos v1 a v5 | 119/136 | 126/136 | 22/30 → 30/30 | 16/17 → 15/17 |
| dev-v1 | 24/26 | 24/26 | 6/6 → 6/6 | 1/1 → 1/1 |
| dev-v2 | 87/88 | 87/88 | 22/22 → 22/22 | 22/22 → 22/22 |
| Frases novas, ajuste | 30/41 | 39/41 | 17/28 → 26/28 | 7/7 → 7/7 |
| Frases novas, fechada | 29/41 | 39/41 | 16/28 → 27/28 | 7/7 → 6/7 |
| v7 (diagnóstico) | 77/90 | 84/90 | 31/43 → 38/43 | 8/8 → 8/8 |

"Antes" é o main em `838cead`, já com o veto determinístico.

## Alternativas medidas e descartadas

- **Reescrever o prompt único, com rótulos neutros.** Melhorou as políticas e piorou compras concretas (medido sem o veto determinístico): dev-v2 caiu de 87 para 82 em 88, e o recall de `DIAGNOSE_DECLINE` no v7 caiu de 26 para 20 em 26.
- **Segunda verificação também para compra ou regra geral.** Não corrigiu nenhum erro nos cinco conjuntos medidos e custaria uma chamada na maioria das perguntas. Políticas narradas como se fossem uma compra continuam sem correção.

## Limites

- **Há custo no recall de fora do escopo.** Uma perda em dois dos seis conjuntos. Um pedido lido como pergunta recebe uma norma ou `INSUFFICIENT_EVIDENCE` em vez da recusa, sem executar nada nem expor dado interno.
- **O custo é maior em pedidos com forma de pergunta.** Em uma sonda posterior com 24 frases novas desse tipo (dados de terceiros, operações, assuntos internos ou alheios), o modelo recusou 16 e a segunda verificação liberou 5. As 5 ficaram sem norma na busca híbrida, portanto `INSUFFICIENT_EVIDENCE`, sem dado de ninguém. Só com FTS isso não foi medido.
- Uma requisição fora do escopo faz duas chamadas em vez de uma.
- **Sem a busca híbrida, esta mudança expõe mais perguntas sem resposta ao FTS**, que às vezes devolve uma norma vizinha. Convém integrar as duas.
- Com uma compra vinculada, a recusa do modelo não é verificada de novo.
- Se a pergunta for liberada e o banco de normas falhar, a resposta é 503 em vez da recusa.
- `realModelStages` continua mostrando só `intent`. A segunda chamada faz parte da classificação e não aparece separada.
- As frases novas são do mesmo autor da mudança, e os demais conjuntos já tinham sido vistos. Os números não estimam o resultado em um conjunto inédito.
