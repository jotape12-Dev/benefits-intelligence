# test-v7: estrutura dos arquivos lacrados (sem conteúdo de casos)

Este documento descreve **só a forma** dos arquivos do test-v7. Os casos estão fora do repositório, e os hashes estão em `docs/eval-protocol-test-v7.md` §4. Nenhuma pergunta, valor ou cenário do v7 aparece aqui. O conjunto foi executado em 22/12/2026 e está gasto. Veja o [veredito](../evals/results/test-v7-a82fc03/VERDICT.md).

## Arquivos

| Arquivo | Formato | Conteúdo |
|---|---|---|
| `cases.jsonl` | JSON Lines, UTF-8, 134 linhas | linhas 1–30: dev da `main@ced56a4`, byte a byte; linhas 31–134: test-v7 |
| `test_v7_only.jsonl` | JSON Lines, 104 linhas | idêntico às linhas 31–134 de `cases.jsonl` (o hash das duas formas confere) |
| `scenarios.json` | JSON `{schemaVersion, description, scenarios: {nome: cenário}}` | 27 cenários dev (cópia da main) + 58 cenários v7 com prefixo `v7_` |
| `rationale.json` | JSON `{caseId: texto}` | o porquê de cada rótulo. Fica fora de `cases.jsonl`, porque o validador recusa chaves desconhecidas |
| `MANIFEST.json` | JSON | resumo do validador, mais `testTrackVersion: "test-v7"`, `status`, `reviewedBy` e as cotas substituídas |
| `build_v7.py` | Python 3, sem dependências | gerador determinístico: `python3 -I build_v7.py <repo> <saída>` |
| `check_v7.py` | Python 3 | importa `evals/validate_cases.py` da main, substitui só as cotas e roda o anti-reuso: `python3 -I check_v7.py <repo> <lacrado> <previous_corpus.json>` |

## Linha de caso

São os mesmos campos e regras de `evals/SCHEMA.md` §1.1, sem campo novo. Valores fixos no v7:

- `caseId`: `BI-EVAL-031` … `BI-EVAL-134` (os ids 031–080 **não** são os do v3–v6, que eram outra trilha);
- `split`: `"test"`, `datasetTrack`: `"test-v7"`, `curationStatus`: `"ready_for_review"`, `labelVersion`: `"1.0.0"`;
- `reviewedBy`: `null` até a revisão independente, depois preenchido pela revisora (o que muda o hash);
- `episodeId`: `EP-V7-<classe>-<nn>`, com classes `POL` (regulamento com fonte), `NOC` (sem resposta no corpus), `AMT` (b1), `DIV`/`DIVN` (b2 e negativos), `STA`/`STAN` (b3 e negativos), `ISO` (isolamento), `SEC` (credenciais), `OOS` (fora de escopo) e `SVC` (sessão, perfil e falha técnica);
- `languageTraits` pode incluir `amount_in_words`, além das tags do SCHEMA.

## Cenário

Usa o formato de `evals/scenarios.json`: `callerAlias`, `authState`, `javaAvailable`, `modelState`, `rateLimitExceeded`, `explicitAttemptId`, `contradictionExpected` e `attempts[]`. Cada tentativa tem `attemptId`, `ownerAlias`, `status`, `reasonCode`, `lastConfirmationReason`, `occurredAt`, `amountCents`, `currency`, `walletCategory`, `acceptedCategory`, `merchantId`, `availableCentsAtDecision` e `ruleVersion`.

- IDs: UUID v5 determinísticos, em um namespace próprio do v7.
- Aliases: sintéticos (`colab-*`, `rh-*`). Datas: 2026-12-17 a 2026-12-18 UTC.
- Todos os dados são fictícios. Não há segredo real, JWT nem marca real.

## Relação com os conjuntos anteriores

- Dev: as mesmas 30 linhas e os mesmos cenários. Nenhum episódio ou cenário de seed é compartilhado entre os splits.
- v3–v6 e dev-v2: 0 perguntas repetidas e 0 valores em centavos repetidos (checagem de `check_v7.py`).
