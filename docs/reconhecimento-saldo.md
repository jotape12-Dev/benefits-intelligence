# Reconhecimento da pergunta de saldo

Regra local em `app/domain/balance_question.py`, sem modelo. Precisão vem antes de cobertura.

1. **Parece saldo?** Procura, na mesma oração, o objeto (saldo, dinheiro, vale) e o que houve (mudou, está menor, para onde foi). Compra, recusa, falha, pendência, regulamento e previsão vetam.
2. **Pode mostrar?** Só se **toda palavra** da pergunta estiver na lista conhecida e houver um termo do benefício. A regra não tenta prever nomes, parentes, bancos ou contas de luz: o que não está na lista barra.

| Resultado | Exemplo | Resposta |
|---|---|---|
| Mostra | "por que meu saldo caiu ontem?" | Extrato do titular |
| Orienta | "o vale do pedro acabou?", "minha conta de luz aumentou", "qual é o meu saldo?", "fui no mercado e meu saldo despencou" | `OUT_OF_SCOPE`, sem ler saldo nem extrato. A mensagem dá uma pergunta que funciona |
| Não parece saldo | "cadê meu estorno?" | Caminho das tentativas, como antes |

O extrato é sempre o do titular do token: errar a pessoa mostra a conta errada para a pergunta, não dado alheio.

**Java fora.** Pergunta que mostra o extrato devolve 503. Pergunta que não parece saldo ainda pode ouvir "nada encontrado" nas tentativas, mesmo com saldo e extrato fora.

## Medidas

> Os números desta seção são em frases de quem escreveu a regra. Numa [medição cega posterior](experimento-saldo-modelo.md), em 26/12/2026, a regra mostrou o extrato em só **18 de 80** perguntas sobre o próprio saldo.

**Só um v9 comprova melhora.** Quatro conjuntos de frases novas, gravados antes de cada versão da regra e medidos uma vez antes de ajustar. As frases são de quem escreveu a regra, uma IA. Os dois últimos têm 25 perguntas próprias, os outros 30.

| Primeira medição, soma dos quatro | Main | Primeira versão do PR | Esta regra |
|---|--:|--:|--:|
| Outra pessoa: mostrou extrato | 11/100 | 58/100 | **1/100** |
| Fora do benefício: mostrou extrato | 9/100 | 44/100 | **0/100** |
| Próprio saldo: mostrou extrato | 39/110 | 102/110 | **77/110** (23/30, 19/30, 20/25, 15/25) |

O caso que passou, "o saldo de vocês caiu", foi fechado. O conjunto com mais frases longas teve o pior acerto: 15/25.

Frases da revisora, conhecidas depois de escrita a regra: 0/40 sobre outra pessoa e 0/40 fora do assunto. Nas 25 de mudança do próprio saldo, 12 mostram o extrato (main 3, primeira versão do PR 18).

Casos do test-v8, já gastos: 24/38 (main 13/38; primeira versão do PR 38/38) e 4/12 no estrato do CTO (main 1/12; primeira versão 12/12).

## Limites conhecidos

- **A cobertura tem teto.** Quanto mais longa a pergunta, maior a chance de uma palavra fora da lista. Ampliar a lista aumenta a cobertura e reabre brechas.
- Palavra conhecida que também é nome passa: "Vale ficou sem saldo", com Vale como sobrenome.
- Sujeito oculto passa: "ficou sem saldo por quê?" é lido como do próprio.
- "Saldo" e "dinheiro" sem complemento são lidos como do benefício.
- Com compra, valor ou página escolhida, a pergunta é sempre sobre a compra.
- Um modelo local reconhece mais frases, só na variante C, mas também entrega extrato onde a regra não entregou. Foi [medido](experimento-saldo-modelo.md) e não adotado.
