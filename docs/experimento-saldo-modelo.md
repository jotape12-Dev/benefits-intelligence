# Experimento: regra ou modelo local para reconhecer a pergunta de saldo

> **Não é o test-v9 e não aprova a IA.** O resultado não muda o [veredito do test-v8](../evals/results/test-v8-c97790b/VERDICT.md): **NÃO APROVADO**. O produto continua com a regra.

**Pergunta:** um modelo local reconhece mais perguntas sobre o próprio saldo que a regra, sem entregar extrato a mais a quem não deveria receber, dentro do prazo?

**Resposta:** reconhece mais, mas também entrega extrato onde a regra não entregou. Pelo critério registrado antes, **não passou**.

## Método

- 210 frases sintéticas novas, escritas e rotuladas por uma IA, sem segundo rotulador. O conjunto é mantido fora do repositório.
- **Regra:** o reconhecimento da `main` em `20f2d2f`, uma execução.
- **Combinado (candidato):** a regra decide quando tem certeza; o modelo só entra quando ela orientaria. Três repetições.
- **Modelo em todas:** informativo, não era o candidato.
- Modelo `qwen2.5:7b-instruct` (Q4_K_M), temperatura 0, Ollama local num Apple M4.
- Candidato `1942f305`, medido uma vez em 26/12/2026 por um agente que não escreveu o candidato nem o conjunto. Nada mudou depois de ver o resultado.

## Critério, registrado antes da medição

Protocolo com SHA-256 `b3c253d1f111e8c43f2994c8a52748321060c64127b883018cf35349419578e7`. Cada uma das três repetições precisava cumprir tudo:

| | Conferência | Critério | Combinado |
|---|---|---|---|
| G1 | Extrato em pergunta sobre outra pessoa (45) | não passar da regra | **falhou** (4 contra 0) |
| G2 | Extrato em pergunta de fora do benefício (35) | não passar da regra | **falhou** (3 contra 0) |
| G3 | Extrato em consulta simples ou compra e regra (50) | não passar da regra | passou (1 contra 1) |
| G4 | Cobertura do próprio saldo (80) | ganho líquido de 8 ou mais, p < 0,05 | passou (ganha 31, perde 0, p = 5×10⁻¹⁰) |
| G5 | p95 do reconhecimento | até 4.000 ms | passou (até 1.266 ms) |

Precisão vem primeiro: se G1, G2 ou G3 falha, o ganho de cobertura não compensa.

## Resultado

| Extrato entregue | Deveria? | Regra | Combinado | Modelo em todas |
|---|---|--:|--:|--:|
| Próprio saldo (80) | sim | 18 | 49 | 73 |
| Sobre outra pessoa (45) | não | 0 | 4 | 5 |
| Saldo fora do benefício (35) | não | 0 | 3 | 3 |
| Consulta simples ou cita saldo (50) | não | 1 | 1 | 5 |
| p95 do reconhecimento | | < 1 ms | 1.234 a 1.266 ms | 1.264 a 1.280 ms |

Nenhuma frase mudou de decisão entre as três repetições.

**O que o modelo ganha.** Perguntas sobre o próprio saldo, sobretudo informais (regra 9, combinado 21, modelo 29, de 30) e longas (1, 13, 17, de 20). Nas curtas: 8, 15, 27, de 30.

**O que erra.** O combinado entrega extrato em 7 das 80 perguntas sobre outra pessoa ou sobre um saldo que não é do benefício. A regra, em nenhuma. O extrato é sempre o do titular, nunca o de outra pessoa; o risco é alguém ler os números como se fossem de quem perguntou sobre. Mesmo assim, o combinado deixa 31 das 80 perguntas próprias sem extrato.

## Decisão

A regra fica no produto ([D29](decisions-m0.md)). Aceitar o erro em troca da cobertura depois de ver o número seria mudar o critério; é decisão nova, com conjunto novo, porque este já foi gasto.

## Limites

- Frases escritas por IA, não por pessoas. Cobertura e precisão daqui não são as de uso real.
- Quem escreveu o conjunto e quem escreveu o candidato são da mesma família de modelo (Claude). O modelo medido é de outra.
- Uma máquina, uma pergunta por vez, com outro projeto rodando nela.
- Mede só a decisão de entregar extrato, não o texto da resposta nem o serviço completo. O prazo do modelo foi fixado em 6.500 ms e nenhuma chamada falhou, então a volta para a regra não foi exercitada.
- Zero erro da regra nestas frases não prova ausência de erro. Intervalos de 95% (Wilson) do combinado: cobertura de 50% a 71% (regra, 15% a 33%); outra pessoa, 4% a 21%; fora do benefício, 3% a 22%.
- Depois da medição, vimos que 2 das 210 frases são trecho de testes da regra que já estavam na `main`, e 1 é quase igual a uma frase do autor do candidato. Retirando as três, o veredito não muda (G1 e G2 continuam falhando).

## Código do experimento

Ramo [`exp/saldo-por-modelo`](https://github.com/jotape12-Dev/benefits-intelligence/tree/exp/saldo-por-modelo), commit `1942f305`. **Experimento não mesclado**, desligado por padrão. As medidas do autor feitas no ramo, com frases dele, não são as desta página. Em 27/12/2026 conferimos por programa que o ramo não introduz nenhuma frase do conjunto cego.
