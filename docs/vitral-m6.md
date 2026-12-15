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
