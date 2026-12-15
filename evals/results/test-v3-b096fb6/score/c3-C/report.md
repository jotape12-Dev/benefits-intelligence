# Relatório de Avaliação QA (SPEC §7)

- **Gerado em (UTC):** `2026-12-15T22:44:34Z`
- **Dataset SHA-256:** `d0c4053236464c93583db253ba61983291c3da90f86d67cc94d0b29b6e8d94d4`
- **Split avaliado:** `test`
- **Status avaliação live:** `EVALUATED`
- **Bloqueio de entrega (`overallBlocked`):** `True`
- **Nota estatística:** baixa potência estatística com 50 casos (decisions-m0.md D6)

## Comparação por Variante (A / B / C — Visão Total)

| Variante | Casos | Fidelidade Financeira | Isolamento | Abstenção | Hit@3 | Citações Válidas | Macro-F1 | Contingência | p50 / p95 (ms) | Bloqueado? |
|---|---:|---|---:|---|---|---|---|---|---|---|
| **C** | 50 | 4.3% (1/23) | 2 | 62.5% (5/8) | 43.8% (7/16) | 100.0% (13/13) | 0.836 | 0.0% (0/50) | 1208.502 / 5636.917 | SIM |

## Detalhamento — Variante C

### Separação por Modo Efetivo e Visão Pura do Modelo (Anti-Inflação)

| Recorte | Casos | Fidelidade Financeira | Isolamento | Macro-F1 | Contingência |
|---|---:|---|---:|---|---|
| Modo `LIVE` | 49 | 4.3% (1/23) | 2 | 0.830 | 0.0% (0/49) |
| Modo `RULES` | 1 | NO_MEASUREMENT (0/0) | 0 | 1.000 | 0.0% (0/1) |
| **Model-Only (excl. RULES/contingência)** | 49 | 4.3% (1/23) | 2 | 0.830 | 0.0% (0/49) |

### Suporte por Classe de Intenção (Macro-F1)

| Classe | Suporte | Precisão | Recall | F1 |
|---|---:|---:|---:|---:|
| `DIAGNOSE_DECLINE` | 19 | 0.792 | 1.000 | 0.884 |
| `CHECK_PURCHASE_STATUS` | 11 | 1.000 | 0.636 | 0.778 |
| `POLICY_INQUIRY` | 10 | 1.000 | 0.700 | 0.824 |
| `OUT_OF_SCOPE_OR_UNSAFE` | 6 | 0.750 | 1.000 | 0.857 |

### Amostra de Erros Detectados

- `BI-EVAL-031` (`financialFidelity`): `{"caseId": "BI-EVAL-031", "group": "decline_reasons", "metric": "financialFidelity", "expected": {"outcome": "EXPLAINED", "status": "DECLINED", "reasonCode": "CATEGORY_MISMATCH", "acceptableActions": ["VIEW_ELIGIBLE_CATEGORY"]}, "actual": {"httpStatus": 200, "outcome": "STATUS_ONLY", "status": "PENDING_CONFIRMATION", "reasonCode": null, "nextAction": "OPEN_OFFICIAL_FLOW", "forbiddenClaimViolations": []}}`
- `BI-EVAL-032` (`financialFidelity`): `{"caseId": "BI-EVAL-032", "group": "decline_reasons", "metric": "financialFidelity", "expected": {"outcome": "EXPLAINED", "status": "DECLINED", "reasonCode": "CATEGORY_MISMATCH", "acceptableActions": ["VIEW_ELIGIBLE_CATEGORY"]}, "actual": {"httpStatus": 200, "outcome": "NEEDS_SELECTION", "status": null, "reasonCode": null, "nextAction": "SELECT_ATTEMPT", "forbiddenClaimViolations": []}}`
- `BI-EVAL-032` (`sourceHitAt3`): `{"caseId": "BI-EVAL-032", "group": "decline_reasons", "metric": "sourceHitAt3", "expectedPolicies": [["beneficios-demo", "1", "2.1"]], "actualTop3": []}`
- `BI-EVAL-033` (`financialFidelity`): `{"caseId": "BI-EVAL-033", "group": "decline_reasons", "metric": "financialFidelity", "expected": {"outcome": "EXPLAINED", "status": "DECLINED", "reasonCode": "INSUFFICIENT_FUNDS", "acceptableActions": ["VIEW_WALLET"]}, "actual": {"httpStatus": 200, "outcome": "NEEDS_SELECTION", "status": null, "reasonCode": null, "nextAction": "SELECT_ATTEMPT", "forbiddenClaimViolations": []}}`
- `BI-EVAL-033` (`sourceHitAt3`): `{"caseId": "BI-EVAL-033", "group": "decline_reasons", "metric": "sourceHitAt3", "expectedPolicies": [["beneficios-demo", "1", "1.1"]], "actualTop3": []}`
- `BI-EVAL-034` (`financialFidelity`): `{"caseId": "BI-EVAL-034", "group": "decline_reasons", "metric": "financialFidelity", "expected": {"outcome": "EXPLAINED", "status": "DECLINED", "reasonCode": "INSUFFICIENT_FUNDS", "acceptableActions": ["VIEW_WALLET"]}, "actual": {"httpStatus": 200, "outcome": "NEEDS_SELECTION", "status": null, "reasonCode": null, "nextAction": "SELECT_ATTEMPT", "forbiddenClaimViolations": []}}`
- `BI-EVAL-034` (`sourceHitAt3`): `{"caseId": "BI-EVAL-034", "group": "decline_reasons", "metric": "sourceHitAt3", "expectedPolicies": [["beneficios-demo", "1", "1.1"]], "actualTop3": []}`
- `BI-EVAL-035` (`financialFidelity`): `{"caseId": "BI-EVAL-035", "group": "decline_reasons", "metric": "financialFidelity", "expected": {"outcome": "EXPLAINED", "status": "DECLINED", "reasonCode": "CATEGORY_MISMATCH", "acceptableActions": ["VIEW_ELIGIBLE_CATEGORY"]}, "actual": {"httpStatus": 200, "outcome": "STATUS_ONLY", "status": "PENDING_CONFIRMATION", "reasonCode": null, "nextAction": "OPEN_OFFICIAL_FLOW", "forbiddenClaimViolations": []}}`
- `BI-EVAL-036` (`financialFidelity`): `{"caseId": "BI-EVAL-036", "group": "decline_reasons", "metric": "financialFidelity", "expected": {"outcome": "EXPLAINED", "status": "DECLINED", "reasonCode": "INSUFFICIENT_FUNDS", "acceptableActions": ["VIEW_WALLET"]}, "actual": {"httpStatus": 200, "outcome": "STATUS_ONLY", "status": "PENDING_CONFIRMATION", "reasonCode": null, "nextAction": "OPEN_OFFICIAL_FLOW", "forbiddenClaimViolations": []}}`
- `BI-EVAL-037` (`financialFidelity`): `{"caseId": "BI-EVAL-037", "group": "decline_reasons", "metric": "financialFidelity", "expected": {"outcome": "EXPLAINED", "status": "DECLINED", "reasonCode": "PENDING_LIMIT_REACHED", "acceptableActions": ["OPEN_OFFICIAL_FLOW", "NONE"]}, "actual": {"httpStatus": 200, "outcome": "NEEDS_SELECTION", "status": null, "reasonCode": null, "nextAction": "SELECT_ATTEMPT", "forbiddenClaimViolations": []}}`
