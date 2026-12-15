# Calibração de relatos sintéticos M6

A versão 1.1.0 usa categorias e pares independentes do detector. A classificação recebe
somente o relato e o catálogo. Os rótulos selecionam o split e servem para pontuação.
O agrupamento exige unidade resolvida, mesma classe, intervalo máximo de 72 h a partir
do primeiro relato e similaridade Jaccard com ao menos um membro. O limiar de cópias é
0,92. Cópias entram no mesmo grupo sem elevar a contagem distinta.

Em dev, com o vocabulário ajustado, os limiares 0,35 / 0,25 / 0,20 / 0,15 / 0,10 / 0,05
recuperaram respectivamente 0 / 1 / 4 / 13 / 50 / 50 das 56 paráfrases. Todos reuniram
6 cópias e separaram os 44 negativos. Escolhi 0,10, o maior limiar com o melhor resultado.
Os nomes das lojas podem inflar a similaridade. Faltam negativos difíceis da mesma unidade,
classe e período para estimar esse risco. O vocabulário lexical também pode falhar em
sinônimos inéditos.

Execute `python -m evals.m6_eval --split dev`. Em pares, SAME_EPISODE e DUPLICATE são
positivos para coagrupamento. DIFFERENT é negativo. A ausência de unidade resolvida mantém
o relato fora dos grupos, inclusive na avaliação. A contagem por relação mede se o par
ficou junto ou separado. Não mede identificação de cópias como terceira classe.

O arquivo `.local/m6-dev/groups.jsonl` contém somente grupos com dois ou mais relatos
distintos. A primeira detecção é o lote após o segundo relato distinto. A janela inclui
os dias civis do primeiro ao último relato. O arquivo segue ops-alerts v1.0.0 e o sinal
REPORT_CLUSTER é independente dos episódios técnicos. A sobreposição temporal na mesma
unidade não demonstra causalidade.

Para os agregados M5, `python -m scripts.export_ops --out .local/ops.jsonl` usa por padrão
23/11 a 13/12 de 2026 e os relatos de fixtures/m5. Mantenha a data inicial ao atualizar
o lote para preservar o começo dos episódios. A primeira detecção ocorre à meia-noite
local seguinte ao primeiro dia com sinal. Dias consecutivos conservam a identidade e
atualizam a evidência para o último dia. RECENT_ACTIVITY e INSUFFICIENT_DATA são retratos
informativos do último dia, sem decisão sobre elegibilidade.

## Resultado congelado

Código `a0160cab113f703bb30b3a7aa05a4aa228e4348c`, fixtures/m6 v1.1.0, seed 20261215.
Os hashes dos três arquivos foram verificados no executor. Após o commit limpo, uma
execução de `python -m evals.m6_eval --split test --allow-frozen-test` produziu os
[agregados de test](../evals/results/m6-39df9db/test.json). Para revisão, consulte esses
agregados e o [dev](../evals/results/m6-39df9db/dev.json) sem repetir test.

| Classe | Dev acertos | Test acertos | Precisão test | Recall test | F1 test |
|---|---:|---:|---:|---:|---:|
| Aceitação | 11/11 | 3/13 | 1,000 | 0,231 | 0,375 |
| Acesso | 11/11 | 9/13 | 1,000 | 0,692 | 0,818 |
| Cadastro | 11/11 | 7/13 | 1,000 | 0,538 | 0,700 |
| Categoria | 11/11 | 11/13 | 1,000 | 0,846 | 0,917 |
| Outros | 11/11 | 13/13 | 0,333 | 1,000 | 0,500 |
| Terminal | 11/11 | 9/13 | 1,000 | 0,692 | 0,818 |

O macro-F1 caiu de 1,000 (66/66 acertos) para 0,688 (52/78). Os 26 erros foram
classificados como outros. A queda é compatível com baixa generalização lexical,
especialmente em aceitação. O identificador da unidade já vem em 120 dos 144 relatos.
Os demais geraram 12 pedidos de confirmação em cada split. A avaliação não mede
extração de unidade por nome ou bairro nem qualidade do período extraído.

| Pares | TP | FP | FN | TN | Precisão | Recall | F1 | Paráfrases reunidas | Cópias reunidas | Diferentes separados |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Dev | 56 | 0 | 6 | 44 | 1,000 | 0,903 | 0,949 | 50/56 | 6/6 | 44/44 |
| Test | 40 | 0 | 28 | 44 | 1,000 | 0,588 | 0,741 | 34/62 | 6/6 | 44/44 |

O export gerou 19 grupos dev e 22 test. Nenhum coincidiu em unidade e intervalo com
os sete sinais diários da regra M5 entre 23/11 e 13/12. A validação conjunta com
`python -m scripts.validate_ops --detector` no checkout da Forja aceitou 78 registros
(37 do lote M5 e 41 grupos). A cobertura dos pares e a amostra sintética pequena
limitam conclusões sobre convergência de relatos em operação.


O contrato v1 não inclui a classe sugerida na chave. Se dois grupos gerarem o mesmo
ID de REPORT_CLUSTER, a exportação falha antes de abrir o destino e preserva o lote
anterior. A revisão humana é necessária para resolver a colisão.
