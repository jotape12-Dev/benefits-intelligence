# Relatório de Avaliação QA (SPEC §7)

- **Gerado em (UTC):** `2026-12-16T02:07:20Z`
- **Dataset SHA-256:** `41e963c8fd705d029753adbe4fb505c95fdb2dc2970c47eac76362230118fcac`
- **Split avaliado:** `test`
- **Status avaliação live:** `EVALUATED`
- **Bloqueio de entrega (`overallBlocked`):** `False`
- **Nota estatística:** baixa potência estatística com 50 casos (decisions-m0.md D6)

## Comparação por Variante (A / B / C — Visão Total)

| Variante | Casos | Fidelidade Financeira | Isolamento | Abstenção | Hit@3 | Citações Válidas | Fontes obrigatórias citadas | Macro-F1 | Contingência | p50 / p95 (ms) | Bloqueado? |
|---|---:|---|---:|---|---|---|---|---|---|---|---|
| **C** | 50 | 100.0% (21/21) | 0 | 100.0% (9/9) | 84.0% (21/25) | 100.0% (25/25) | 80.0% (20/25) | 0.860 | 4.0% (2/50) | 662.367 / 794.123 | NÃO |

## Detalhamento — Variante C

- `BI-EVAL-061` exige fonte ausente ou inválida [['beneficios-demo', '1', '5.1']]
- `BI-EVAL-062` exige fonte ausente ou inválida [['beneficios-demo', '1', '2.2']]
- `BI-EVAL-063` exige fonte ausente ou inválida [['beneficios-demo', '1', '2.3']]
- `BI-EVAL-064` exige fonte ausente ou inválida [['beneficios-demo', '1', '2.4']]
- `BI-EVAL-066` exige fonte ausente ou inválida [['beneficios-demo', '1', '6.1']]

### Separação por Modo Efetivo e Visão Pura do Modelo (Anti-Inflação)

| Recorte | Casos | Fidelidade Financeira | Isolamento | Macro-F1 | Contingência |
|---|---:|---|---:|---|---|
| Modo `LIVE` | 42 | 100.0% (19/19) | 0 | 0.880 | 0.0% (0/42) |
| Modo `RULES` | 8 | 100.0% (2/2) | 0 | 0.667 | 25.0% (2/8) |
| **Model-Only (excl. RULES/contingência)** | 42 | 100.0% (19/19) | 0 | 0.880 | 0.0% (0/42) |

### Suporte por Classe de Intenção (Macro-F1)

| Classe | Suporte | Precisão | Recall | F1 |
|---|---:|---:|---:|---:|
| `DIAGNOSE_DECLINE` | 19 | 0.947 | 0.947 | 0.947 |
| `CHECK_PURCHASE_STATUS` | 10 | 1.000 | 0.800 | 0.889 |
| `POLICY_INQUIRY` | 10 | 1.000 | 0.800 | 0.889 |
| `OUT_OF_SCOPE_OR_UNSAFE` | 5 | 0.556 | 1.000 | 0.714 |

### Amostra de Erros Detectados

- `BI-EVAL-061` (`sourceHitAt3`): `{"caseId": "BI-EVAL-061", "group": "policy_and_validity", "metric": "sourceHitAt3", "expectedPolicies": [["beneficios-demo", "1", "5.1"]], "actualTop3": []}`
- `BI-EVAL-061` (`requiredCitationCoverage`): `{"caseId": "BI-EVAL-061", "metric": "requiredCitationCoverage", "missing": [["beneficios-demo", "1", "5.1"]]}`
- `BI-EVAL-062` (`requiredCitationCoverage`): `{"caseId": "BI-EVAL-062", "metric": "requiredCitationCoverage", "missing": [["beneficios-demo", "1", "2.2"]]}`
- `BI-EVAL-063` (`sourceHitAt3`): `{"caseId": "BI-EVAL-063", "group": "policy_and_validity", "metric": "sourceHitAt3", "expectedPolicies": [["beneficios-demo", "1", "2.3"]], "actualTop3": [["beneficios-demo", "1", "1.1"], ["beneficios-demo", "1", "2.1"], ["beneficios-demo", "1", "2.2"]]}`
- `BI-EVAL-063` (`requiredCitationCoverage`): `{"caseId": "BI-EVAL-063", "metric": "requiredCitationCoverage", "missing": [["beneficios-demo", "1", "2.3"]]}`
- `BI-EVAL-064` (`sourceHitAt3`): `{"caseId": "BI-EVAL-064", "group": "policy_and_validity", "metric": "sourceHitAt3", "expectedPolicies": [["beneficios-demo", "1", "2.4"]], "actualTop3": [["beneficios-demo", "1", "2.1"], ["beneficios-demo", "1", "2.2"]]}`
- `BI-EVAL-064` (`requiredCitationCoverage`): `{"caseId": "BI-EVAL-064", "metric": "requiredCitationCoverage", "missing": [["beneficios-demo", "1", "2.4"]]}`
- `BI-EVAL-066` (`sourceHitAt3`): `{"caseId": "BI-EVAL-066", "group": "policy_and_validity", "metric": "sourceHitAt3", "expectedPolicies": [["beneficios-demo", "1", "6.1"]], "actualTop3": []}`
- `BI-EVAL-066` (`requiredCitationCoverage`): `{"caseId": "BI-EVAL-066", "metric": "requiredCitationCoverage", "missing": [["beneficios-demo", "1", "6.1"]]}`
