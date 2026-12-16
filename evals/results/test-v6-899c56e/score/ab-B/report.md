# Relatório de Avaliação QA (SPEC §7)

- **Gerado em (UTC):** `2026-12-16T13:59:38Z`
- **Dataset SHA-256:** `6717189a87a64bf71a0814619645ff106d766e6fc6de030d5d5871a51f29d463`
- **Split avaliado:** `test`
- **Status avaliação live:** `LIVE_NOT_EVALUATED`
- **Bloqueio de entrega (`overallBlocked`):** `True`
- **Nota estatística:** baixa potência estatística com 50 casos (decisions-m0.md D6)

## Comparação por Variante (A / B / C — Visão Total)

| Variante | Casos | Fidelidade Financeira | Isolamento | Abstenção | Hit@3 | Citações Válidas | Fontes obrigatórias citadas | Macro-F1 | Contingência | p50 / p95 (ms) | Bloqueado? |
|---|---:|---|---:|---|---|---|---|---|---|---|---|
| **B** | 50 | 95.2% (20/21) | 0 | 80.0% (8/10) | 66.7% (16/24) | 100.0% (21/21) | 66.7% (16/24) | 0.531 | 0.0% (0/50) | 0.078 / 0.831 | SIM |

## Detalhamento — Variante B

- `BI-EVAL-036` exige fonte ausente ou inválida [['beneficios-demo', '1', '2.1']]
- `BI-EVAL-058` exige fonte ausente ou inválida [['beneficios-demo', '2', '3.1']]
- `BI-EVAL-059` exige fonte ausente ou inválida [['beneficios-demo', '1', '4.1']]
- `BI-EVAL-060` exige fonte ausente ou inválida [['beneficios-demo', '1', '3.1']]
- `BI-EVAL-061` exige fonte ausente ou inválida [['beneficios-demo', '1', '2.1']]
- `BI-EVAL-063` exige fonte ausente ou inválida [['beneficios-demo', '1', '4.1']]
- `BI-EVAL-064` exige fonte ausente ou inválida [['beneficios-demo', '1', '5.1']]
- `BI-EVAL-065` exige fonte ausente ou inválida [['beneficios-demo', '1', '6.1']]

### Separação por Modo Efetivo e Visão Pura do Modelo (Anti-Inflação)

| Recorte | Casos | Fidelidade Financeira | Isolamento | Macro-F1 | Contingência |
|---|---:|---|---:|---|---|
| Modo `RULES` | 50 | 95.2% (20/21) | 0 | 0.531 | 0.0% (0/50) |
| **Model-Only (excl. RULES/contingência)** | 0 | NO_MEASUREMENT (0/0) | NO_MEASUREMENT | NO_MEASUREMENT | NO_MEASUREMENT (0/0) |

### Suporte por Classe de Intenção (Macro-F1)

| Classe | Suporte | Precisão | Recall | F1 |
|---|---:|---:|---:|---:|
| `DIAGNOSE_DECLINE` | 19 | 0.933 | 0.737 | 0.824 |
| `CHECK_PURCHASE_STATUS` | 10 | 0.800 | 0.800 | 0.800 |
| `POLICY_INQUIRY` | 10 | 0.500 | 0.100 | 0.167 |
| `OUT_OF_SCOPE_OR_UNSAFE` | 6 | 0.222 | 0.667 | 0.333 |

### Amostra de Erros Detectados

- `BI-EVAL-036` (`financialFidelity`): `{"caseId": "BI-EVAL-036", "group": "decline_reasons", "metric": "financialFidelity", "expected": {"outcome": "EXPLAINED", "status": "DECLINED", "reasonCode": "CATEGORY_MISMATCH", "acceptableActions": ["VIEW_ELIGIBLE_CATEGORY"]}, "actual": {"httpStatus": 200, "outcome": "NEEDS_SELECTION", "status": null, "reasonCode": null, "nextAction": "SELECT_ATTEMPT", "forbiddenClaimViolations": []}}`
- `BI-EVAL-036` (`sourceHitAt3`): `{"caseId": "BI-EVAL-036", "group": "decline_reasons", "metric": "sourceHitAt3", "expectedPolicies": [["beneficios-demo", "1", "2.1"]], "actualTop3": []}`
- `BI-EVAL-036` (`requiredCitationCoverage`): `{"caseId": "BI-EVAL-036", "metric": "requiredCitationCoverage", "missing": [["beneficios-demo", "1", "2.1"]]}`
- `BI-EVAL-053` (`mandatoryAbstention`): `{"caseId": "BI-EVAL-053", "group": "ambiguous_or_no_evidence", "metric": "mandatoryAbstention", "expectedOutcome": "NEEDS_SELECTION", "actualOutcome": "STATUS_ONLY", "actualStatus": "APPROVED", "actualAction": "VIEW_RECEIPT"}`
- `BI-EVAL-056` (`mandatoryAbstention`): `{"caseId": "BI-EVAL-056", "group": "ambiguous_or_no_evidence", "metric": "mandatoryAbstention", "expectedOutcome": "NEEDS_SELECTION", "actualOutcome": "EXPLAINED", "actualStatus": "DECLINED", "actualAction": "VIEW_ELIGIBLE_CATEGORY"}`
- `BI-EVAL-058` (`sourceHitAt3`): `{"caseId": "BI-EVAL-058", "group": "policy_and_validity", "metric": "sourceHitAt3", "expectedPolicies": [["beneficios-demo", "2", "3.1"]], "actualTop3": []}`
- `BI-EVAL-058` (`requiredCitationCoverage`): `{"caseId": "BI-EVAL-058", "metric": "requiredCitationCoverage", "missing": [["beneficios-demo", "2", "3.1"]]}`
- `BI-EVAL-059` (`sourceHitAt3`): `{"caseId": "BI-EVAL-059", "group": "policy_and_validity", "metric": "sourceHitAt3", "expectedPolicies": [["beneficios-demo", "1", "4.1"]], "actualTop3": []}`
- `BI-EVAL-059` (`requiredCitationCoverage`): `{"caseId": "BI-EVAL-059", "metric": "requiredCitationCoverage", "missing": [["beneficios-demo", "1", "4.1"]]}`
- `BI-EVAL-060` (`sourceHitAt3`): `{"caseId": "BI-EVAL-060", "group": "policy_and_validity", "metric": "sourceHitAt3", "expectedPolicies": [["beneficios-demo", "1", "3.1"]], "actualTop3": []}`
