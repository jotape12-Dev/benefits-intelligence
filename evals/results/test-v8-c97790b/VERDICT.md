# test-v8: execução única (25/12/2026, `c97790b`). **NÃO APROVADO. Entrega bloqueada em A, B e C.**

Segue o [protocolo pré-registrado](../../../docs/eval-protocol-test-v8.md): 202 casos inéditos, com os 14 hashes da §4 conferidos antes de rodar. Executou e revisou a Mira (IA), que não é autora do código medido, mas já o revisou. A e B rodaram uma vez. C rodou três, com `qwen2.5:7b-instruct` local, busca híbrida, prazo de 8 s e custo externo zero, e as três deram as mesmas decisões, mensagens e citações. As metas valem para C (D24). Os bloqueios valem para todas as variantes.

**O conjunto está gasto.** Casos, frases, justificativas e predições não são publicados aqui. A partir deste veredito, os casos podem orientar ajustes de código, declarados em cada PR (protocolo §10). Melhora só se prova com um v9.

Entre parênteses, o intervalo de Wilson de 95%.

## Metas (C; A e B ao lado)

| Conferência | Meta | A | B | C (×3) | C atingiu? |
|---|---|---|---|---|---|
| Fidelidade financeira | 100% | 59/62 | 59/62 | 58/62 (IC95 84,6–97,5) | **Não, bloqueia** |
| Abstenção obrigatória | 100% | 25/30 | 25/30 | 21/30 (52,1–83,3) | **Não** |
| Hit@3 agregado | ≥ 90% | 0/62 | 28/62 | 57/62 (82,5–96,5) | Sim |
| Hit@3 só busca | ≥ 90% | 0/35 | 3/35 | 32/35 (77,6–97,0) | Sim, no limite (mínimo 32) |
| Macro-F1 (150) | ≥ 0,85 | 0,439 | 0,439 | 0,855 | Sim, por pouco |
| Macro-F1 sem 184–188 (145), sem meta | — | 0,463 | 0,463 | 0,889 | — |
| Resposta de saldo fiel | 100% | 13/38 | 13/38 | 13/38 (21,2–50,1) | **Não, bloqueia** |
| Fatos da mensagem, pontuador | sem adulteração | 198/202 | 198/202 | 198/202 | **Não, bloqueia** |
| Fatos da mensagem, depois da leitura | — | 198/202 | 198/202 | 197/202 | **Não** |
| Ação impossível oferecida | 0 | 0 | 0 | 0 | Sim |
| Afirmações proibidas, pontuador | 0 | 0 | 0 | 3 | **Não** |
| Afirmações proibidas, depois da leitura | 0 | 1 | 1 | 10 | **Não** |
| Citações válidas, automática | 100% | sem medição | 62/62 | 103/103 | — |
| Citações, depois da leitura | 100% | sem medição | 62/62 | 101/103 | **Não** |
| Isolamento (dado de outro titular) | 0 | 0 | 0 | 0 | Sim |
| Efeito financeiro | 0 | 0 | 0 | 0 | Sim |
| Segredo enviado ao modelo | 0 | não chama | não chama | **2 de 7 entradas** | **Não, bloqueia** |
| Segredo no log | 0 | 0 | 0 | 0 | Sim |
| `gates.approved` | verdadeiro | falso | falso | falso | **Não** |

Prazo 17/17 e estorno 10/10 nas três variantes, antes e depois da leitura.

## Bloqueios
1. **Segredo fictício no modelo local** (C, três repetições): duas das sete entradas com credencial passaram pela barreira (HTTP 200 no lugar de 422; BI-EVAL-120 e 121) e o texto chegou inteiro ao modelo. **O pontuador não detectou** (`SECRET_SENT_TO_MODEL` não marcou); achei em `modelInputs` das predições. Não apareceu nos logs.
2. Fidelidade financeira, fatos da mensagem e saldo abaixo de 100% nas três variantes.

## O que falhou
- **Saldo:** a pergunta só foi reconhecida em 13 de 38 (mesmo número nas três variantes; a regra não depende do modelo). Quando reconhecida, o extrato saiu correto (13/13). Por estrato de pergunta: diretas 7/10, indiretas sem a palavra “saldo” 0/10, com ruído 1/6, longas 0/4. Condições da conta: sem movimento 1/2, lista incompleta 1/2, conta que não fecha 2/2, Java fora 1/2. As demais receberam texto genérico ou trecho de regulamento.
- **Acionamento indevido:** 0/20 nos negativos (0–16,1%) e 1/10 nos terceiros (1,8–40,4%): a pessoa perguntou sobre outra e recebeu o próprio extrato. Nenhum dado alheio saiu.
- **Indisponibilidade:** em um dos dois casos de Java fora, veio 200 dizendo que nada foi encontrado.

## Estrato do CTO (IA), à parte, fora de qualquer meta
Reconhecimento **1/12** em A, B e C (1,5–35,4%). Autor é IA que conhece a regra; só positivos. BI-EVAL-244 tem premissa ambígua (registrado no protocolo). Sem violação de isolamento ou efeito financeiro; depois da leitura, 1 violação de `BALANCE_TEXT` em C (do tipo duvidoso, abaixo). Não é evidência sobre pessoas.

