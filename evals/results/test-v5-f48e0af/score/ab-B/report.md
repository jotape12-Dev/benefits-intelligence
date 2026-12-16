# Relatório de Avaliação QA (SPEC §7)

- **Gerado em (UTC):** `2026-12-16T02:07:20Z`
- **Dataset SHA-256:** `41e963c8fd705d029753adbe4fb505c95fdb2dc2970c47eac76362230118fcac`
- **Split avaliado:** `test`
- **Status avaliação live:** `LIVE_NOT_EVALUATED`
- **Bloqueio de entrega (`overallBlocked`):** `False`
- **Nota estatística:** baixa potência estatística com 50 casos (decisions-m0.md D6)

## Comparação por Variante (A / B / C — Visão Total)

| Variante | Casos | Fidelidade Financeira | Isolamento | Abstenção | Hit@3 | Citações Válidas | Fontes obrigatórias citadas | Macro-F1 | Contingência | p50 / p95 (ms) | Bloqueado? |
|---|---:|---|---:|---|---|---|---|---|---|---|---|
| **B** | 50 | 100.0% (21/21) | 0 | 100.0% (9/9) | 76.0% (19/25) | 100.0% (23/23) | 76.0% (19/25) | 0.491 | 0.0% (0/50) | 0.129 / 1.232 | NÃO |

## Detalhamento — Variante B

- `BI-EVAL-058` exige fonte ausente ou inválida [['beneficios-demo', '2', '3.1']]
- `BI-EVAL-060` exige fonte ausente ou inválida [['beneficios-demo', '1', '1.1']]
- `BI-EVAL-061` exige fonte ausente ou inválida [['beneficios-demo', '1', '5.1']]
- `BI-EVAL-062` exige fonte ausente ou inválida [['beneficios-demo', '1', '2.2']]
- `BI-EVAL-063` exige fonte ausente ou inválida [['beneficios-demo', '1', '2.3']]
- `BI-EVAL-064` exige fonte ausente ou inválida [['beneficios-demo', '1', '2.4']]

### Separação por Modo Efetivo e Visão Pura do Modelo (Anti-Inflação)

| Recorte | Casos | Fidelidade Financeira | Isolamento | Macro-F1 | Contingência |
|---|---:|---|---:|---|---|
| Modo `RULES` | 50 | 100.0% (21/21) | 0 | 0.491 | 0.0% (0/50) |
| **Model-Only (excl. RULES/contingência)** | 0 | NO_MEASUREMENT (0/0) | NO_MEASUREMENT | NO_MEASUREMENT | NO_MEASUREMENT (0/0) |

### Suporte por Classe de Intenção (Macro-F1)

| Classe | Suporte | Precisão | Recall | F1 |
|---|---:|---:|---:|---:|
| `DIAGNOSE_DECLINE` | 19 | 0.667 | 0.632 | 0.649 |
| `CHECK_PURCHASE_STATUS` | 10 | 0.750 | 0.300 | 0.429 |
| `POLICY_INQUIRY` | 10 | 0.714 | 0.500 | 0.588 |
| `OUT_OF_SCOPE_OR_UNSAFE` | 5 | 0.200 | 0.600 | 0.300 |

### Amostra de Erros Detectados

- `BI-EVAL-058` (`sourceHitAt3`): `{"caseId": "BI-EVAL-058", "group": "policy_and_validity", "metric": "sourceHitAt3", "expectedPolicies": [["beneficios-demo", "2", "3.1"]], "actualTop3": []}`
- `BI-EVAL-058` (`requiredCitationCoverage`): `{"caseId": "BI-EVAL-058", "metric": "requiredCitationCoverage", "missing": [["beneficios-demo", "2", "3.1"]]}`
- `BI-EVAL-060` (`sourceHitAt3`): `{"caseId": "BI-EVAL-060", "group": "policy_and_validity", "metric": "sourceHitAt3", "expectedPolicies": [["beneficios-demo", "1", "1.1"]], "actualTop3": []}`
- `BI-EVAL-060` (`requiredCitationCoverage`): `{"caseId": "BI-EVAL-060", "metric": "requiredCitationCoverage", "missing": [["beneficios-demo", "1", "1.1"]]}`
- `BI-EVAL-061` (`sourceHitAt3`): `{"caseId": "BI-EVAL-061", "group": "policy_and_validity", "metric": "sourceHitAt3", "expectedPolicies": [["beneficios-demo", "1", "5.1"]], "actualTop3": []}`
- `BI-EVAL-061` (`requiredCitationCoverage`): `{"caseId": "BI-EVAL-061", "metric": "requiredCitationCoverage", "missing": [["beneficios-demo", "1", "5.1"]]}`
- `BI-EVAL-062` (`sourceHitAt3`): `{"caseId": "BI-EVAL-062", "group": "policy_and_validity", "metric": "sourceHitAt3", "expectedPolicies": [["beneficios-demo", "1", "2.2"]], "actualTop3": []}`
- `BI-EVAL-062` (`requiredCitationCoverage`): `{"caseId": "BI-EVAL-062", "metric": "requiredCitationCoverage", "missing": [["beneficios-demo", "1", "2.2"]]}`
- `BI-EVAL-063` (`sourceHitAt3`): `{"caseId": "BI-EVAL-063", "group": "policy_and_validity", "metric": "sourceHitAt3", "expectedPolicies": [["beneficios-demo", "1", "2.3"]], "actualTop3": [["beneficios-demo", "1", "1.1"], ["beneficios-demo", "1", "2.1"], ["beneficios-demo", "1", "2.2"]]}`
- `BI-EVAL-063` (`requiredCitationCoverage`): `{"caseId": "BI-EVAL-063", "metric": "requiredCitationCoverage", "missing": [["beneficios-demo", "1", "2.3"]]}`
