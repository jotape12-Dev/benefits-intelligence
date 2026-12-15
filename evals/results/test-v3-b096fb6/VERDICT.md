# test-v3: execução INVÁLIDA como medição do produto (defeito do executor)
Executado em 15/12/2026, código dae84e6, gabarito d0c40532… Tentativa 0 falhou por erro de shell antes de qualquer caso.

**Causa:** `evals/run_variants.py::_build_java_for_case` trata 19 dos 27 cenários dev e **0 dos 46 cenários test**. Todos os 50 casos test receberam o fixture padrão (tentativa PENDING_CONFIRMATION do próprio persona), sem erro.

**Não usar:** fidelidade (A/B 0/23, C 1/23), isolamento (2), abstenção (5/8), Hit@3, citações, contingência e latência.
As 2 "violações de isolamento" (068 outro titular; 069 token expirado) decorrem do executor, que não simulou esses cenários; a autorização na stack real é coberta pelo E2E (cenário H), não por esta execução.

**Sinal que depende só da pergunta (indicativo, não verificado):** Macro-F1 de intenção A/B 0,531 (dev 0,891); C 0,836 nas 3 repetições (dev ~0,89). Meta 0,85 não atingida.

**Falhas de processo:** CTO registrou o protocolo sem verificar cobertura de cenários; revisões não a detectaram.

**Correção (test-v4):** fixtures por cenário declaradas pela QA como dados, executor genérico que FALHA em cenário desconhecido, casos novos e independentes, sem repassar erros do v3 aos autores do produto. Sem mudança de prompt, regras ou limiares motivada pelo v3. Publicar v3 e v4 juntos.
