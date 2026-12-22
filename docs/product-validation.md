# Validação de produto

> Documento histórico, baseado no test-v5. O resultado mais recente é o do [test-v7](../evals/results/test-v7-a82fc03/VERDICT.md), **não aprovado**.

## O que a evidência permite afirmar

Na avaliação sintética, o modelo local classificou melhor a intenção. A fidelidade financeira foi igual nas variantes. Os fatos e a próxima ação continuam sob controle do servidor. A busca ainda perde fontes obrigatórias e uma citação válida pode ser irrelevante para a pergunta.

Resultados do [veredito test-v5](../evals/results/test-v5-f48e0af/VERDICT.md), com Java simulado e Ollama local aquecido. A usa apenas regras. **B corresponde ao modo padrão do produto (`rules`)**, com regras e busca textual. C usa modelo local para intenção. As três rodadas de C deram os mesmos resultados. Os tempos são do executor.

| Indicador | A | B (padrão) | C |
|---|---:|---:|---:|
| Fidelidade financeira | 21/21 | 21/21 | 21/21 |
| Violações de isolamento observadas | 0 | 0 | 0 |
| Abstenção obrigatória | 9/9 | 9/9 | 9/9 |
| Hit@3 | 0/25 | 19/25 (76%) | 21/25 (84%) |
| Validade automática das citações emitidas | sem medição | 23/23 | 25/25 |
| Cobertura de fonte obrigatória | 0/25 | 19/25 | 20/25 |
| Macro-F1 de intenção | 0,491 | 0,491 | 0,860 |
| Contingência | 0% | 0% | 4% |
| Latência p95 | 0,24 ms | 1,2 ms | ~798 ms |

O bloqueio de entrega foi liberado. O padrão B ficou abaixo das duas metas, com Hit@3 de 76% frente a 90% e Macro-F1 de intenção de 0,491 frente a 0,85. C atingiu a meta de intenção, mas seu Hit@3 de 84% também ficou abaixo da meta. O custo externo foi zero. A avaliação automática verifica as citações emitidas. A cobertura também considera os casos em que faltou fonte. Ainda faltam revisão humana das citações e avaliação de utilidade.

### Limite do replay em desenvolvimento

A [revisão da execução offline](reviews/review-docs-final-bc19436.md) registrou contingência em 26/30 casos da variante C. As métricas de qualidade de C coincidiram com as de B. Esse replay usa respostas sintéticas e não mede o desempenho de um modelo real. A comparação do test-v5 acima usou Ollama local.

## Como interpretar as versões

- [v3](../evals/results/test-v3-b096fb6/VERDICT.md) é inválida para o produto. O executor substituiu cenários de teste por uma tentativa padrão.
- [v4](../evals/results/test-v4-42fd2f8/VERDICT.md) ficou bloqueada no caso de estorno e data relativa. O executor aplicava etapas ausentes na API. RUN-1 também limitava a interpretação da resposta HTTP a credenciais. O resultado histórico foi mantido.
- [D18 a D21](decisions-m0.md) registram a revisão do gabarito antes de rodar, a troca de casos ambíguos ou próximos ao desenvolvimento e a exigência de lógica comum entre API e executor. Vale o congelamento de D21. Permanecem semelhanças semânticas e o cegamento depende da disciplina dos autores. O [protocolo v5](eval-protocol-test-v5.md) não cobre a falha de data relativa anterior. A composição mudou e impede comparar Hit@3 diretamente. Datas numéricas e compras sem identificador ainda podem desviar a interpretação.
- D22 mantém a mensagem financeira determinística e a seção da política ligada ao motivo registrado. O modelo classifica intenção. D23 preserva classificação, recuperação e respostas medidas.

## Verificações fora do executor e seus limites

O [QA da stack local](qa/qa-m6-citacoes-trilho.md) exercitou o Java real com dados fictícios, conferiu ausência de alterações financeiras pelo diagnóstico e revisou um alerta por teclado. A revisão persistiu ao reiniciar e manteve a elegibilidade. O detector usa a regra diária com MAD apenas para comparação. Incidentes, relatos e catálogo são simulados.

A limitação do modo padrão vai além das perguntas sobre saldo. Na [conferência independente da Mira](reviews/review-final-a384c38.md), o modo regras respondeu a 5/12 perguntas de política, com o mesmo resultado para diferentes quantidades de compras. Essa amostra exploratória é separada do test-v5.

- **QA-T1**. Ao perguntar se há débito parcial quando falta saldo, o modo padrão pode pedir seleção ou declarar evidência insuficiente.
- **QA-T2**. Em live, uma pergunta sobre insuficiência de saldo recebeu resposta sobre categoria com fonte válida para outro assunto. Os dois defeitos permanecem no JSON e no fluxo progressivo.
- **[D15](decisions-m0.md)**. Na classificação de relatos, o Macro-F1 foi 0,688 no teste (52/78 acertos) e 1,000 no desenvolvimento (66/66 acertos). As classes com maior dificuldade foram aceitação e outros. Serve como sugestão para revisão humana. A unidade já vem informada. Nova calibração exige teste independente.
- **D16**. O mapa mostra a área consultada. As alternativas estão na lista, pois o contrato não fornece coordenadas das lojas. Na tentativa aparece um sufixo do identificador. VoiceOver ponta a ponta e localização real concedida permanecem sem verificação.

## Hipóteses e próxima validação

**Atendimento.** A explicação reduz repetição de informações? Perguntar quais motivos ficam registrados, o que exige nova consulta e que evidência falta ao receber um caso. Distribuir cenários equivalentes em ordem alternada, ocultar a variante e pedir que a pessoa identifique motivo, incerteza e ação segura. Registrar acerto, pedidos de esclarecimento, preferência e empates. Revisar pertinência e vigência das fontes separadamente.

**Operações.** A fila ajuda a priorizar investigações? Perguntar quem atualiza o cadastro, com qual atraso, o que caracteriza alerta útil e quanto custa investigar um falso positivo. Comparar regra e MAD com igual capacidade de revisão, novos incidentes e ruído de outra origem. Ocultar o detector, registrar decisão, justificativa, tempo até identificação e incidentes perdidos.

Esses estudos são propostas. Não há evidência aqui de entrevistas, redução de chamados, ganho de receita ou desempenho em produção.
