# Plano de execução M0–M7 (CTO) — escopo ampliado pelo usuário em 15/12/2026

Autorização: executar M0→M7 sem pausa de revisão; M4 é marco intermediário. Live com modelo real: Ollama local autorizado (custo externo zero); modelo `qwen2.5:7b-instruct` (decisão: PT-BR razoável, ~4,7 GB, cabe em 24 GB/M4). Conta paga/chaves: não solicitadas.

Tronco Python (linear, sem reescrita): feat/scaffold → feat/domain → feat/orchestrator → feat/java-adapter → feat/stack. Java: feat/attempt-evidence (beneficios-api-trilho). Gabarito/QA: feat/acceptance-plan (+ feat/e2e). Revisões: feat/spec-review.

Responsáveis (autor / revisor distinto):
- M1 Java: Trilho / Mira. Depois: agregados sanitizados no Java (compat M5) e iOS M7 (Trilho / Mira + QA Prova).
- M2 Python + stack real: Forja / Mira. Depois M6 (painel, fila, `/v1/merchants/nearby`).
- M3 IA: Vitral (retrieval + app/ai) / Mira; integração em feat/integration sobre o tronco. Avaliação live: Vitral + Prova (executor).
- M4 qualidade: Prova (gabarito, executor, E2E) / Mira. Congelar test-v1 só após veredito da Mira.
- M5 dados: gerador + incidentes rotulados: Prova (independente do detector); detector: Vitral; revisão: Mira.
- M6 relatos/painel: classificação e agrupamento: Vitral; painel/API/alternativas: Forja; revisão: Mira.
- M7 iOS: Trilho, QA Prova (XCUITest com serviços locais reais), simulador iPhone 17 Pro iOS 26.5, Xcode 27.3.

Gates: sem integração simulada contada como real; métricas só se executadas; HANDOFF cobre M0–M7.
