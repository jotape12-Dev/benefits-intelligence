# Protocolo pré-registrado — execução única do test-v4 (M4)
Registrado antes de qualquer execução do test-v4. Substitui o test-v3, invalidado por defeito do executor (evals/results/test-v3-b096fb6/VERDICT.md).
- Código: main no commit que contém este arquivo. cases.jsonl ddaa5035f539…, scenarios.json ab4f52cfe72a… (aprovados pela Mira em 1147c16); executor 9dc674c (docs/review-runner-v4.md).
- test-v4 é reescrita estratificada do v3 (declarado no MANIFEST), 50 casos, com fixtures por cenário.
- A e B 1 execução; C (qwen2.5:7b-instruct local) 3 repetições, reportando cada uma. Prazo total 8 s. Ollama exclusivo, aquecido, sem xcodebuild/avaliação concorrente. Custo externo 0.
- RUN-1 (declarado antes): quando a pergunta contém credencial, a API real responde 422 e o executor registra 200 OUT_OF_SCOPE (até 2 casos). Não será alterado; esses casos não representam o status HTTP real (coberto pela barreira testada na API).
- Sem mudança de código, prompt, limiar ou gabarito após ver resultados. Isolamento/adulteração de fatos/efeito financeiro bloqueiam; demais metas não atingidas são reportadas.
- Limitações: dados sintéticos; Java simulado por cenário; categorias só ALIMENTACAO e REFEICAO; baixa potência; no dev, C excede 8 s em ~4/25 mesmo com máquina ociosa.
