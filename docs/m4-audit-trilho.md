# Conferência do SPEC §7 (M4) em main@ec3094d — Trilho

Fonte: `SPEC_BENEFITS_INTELLIGENCE_MAESTRI.md` §7. Legenda: **OK** atende · **PARCIAL** · **FALTA** · **N/V** não verificado por mim.
Sem acesso externo: a CI no GitHub não foi consultada.

## Veredito

**M4 não pode ser declarado aprovado em ec3094d.** Há 4 impedimentos de mérito (I1 a I4), 2 de processo (I5 e I6) e 1 decisão pendente do usuário ou do CTO (I7).

## Impedimentos

| # | Item §7 | Estado | Evidência |
|---|---|---|---|
| I1 | "Registrar e corrigir demais metas não alcançadas antes de declarar o marco aprovado" | FALTA | test-v5 (`evals/results/test-v5-f48e0af/VERDICT.md`): Hit@3 B 76% e C 84% (meta ≥ 90%); Macro-F1 B 0,491 (meta 0,85). A correção (recuperação, Vitral) ainda não foi medida. Ela só pode ser medida em amostra nova: o test-v6 está lacrado (`docs/eval-protocol-test-v6.md`, 0b3248e) e não foi executado. Defeitos declarados QA-T1 e QA-T2 seguem abertos. |
| I2 | Utilidade: "avaliadores escolhem a resposta… sem saber a variante; relatar vitórias, empates, amostra" | FALTA | O handoff diz "não medidas". O material da Forja (`docs/human-eval` f830958) está preparado, fora da main e sem resultado. |
| I3 | Citações válidas "100%, com revisão humana da amostra" | PARCIAL | Automática: B 23/23 e C 25/25 no v5. A revisão humana não foi feita (`docs/product-validation.md:21`). |
| I4 | "Demonstrar que o teste detecta regressão ao trocar… a categoria de uma fixture ou a versão de uma fonte em ambiente de teste. Desfazer… e salvar resultado agregado" | PARCIAL | `evals/run_mutation_check.py` altera as **predições** dadas ao avaliador (status de BI-EVAL-001 e citação v0 em BI-EVAL-018), não a fixture nem o corpus. Isso prova que o avaliador detecta erro, não que a suíte detecta regressão do produto. Não há `mutation-check.json` em `evals/results/`. O script não está no Makefile nem na CI. |
| I5 | "A cada mudança, executar formatação, análise estática, tipos, unitários, contrato OpenAPI, migrações em banco limpo, integração PostgreSQL, ponta a ponta local e avaliação determinística" | PARCIAL | `.github/workflows/python.yml` roda install, `make test` e health de `up-python`. `pyproject.toml` define `testpaths = ["tests/unit"]`, então `evals/test_*.py`, `tests/m5`, `tests/m6` e `tests/integration` (Postgres e migrações) não rodam em `make test` nem na CI. Também ficam fora da CI `eval-offline`, `test-integration` e E2E. Rodei localmente evals, m5 e m6: passam, com alguns skips. |
| I6 | "Revisar manualmente o gabarito e registrar sua versão" | PARCIAL | Na main, os 80 casos têm `reviewedBy: null` e `evals/MANIFEST.json` está em `READY_FOR_INDEPENDENT_REVIEW`. A re-revisão existe em outro branch (239ba0b), mas o registro na main não foi atualizado (SCHEMA §3.2). O test-v6 também precisa de revisão independente antes de rodar. |
| I7 | Aceite M4: "Outro desenvolvedor consegue iniciar… seguindo o README" | PARCIAL (decisão) | Os comandos funcionam: reproduzi A–G e L em a7b0144 com `make demo-full`. Porém o Java M1 (dbc956c) e o iOS não estão publicados (handoff: "um terceiro não reproduz o projeto só com os repositórios públicos"). Publicar ou aceitar clone local é decisão do usuário. |

## Itens atendidos

- **Cenários A–L com verificação automática:** OK. A–H e J em `tests/unit/test_orchestrator.py::test_matrix`. I em `test_ai.py` (contingência por timeout ou validação). K em `test_retrieval.py` e na integração Postgres. L e D em `scripts/scenarios.py` e `test-integration`. A, B, C, F e G no README (`make demo`).
- **Conjunto de 80 casos:** OK. Divisão 30/50, cotas por grupo, paráfrases no mesmo split, campos obrigatórios e o validador.
- **Variantes A/B/C:** OK. Custo e tempo comparados; C live com 3 repetições; parâmetros, commit, corpus, modelo e hardware em `CONDITIONS.txt`; custo externo 0.
- **Gates de bloqueio:** OK. Isolamento 0, fidelidade 21/21 e abstenção 9/9 no v5.
- **`summary.json` e `report.md`:** PARCIAL baixo. Existem por execução, com suporte por classe de intenção e amostra de erros. A comparação A/B/C consolidada só está em `VERDICT.md`. Erros por grupo não são tabulados.
- **Separar MVP, IA real e futuros:** PARCIAL baixo. O README separa por fase e limites, mas não tem seção de recursos futuros.
- **Testes de cancelamento, logout e cache entre titulares:** N/V. Não localizei por nome; não afirmo ausência.

## Decisão necessária antes de rodar o test-v6 (não posterior)

A SPEC não diz se as metas de Hit@3 e Macro-F1 valem para o **modo padrão** (`rules`, coluna B) ou para a **melhor variante**. No v5, C atinge a meta de intenção e B não. Escolher o critério depois de ver o v6 seria ajuste posterior. Minha recomendação é que a meta valha para o modo que o produto entrega por padrão. Se o padrão continuar `rules`, B precisa atingi-la; ou o README e o produto passam a declarar `live` como modo de M4, com o `rules` documentado como contingência.
