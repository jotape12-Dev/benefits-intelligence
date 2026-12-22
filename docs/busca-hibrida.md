# Busca híbrida de normas

Em `AI_MODE=live` com modelo local autorizado, a busca soma EmbeddingGemma 300M (pgvector, cosseno) à busca textual (FTS). Em `rules` e `replay` nada muda: só FTS, sem Ollama. `ENABLE_SEMANTIC_SEARCH=false` desliga o embedding em live.

## Por que mudar

O FTS exige termos em comum com a norma. Paráfrase, gíria e erro de digitação voltam vazios mesmo quando a resposta existe. O híbrido tinha sido descartado na [D17](d17-dev.md) porque sempre devolvia a norma mais próxima, inclusive sem resposta no corpus. Faltava um critério de abstenção.

## Quando responde

A norma mais similar precisa cumprir uma das condições:

1. similaridade de pelo menos **0,44**; ou
2. similaridade de pelo menos **0,36** e presença no top 3 do FTS. Dois métodos independentes concordam.

Fora disso a busca volta vazia e a resposta é `INSUFFICIENT_EVIDENCE`. Vigência e categoria de carteira continuam filtradas antes da pontuação. As listas são fundidas por RRF, e o empate é decidido pela similaridade. Antes era pelo ID, ordem sem significado. Quando a pergunta cita as duas carteiras, a melhor norma comum vem antes das exclusivas, como no FTS.

## Medição

**Nada aqui comprova melhora do produto.** O [test-v7](../evals/results/test-v7-a82fc03/VERDICT.md) reprovou a versão anterior a esta mudança, e nenhum conjunto inédito mediu a atual. As linhas do v7 abaixo usam casos já gastos.

Busca isolada, com a intenção correta dada. IC95% de Wilson. "Calibração" reúne dev-v1, dev-v2, perguntas de conjuntos de teste já gastos (v1 a v5) e metade de um conjunto novo de frases do autor. "Fechada" é a outra metade, escrita antes dos ajustes e aberta com os limiares decididos. Depois dela só entrou a regra das duas carteiras, que não alterou seus números. O v7 já estava gasto e serve só de diagnóstico.

| Conjunto | Medida | FTS | Híbrida |
|---|---|---:|---:|
| Calibração | Hit@3 | 55/72 (65–85%) | 69/72 (88–99%) |
| Calibração | Hit@1 | 47/72 (54–75%) | 62/72 (76–92%) |
| Calibração | Abstenção sem resposta | 13/14 | 13/14 |
| Fechada | Hit@3 | 9/20 (26–66%) | 17/20 (64–95%) |
| Fechada | Hit@1 | 9/20 (26–66%) | 16/20 (58–92%) |
| Fechada | Abstenção sem resposta | 6/8 (41–93%) | 6/8 (41–93%) |
| v7 (diagnóstico) | Hit@3 | 24/31 (60–89%) | 28/31 (75–97%) |
| v7 (diagnóstico) | Hit@1 | 19/31 (44–76%) | 26/31 (67–93%) |
| v7 (diagnóstico) | Abstenção sem resposta | 8/12 (39–86%) | 10/12 (55–95%) |

A busca isolada levou p50 de 13 ms e p95 de até 29 ms com o embedding quente (Apple M4, Ollama no host). O FTS leva cerca de 1 ms. Com o modelo frio a consulta pode passar do prazo de 2 s e cair em FTS.

**A abstenção não melhorou nos conjuntos medidos antes do v7**: 13/14 na calibração e 6/8 na metade fechada, iguais ao FTS. O ganho de 8 para 10 em 12 aparece só no v7, já gasto. Hit@3 e Hit@1 subiram nesses conjuntos, já vistos ou escritos pelo autor. Isso não prova melhora em perguntas inéditas.

## Falhas

- O índice semântico é criado na partida, com prazo total de 30 s. Se falhar, a API sobe com FTS, e uma requisição por minuto tenta indexar de novo por até 2,5 s.
- Na requisição, o embedding usa no máximo 2 s e nunca mais do que resta do prazo total menos 0,5 s, reservado ao FTS. Sem tempo para indexar e consultar (4,5 s mais a reserva), a requisição vai direto ao FTS e não gasta a tentativa.
- Nas perguntas sem compra vinculada, o classificador também deixa 1,5 s para a busca. Se o modelo não responder até lá (cerca de 6,4 s no prazo padrão), a intenção vem das regras, com a contingência `model_timeout`. Antes, um modelo frio ou lento podia gastar os 8 s e levar a pergunta de política a 503 com o banco saudável.
- Um erro do banco durante a indexação falha aquela requisição. As seguintes usam FTS até a nova tentativa.
- Qualquer falha do embedding responde por FTS, com a contingência `embedding_unavailable` e aviso no log sem o texto da pergunta.
- A versão do índice inclui o digest do modelo. Pesos novos geram outro índice, mas só depois de reiniciar a API: a versão é lida uma vez.
- A consulta passa pela mesma barreira de credencial e máscara de valores do classificador. O endereço aceito é o mesmo do modelo local.

## Limites

- **Os limiares valem só para este modelo e este corpus de 11 trechos.** Os 0,44 e 0,36 saíram de 72 perguntas com resposta e 14 sem. Trocar o modelo ou ampliar o corpus exige recalibrar.
- **Há risco real de sobreajuste.** Com 14 e 8 perguntas sem resposta, os conjuntos são pequenos demais para afirmar que a abstenção se mantém em perguntas inéditas. Só um conjunto novo pode mostrar isso.
- **A separação não é limpa.** Há perguntas sem resposta com similaridade maior que a de perguntas com resposta. Um tema vizinho do corpus ainda pode receber uma norma verdadeira que não responde à pergunta. Perto do limiar, a mudança troca acertos: um caso do v7 que o FTS recuperava passou a voltar vazio.
- As frases novas são do mesmo autor da mudança. A metade fechada reduz o viés, mas não o elimina.
- Citar só a carteira errada ainda exclui a norma exclusiva da outra, regra herdada do FTS.

## Avaliar

`evals.run_variants` usa em C live a mesma busca da API. `--c-retrieval fts` isola o efeito do classificador. Sem `embeddinggemma:300m` instalado, C híbrida recusa iniciar em vez de medir FTS por engano.
