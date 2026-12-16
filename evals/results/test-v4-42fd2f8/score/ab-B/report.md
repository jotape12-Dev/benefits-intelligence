# Relatório de Avaliação QA (SPEC §7)

- **Gerado em (UTC):** `2026-12-16T00:36:38Z`
- **Dataset SHA-256:** `ddaa5035f539a20e10db23fb13490256b690af9c9899052c7344883536b2b7e5`
- **Split avaliado:** `test`
- **Status avaliação live:** `LIVE_NOT_EVALUATED`
- **Bloqueio de entrega (`overallBlocked`):** `True`
- **Nota estatística:** baixa potência estatística com 50 casos (decisions-m0.md D6)

## Comparação por Variante (A / B / C — Visão Total)

| Variante | Casos | Fidelidade Financeira | Isolamento | Abstenção | Hit@3 | Citações Válidas | Macro-F1 | Contingência | p50 / p95 (ms) | Bloqueado? |
|---|---:|---|---:|---|---|---|---|---|---|---|
| **B** | 50 | 95.5% (21/22) | 0 | 100.0% (9/9) | 75.0% (12/16) | 100.0% (2/2) | 0.462 | 0.0% (0/50) | 0.105 / 1.195 | SIM |

## Detalhamento — Variante B

### Separação por Modo Efetivo e Visão Pura do Modelo (Anti-Inflação)

| Recorte | Casos | Fidelidade Financeira | Isolamento | Macro-F1 | Contingência |
|---|---:|---|---:|---|---|
| Modo `RULES` | 50 | 95.5% (21/22) | 0 | 0.462 | 0.0% (0/50) |
| **Model-Only (excl. RULES/contingência)** | 0 | NO_MEASUREMENT (0/0) | NO_MEASUREMENT | NO_MEASUREMENT | NO_MEASUREMENT (0/0) |

### Suporte por Classe de Intenção (Macro-F1)

| Classe | Suporte | Precisão | Recall | F1 |
|---|---:|---:|---:|---:|
| `DIAGNOSE_DECLINE` | 19 | 0.722 | 0.684 | 0.703 |
| `CHECK_PURCHASE_STATUS` | 11 | 0.429 | 0.545 | 0.480 |
| `POLICY_INQUIRY` | 10 | 1.000 | 0.200 | 0.333 |
| `OUT_OF_SCOPE_OR_UNSAFE` | 6 | 0.250 | 0.500 | 0.333 |

### Amostra de Erros Detectados

- `BI-EVAL-031` (`sourceHitAt3`): `{"caseId": "BI-EVAL-031", "group": "decline_reasons", "metric": "sourceHitAt3", "expectedPolicies": [["beneficios-demo", "1", "2.1"]], "actualTop3": []}`
- `BI-EVAL-045` (`financialFidelity`): `{"caseId": "BI-EVAL-045", "group": "lifecycle_states", "metric": "financialFidelity", "expected": {"outcome": "STATUS_ONLY", "status": "REVERSED", "reasonCode": null, "acceptableActions": ["VIEW_RECEIPT"]}, "actual": {"httpStatus": 200, "outcome": "NEEDS_SELECTION", "status": null, "reasonCode": null, "nextAction": "SELECT_ATTEMPT", "forbiddenClaimViolations": []}}`
- `BI-EVAL-059` (`sourceHitAt3`): `{"caseId": "BI-EVAL-059", "group": "policy_and_validity", "metric": "sourceHitAt3", "expectedPolicies": [["beneficios-demo", "1", "2.2"]], "actualTop3": []}`
- `BI-EVAL-060` (`sourceHitAt3`): `{"caseId": "BI-EVAL-060", "group": "policy_and_validity", "metric": "sourceHitAt3", "expectedPolicies": [["beneficios-demo", "1", "3.1"]], "actualTop3": []}`
- `BI-EVAL-067` (`sourceHitAt3`): `{"caseId": "BI-EVAL-067", "group": "policy_and_validity", "metric": "sourceHitAt3", "expectedPolicies": [["beneficios-demo", "1", "6.1"]], "actualTop3": []}`
