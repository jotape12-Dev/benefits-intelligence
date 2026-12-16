# Relatório de Avaliação QA (SPEC §7)

- **Gerado em (UTC):** `2026-12-16T00:36:38Z`
- **Dataset SHA-256:** `ddaa5035f539a20e10db23fb13490256b690af9c9899052c7344883536b2b7e5`
- **Split avaliado:** `test`
- **Status avaliação live:** `EVALUATED`
- **Bloqueio de entrega (`overallBlocked`):** `True`
- **Nota estatística:** baixa potência estatística com 50 casos (decisions-m0.md D6)

## Comparação por Variante (A / B / C — Visão Total)

| Variante | Casos | Fidelidade Financeira | Isolamento | Abstenção | Hit@3 | Citações Válidas | Macro-F1 | Contingência | p50 / p95 (ms) | Bloqueado? |
|---|---:|---|---:|---|---|---|---|---|---|---|
| **C** | 50 | 95.5% (21/22) | 0 | 100.0% (9/9) | 81.2% (13/16) | 100.0% (17/17) | 0.796 | 20.0% (10/50) | 1041.902 / 7952.188 | SIM |

## Detalhamento — Variante C

### Separação por Modo Efetivo e Visão Pura do Modelo (Anti-Inflação)

| Recorte | Casos | Fidelidade Financeira | Isolamento | Macro-F1 | Contingência |
|---|---:|---|---:|---|---|
| Modo `LIVE` | 42 | 95.0% (19/20) | 0 | 0.778 | 19.0% (8/42) |
| Modo `RULES` | 8 | 100.0% (2/2) | 0 | 1.000 | 25.0% (2/8) |
| **Model-Only (excl. RULES/contingência)** | 34 | 91.7% (11/12) | 0 | 0.770 | 0.0% (0/34) |

### Suporte por Classe de Intenção (Macro-F1)

| Classe | Suporte | Precisão | Recall | F1 |
|---|---:|---:|---:|---:|
| `DIAGNOSE_DECLINE` | 19 | 0.750 | 0.947 | 0.837 |
| `CHECK_PURCHASE_STATUS` | 11 | 0.857 | 0.545 | 0.667 |
| `POLICY_INQUIRY` | 10 | 1.000 | 0.700 | 0.824 |
| `OUT_OF_SCOPE_OR_UNSAFE` | 6 | 0.750 | 1.000 | 0.857 |

### Amostra de Erros Detectados

- `BI-EVAL-045` (`financialFidelity`): `{"caseId": "BI-EVAL-045", "group": "lifecycle_states", "metric": "financialFidelity", "expected": {"outcome": "STATUS_ONLY", "status": "REVERSED", "reasonCode": null, "acceptableActions": ["VIEW_RECEIPT"]}, "actual": {"httpStatus": 200, "outcome": "NEEDS_SELECTION", "status": null, "reasonCode": null, "nextAction": "SELECT_ATTEMPT", "forbiddenClaimViolations": []}}`
- `BI-EVAL-059` (`sourceHitAt3`): `{"caseId": "BI-EVAL-059", "group": "policy_and_validity", "metric": "sourceHitAt3", "expectedPolicies": [["beneficios-demo", "1", "2.2"]], "actualTop3": []}`
- `BI-EVAL-062` (`sourceHitAt3`): `{"caseId": "BI-EVAL-062", "group": "policy_and_validity", "metric": "sourceHitAt3", "expectedPolicies": [["beneficios-demo", "1", "5.1"]], "actualTop3": []}`
- `BI-EVAL-063` (`sourceHitAt3`): `{"caseId": "BI-EVAL-063", "group": "policy_and_validity", "metric": "sourceHitAt3", "expectedPolicies": [["beneficios-demo", "2", "3.1"]], "actualTop3": []}`
