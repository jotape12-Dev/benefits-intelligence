# Fixtures Sintéticas M5 — Merchant Intelligence (`fixtures/m5`)

- **Autoria:** Prova (QA Lead) — gerador independente do detector (Vitral).
- **Contrato JSON Schema:** [aggregates.schema.json](../../contracts/aggregates.schema.json) (`schemaVersion: "1.0.0"`, `source: "SYNTHETIC"`).
- **Seed padrão reproduzível:** `20261215` (duas execuções com a mesma seed produzem arquivos byte-idênticos).
- **Dados:** 100% fictícios, sem marcas reais nem dados de consumidores. Os feriados nacionais de 2026 usados em `HOLIDAY_LOW_VOLUME` (`2026-10-12`, `2026-11-02`, `2026-11-20`) são **dados de calendário nacional público do Brasil**, não dados de negócio.

---

## 1. Arquivos Gerados (Independência Estrita entre Entradas e Rótulos)

| Arquivo | Papel | Contém rótulos de incidente? |
|---|---|---|
| `fixtures/m5/units.json` | Cadastro das 60 unidades fictícias (horários por dia da semana, `openedAt`, categoria, bairro, coordenadas de teste, `volumeTier`). | **NÃO** |
| `fixtures/m5/aggregates.jsonl` | Série horária UTC de 12 semanas gerada por mecanismo estocástico físico. | **NÃO** |
| `fixtures/m5/reports.jsonl` | Relatos sintéticos em pt-BR (vinculados, unidade ambígua, duplicatas copiadas, sem unidade e ruído sem incidente). | **NÃO** |
| `fixtures/m5/incidents_ground_truth.jsonl` | **Arquivo separado** de gabarito de incidentes e controles negativos, usado exclusivamente na avaliação do detector. | **SIM** |

---

## 2. Horizonte Temporal e Split (12 Semanas = 84 Dias)

- **Horizonte:** `2026-09-21T00:00:00Z` a `2026-12-14T00:00:00Z` (segunda a domingo, 12 semanas fechadas).
- **Treino (semanas 1–6):** `2026-09-21` a `2026-11-01` (42 dias).
- **Ajuste / Validação (semanas 7–9):** `2026-11-02` a `2026-11-22` (21 dias).
- **Teste (semanas 10–12):** `2026-11-23` a `2026-12-13` (21 dias).

---

## 3. Regra de Supressão (`k = 5`) e Limitação Registrada

Seja `totalEvents = approvals + confirmedTechnicalFailures + personalDeclines + categoryDeclines + pendingOrExpiredCount + unknownCauses`:

- **`totalEvents == 0`:** janela sem atividade; contagens `0`, `lastAggregatedActivityAt = null`, `suppressedBelowMinDisclosure = false` (sem risco de reidentificação individual).
- **`1 <= totalEvents < 5`:** **`suppressedBelowMinDisclosure = true`**; todas as contagens granulares (`approvals`, `confirmedTechnicalFailures`, `operationalEligibleAttempts`, `personalDeclines`, `categoryDeclines`, `pendingOrExpiredCount`, `unknownCauses`) e `lastAggregatedActivityAt` são emitidos como **`null`**.
- **`totalEvents >= 5`:** `suppressedBelowMinDisclosure = false`; todas as contagens são inteiros exatos e `operationalEligibleAttempts = approvals + confirmedTechnicalFailures`.

> **Limitação registrada:** o limiar `k = 5` é aplicado sobre a contagem total de **eventos** na janela horária. A contagem de **titulares distintos** não é calculável no agregado porque `ownerId` é excluído por privacidade.

---

## 4. Proveniência: Java M1 Real vs Simulado em M5

- **Fornecido pela API Java M1 (`beneficios-api`):** `approvals`, `personalDeclines` (`INSUFFICIENT_FUNDS`, `PENDING_LIMIT_REACHED`), `categoryDeclines` (`CATEGORY_MISMATCH`), `pendingOrExpiredCount` (`PENDING_CONFIRMATION`, `EXPIRED`, `EXHAUSTED`), `unknownCauses` (`UNKNOWN`).
- **Simulado em M5:** `confirmedTechnicalFailures` (a API Java atual não registra erro de terminal/adquirente), `dataCoverageRatio` e `reports.jsonl`.

---

## 5. Como Reproduzir e Validar

```sh
python3 scripts/m5_generate.py --seed 20261215 --out-dir fixtures/m5
python3 scripts/m5_validate.py --data-dir fixtures/m5
python3 -m unittest discover -s tests/m5 -p 'test_*.py' -v
```
