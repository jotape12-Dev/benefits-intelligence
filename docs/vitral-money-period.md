# Recorte aprovado após revisão de bff4c75

Vitral, branch `feat/vitral-money-period`, base main `355f498`. A decisão do CTO substitui o checkpoint anterior. Somente leitura de reais com centavos e mês relativo são aproveitados. Prompt, ranking, ampliação de decimal solto e alteração de D9 ficam fora desta branch. Os números de replay do checkpoint anterior não são métricas desta entrega.

## Reais com centavos

O parser consome a expressão inteira com unidades por extenso, incluindo concordância informal em “centavo”. Um único dígito de centavos vale sua quantidade inteira, enquanto a fração decimal conserva a interpretação monetária anterior. Não se ampliam as formas monetárias reconhecidas para decimais sem unidade ou contexto já aceito pela base.

Os testes sintéticos verificam centavos de um e dois dígitos, zero centavo, contradição real de valor e fração decimal. As regressões de Mira com sobra, taxa, valor faltante e quilometragem permanecem sem falso conflito. Uma pergunta de recusa sobre compra aprovada conserva o comportamento de D9 da main. `make test` neste passo passou com 413 testes e nove pulados pelas condições da suíte.

## Mês do ano corrente

A normalização relativa só se aplica a um nome de mês seguido de “deste/desse/neste/nesse ano”. Usa o ano UTC do relógio recebido. Não substitui “no ano”, preservando a leitura de “no ano de 2026”. Os testes incluem meses diferentes, ano explícito anterior, ano isolado e a fronteira de vigência em “antes de julho deste ano”. Não foi acrescentada interpretação de ano passado ou outro período nesta entrega.

`make test` final passou com Ruff, mypy, 421 testes aprovados e nove pulados pelas condições da suíte. Os logs locais são `.local/make-money.log` e `.local/make-period.log`. A diferença contra a base contém somente as duas mudanças, seus testes e este relatório. Nenhuma melhoria de classificação ou ranking é alegada. Não se repetiu live nem replay, pois essas alterações não dependem de modelo. 058 e 065 continuam como limitações, conforme a decisão anterior. Checkout entregue para revisão independente, sem push ou merge.
