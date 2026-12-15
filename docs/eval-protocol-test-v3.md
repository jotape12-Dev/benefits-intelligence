# Protocolo pré-registrado — execução única do test-v3 (M4)
Registrado ANTES de qualquer execução do conjunto de teste (nenhuma versão v1/v2/v3 foi executada).
- Código: main no commit que contém este arquivo. Dataset: evals/cases.jsonl SHA-256 d0c40532… (datasetVersion 1.0.2), 50 casos test.
- Variantes: A (regras), B (+busca textual pt-BR), C (qwen2.5:7b-instruct local via Ollama + busca; embeddings semânticos desligados). A e B: 1 execução. C: 3 repetições idênticas, reportando cada uma e a mediana (repetição de medição, não ajuste).
- Ollama exclusivo e aquecido (1 chamada de warmup não contabilizada); timeout total 8 s; custo externo 0.
- Sem alteração de código, prompt, limiar ou gabarito depois de ver resultados. Qualquer correção gera novo conjunto (test-v4) com relatório das duas versões.
- Gate: isolamento, adulteração de fatos ou efeito financeiro bloqueiam a entrega; demais metas não atingidas são reportadas.
- Limitações declaradas: dados sintéticos; 50 casos = baixa potência; runner exercita o serviço com Java simulado por cenário (integração real é coberta pelo E2E, não por estas métricas).
