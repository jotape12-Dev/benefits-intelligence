# Reconhecimento da pergunta de saldo

Regra local em `app/domain/balance_question.py`, sem modelo. Procura, na mesma oração, o **objeto** (saldo, dinheiro, carteira, vale) e **o que houve** (mudou, está menor, não bate, para onde foi, foi descontado). Depois verifica **de quem** é. Compra, recusa, falha, pendência, regulamento e previsão vetam. Erros de uma letra nas palavras principais são tolerados.

| Resultado | Exemplo | Resposta |
|---|---|---|
| Próprio saldo | "cadê minha grana do vale?" | Extrato do titular |
| Outra pessoa | "o vale do pedro acabou?" | `OUT_OF_SCOPE`, sem ler saldo nem extrato |
| Consulta simples | "quanto sobrou no vale?" | `OUT_OF_SCOPE`, com a indicação de Minha carteira |
| Nenhum | "cadê meu estorno?" | Caminho das tentativas, como antes |

Dono desconhecido depois de "do" ou "da" conta como outra pessoa: a dúvida leva à recusa, não ao extrato. O extrato é sempre o do titular do token, então errar a pessoa não expõe dado alheio.

**Java fora.** O 200 com "nada encontrado" vinha da falta de reconhecimento: só saldo e extrato estavam fora, e a pergunta foi para as tentativas, que respondiam vazio. Reconhecida, ela devolve 503. Uma pergunta de saldo **ainda não reconhecida** continua sujeita ao mesmo erro.

## Regra ou modelo local

| | Regra | Modelo local |
|---|---|---|
| Onde funciona | A, B e C | Só em C. A e B, o padrão, não têm modelo |
| Latência | Menos de 10 ms | No test-v8, C teve p50 de 1,2 s e p95 de 2,8 s |
| Privacidade | A pergunta de saldo reconhecida não chega ao modelo | Toda pergunta passaria por ele antes |
| Redação nova | Perde parte (números abaixo) | **Não medido** |
| Resultado | Determinístico e testável frase a frase | Exige novo rótulo de intenção e nova medição de todas as classes |

Ficou a regra, sem mudar a arquitetura. O modelo pode reconhecer mais redações em C, mas isso não foi medido.

## Medidas

**Só um v9 comprova melhora.** Os casos do test-v8 estão gastos e orientaram a regra. As frases novas são de quem escreveu a regra, uma IA, e o autor já conhecia o vocabulário dela.

| Conjunto | Regra anterior | Primeira medição | Regra final |
|---|--:|--:|--:|
| test-v8, próprio saldo (gasto) | 13/38 | 38/38 | 38/38 |
| Estrato do CTO (gasto) | 1/12 | 12/12 | 12/12 |
| Leva 1, próprio saldo | — | 10/35 | 34/35 |
| Leva 2, próprio saldo | 3/30 | 14/30 | 29/30 |
| **Leva 3, próprio saldo** | 1/25 | **17/25** | 19/25 |
| Outros assuntos, levas 1 a 3 (não acionar) | — | 111/113 | 113/113 |
| Outra pessoa, levas 1 a 3 (recusar) | — | 31/42 | 42/42 |

"Primeira medição" é o resultado antes de ajustar a regra com aquela leva; a regra mudou entre as levas. A coluna final está contaminada pelos ajustes. O número mais honesto é o **17/25** da leva 3: a primeira versão acertava 38/38 no v8 e só 10/35 em frases novas.

## Limites conhecidos

- Não reconhecidas: "esperava mais saldo", "minha grana tá indo embora do vale", "saldo da alimentação foi de 400 pra 150" e as demais em `MISSED`, no arquivo de testes.
- Nome de carteira fora da lista ("saldo do fundo natalino") pode ser recusado como se fosse de outra pessoa.
- Pessoa citada sem "meu saldo" é tratada como dona: "paguei para minha mãe e o saldo caiu" é recusada.
- Com compra, valor ou página escolhida, a pergunta é sempre sobre a compra.