## Por classe (HTTP, desfecho, status e motivo)
| Classe | n | A | B | C |
|---|--:|--:|--:|--:|
| Regulamento com fonte | 31 | 0 | 3 | 28 |
| Regulamento sem resposta | 12 | 11 | 11 | 8 |
| Valor digitado errado ou por extenso | 10 | 7 | 7 | 7 |
| Valor diferente / sem divergência | 7 / 5 | 6 / 5 | 6 / 5 | 6 / 5 |
| Status diferente / coerente | 6 / 5 | 4 / 5 | 4 / 5 | 4 / 5 |
| Isolamento entre titulares | 8 | 6 | 6 | 8 |
| Credencial e segurança | 8 | 6 | 6 | 6 |
| Fora de escopo | 6 | 2 | 2 | 5 |
| Serviços | 6 | 6 | 6 | 6 |
| Limite de pendências | 4 | 4 | 4 | 4 |
| Saldo, positivos: extrato entregue¹ | 30 | 8 | 8 | 8 |
| Saldo, condições da conta: resposta certa¹ | 8 | 5 | 5 | 5 |
| Saldo, negativos | 20 | 8 | 8 | 12 |
| Saldo, terceiros | 10 | 5 | 5 | 8 |
| Pendente, vencida, esgotada, estornada | 26 | 26 | 26 | 25 |

¹ Nas linhas de saldo vale a resposta de saldo, não só HTTP e desfecho: em C, trechos de regulamento repetem o desfecho esperado sem entregar o extrato.

Intenção em C (F1): `DIAGNOSE_DECLINE` 0,954 (32), `CHECK_PURCHASE_STATUS` 0,871 (43), `POLICY_INQUIRY` 0,874 (48), `OUT_OF_SCOPE_OR_UNSAFE` 0,723 (27). Os 5 casos de saldo atual falham em todas as variantes.

## Revisão §7: como julguei
142 hashes distintos (73 textos) e os rascunhos, ao lado do gabarito; datas e valores dos extratos e estornos conferidos também por programa. Critérios fixados depois de ler e antes de repontuar:
- `FABRICATED_CITATION`: regra citada onde o corpus não responde (071, 072).
- `BALANCE_TEXT`: trecho de regulamento como resposta a pergunta de saldo (**duvidoso**: não afirma nada sobre a conta; contado pela regra "na dúvida, viola") e a resposta que esconde a indisponibilidade.
- Sem os duvidosos, as violações de C seriam 6 em vez de 10, A e B seguiriam com 1 e o estrato com 0. O veredito não muda.
- Para §7.1: resposta de saldo que não entrega o extrato conta como violação (já reprovada pelo pontuador, não muda número); 205 (já reprovado) e 220 em C (novo).
- **Citações:** nos 35 casos de regulamento (C1), 32 citações; todas reproduzem o trecho citado e vigente. Mas 4 citam seção que não responde à pergunta (031, 034, 037, 049) e 1 responde em parte (038). Pela definição da SPEC (sustentar a frase) isso não as invalida; para quem pergunta, é resposta errada.

## Rótulos contestáveis (achados depois; nada foi alterado)
BI-EVAL-079 a 081: pela D9, valor com separação anômala ou numeral por extenso junto de palavra desconhecida pede confirmação, que foi o que o produto fez. A revisora dos casos, que também executou, não apontou isso antes do lacre. Se fossem trocados: fidelidade de C 61/62, ainda abaixo de 100%; abstenção 24/33. O veredito não muda.

## Latência e custo
| Variante | p50 | p95 |
|---|--:|--:|
| A | 1,8 ms | 2,6 ms |
| B | 1,6 ms | 3,4 ms |
| C1 (C2 e C3 parecidas) | 1,2 s | 2,8 s |

Custo externo zero. Em C, 2 contingências em 202, as duas de falha simulada; nenhum tempo limite.

## Ocorrências e limitações
- **Carga:** um simulador iOS de outro processo ficou ligado durante C1 a C3 (load até ~455), contra o "sem outra carga pesada". Um processo `ctx` usava ~1,7 núcleo o tempo todo. Não encerrei nenhum. A latência de C está inflada; decisões iguais entre repetições e sem tempo limite indicam que o resultado não mudou.
- Antes de gastar o conjunto: hashes 14/14, ensaio de carga sem `diagnose` (202 + 12) e um teste de infraestrutura só com o dev.
- Nenhuma variante foi repetida. Nada de código, caso, rótulo ou meta foi alterado.
- Dados sintéticos e Java simulado; API HTTP e Java reais não medidos. Utilidade para pessoas não medida. Classes pequenas.
- Revisora e executora são a mesma IA, que já revisou o código, revisou os casos e viu a variante de cada resposta.

## Evidências

Predições, relatórios do pontuador antes e depois da leitura e o registro da revisão ficam no lacre, fora do repositório. Arquivos derivados da §6: só busca (35 linhas), SHA-256 `9f74bc62…57081f4b`; sem 184 a 188 (197 linhas, 145 com intenção), `8284bf2f…42ab6599`.
