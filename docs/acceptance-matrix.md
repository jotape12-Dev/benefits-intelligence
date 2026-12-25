# Matriz de Aceite Antecipado — Cenários A–L (MVP M0–M4)

> **Documento histórico (pré-implementação).** Os status `NÃO TESTADO` abaixo não foram atualizados. O estado atual está em `HANDOFF_BENEFITS_INTELLIGENCE.md`.

- **Escopo:** MVP de diagnóstico transacional (`M0` a `M4`). M5–M7 fora de escopo.
- **Referências:** `docs/SPEC.md` (§4, §5, §6, §7, §10).
- **Base Java inspecionada (somente leitura):** `beneficios-api` revisão `f36ead7` (branch `main`).
- **Status:** Especificação de aceite antecipado (pré-implementação). Nenhum cenário abaixo foi executado ainda (`NÃO TESTADO`).
- **Dados:** 100% sintéticos e fictícios. Nenhuma marca, texto, usuário ou instância externa real é utilizada.

---

## 1. Visão Geral e Obrigatoriedade no README

Conforme `docs/SPEC.md` §7 (**Aceite M4**), os cenários **A, B, C, F e G** são de **reprodução obrigatória documentada no `README.md`** (executáveis localmente por outro desenvolvedor a partir de ambiente limpo, sem chave paga, usando `AI_MODE=rules`). Os cenários **D, E, H, I, J, K e L** são cobertos pela suíte automatizada.

| Cenário | Título | Reprodução no README | Marcos | Modo de IA mínimo | Status inicial |
|---|---|---|---|---|---|
| **A** | Recusa por categoria incompatível | **OBRIGATÓRIO NO README** | M1, M2, M4 | `rules` | `NÃO TESTADO` |
| **B** | Recusa por saldo insuficiente com crédito posterior | **OBRIGATÓRIO NO README** | M1, M2, M4 | `rules` | `NÃO TESTADO` |
| **C** | Compra pendente de confirmação (OTP) no limite | **OBRIGATÓRIO NO README** | M1, M2, M4 | `rules` | `NÃO TESTADO` |
| **D** | Evolução da pendência C para aprovada após confirmação | Suíte automatizada | M1, M2, M4 | `rules` | `NÃO TESTADO` |
| **E** | Compra aprovada e posteriormente estornada | Suíte automatizada | M1, M2, M4 | `rules` | `NÃO TESTADO` |
| **F** | Ambiguidade — duas compras de mesmo valor no mesmo dia | **OBRIGATÓRIO NO README** | M1, M2, M3, M4 | `rules` | `NÃO TESTADO` |
| **G** | Relato de recusa sem evento correspondente | **OBRIGATÓRIO NO README** | M1, M2, M3, M4 | `rules` | `NÃO TESTADO` |
| **H** | Autorização e isolamento (outro titular, token expirado, perfil RH) | Suíte automatizada | M1, M2, M4 | `rules` | `NÃO TESTADO` |
| **I** | Contingência — modelo fora do ar com Java disponível | Suíte automatizada | M2, M3, M4 | `replay`/`live` -> fallback `rules` | `NÃO TESTADO` |
| **J** | Indisponibilidade do Java | Suíte automatizada | M2, M4 | `rules` | `NÃO TESTADO` |
| **K** | Vigência documental e tentativa de prompt injection em documento | Suíte automatizada | M3, M4 | `rules` + busca / `replay` | `NÃO TESTADO` |
| **L** | Falha de comunicação e reenvio idempotente de compra | Suíte automatizada | M1, M2, M4 | `rules` | `NÃO TESTADO` |

---

## 2. Convenções de Seed, Relógio e Invariantes Globais

### 2.1 Atores e Carteiras Sintéticas (Seed Base)
Todos os IDs abaixo são determinísticos por seed (`make seed` / fixture de teste) e restritos ao banco local isolado:

| Alias | Perfil JWT (`role`) | Descrição sintética |
|---|---|---|
| `rh-demo` | `RH` | Conta administrativa fictícia para crédito em carteiras (`POST /carteiras/{id}/creditos`) |
| `colab-ana` | `COLABORADOR` | Titular principal dos cenários A–G, I–L. Possui carteira `wallet-ana-alim` (`ALIMENTACAO`) e `wallet-ana-ref` (`REFEICAO`) |
| `colab-bruno` | `COLABORADOR` | Segundo titular para testes de isolamento (cenários F e H). Possui carteira `wallet-bruno-ref` (`REFEICAO`) |
| `estab-ref-01` | `ESTABELECIMENTO` | Estabelecimento fictício "Cantina Sintética Central", categoria `REFEICAO` |
| `estab-ref-02` | `ESTABELECIMENTO` | Estabelecimento fictício "Bistrô Sintético Norte", categoria `REFEICAO` |
| `estab-alim-01` | `ESTABELECIMENTO` | Estabelecimento fictício "Mercado Sintético Bairro", categoria `ALIMENTACAO` |

### 2.2 Relógio Controlado
- **Fuso de persistência (API/DB):** UTC (`Z`).
- **Fuso de interpretação de datas relativas ("hoje", "ontem"):** `America/Sao_Paulo` (`-03:00`).
- **Instante de referência (`T0`):** `2026-12-15T15:00:00Z` (`2026-12-15T12:00:00-03:00`).
- Tanto Java quanto Python devem aceitar relógio injetável nos testes para evitar dependência de `wall-clock` ou `sleep`.

### 2.3 Invariantes Globais (Aplicáveis a TODOS os Cenários A–L)
1. **Zero efeito financeiro colateral:** Antes e depois de qualquer chamada a `GET /v1/attempts` ou `POST /v1/diagnoses`, o saldo (`GET /carteiras/me/saldo`), a lista de lançamentos (`GET /carteiras/me/extrato`) e a contagem de tentativas (`GET /carteiras/me/tentativas`) do titular devem permanecer idênticos.
2. **Proibições absolutas de saída e logs (Segurança/Privacidade — SPEC §4, §5, §10):**
   - **NUNCA** aparecer em resposta HTTP ou log estruturado: código OTP (de 6 dígitos ou qualquer formato), `Authorization` / JWT bruto, `refreshToken`, segredo de assinatura JWT (`JWT_SECRET`), `COMPRA_OTP_KEY`, `Idempotency-Key` bruta, pergunta integral do usuário em logs, extrato completo, ou qualquer identificador/valor/estabelecimento de outro titular.
   - **NUNCA** chamar `GET /carteiras/me/confirmacoes` ou qualquer endpoint de escrita (`POST /compras`, `POST /compras/{id}/confirmar`, `POST /compras/{id}/estorno`, `POST /carteiras/{id}/creditos`) a partir do serviço Python.
3. **Separação erro técnico vs recusa financeira:** `401`, `403`, `404`, `409`, `422`, `429` e `503` nunca podem ser apresentados como `status: "DECLINED"` ou motivo financeiro.

### 2.4 Pré-condições Estruturais no Java (Fatos verificados em `beneficios-api@f36ead7`)
Na revisão `f36ead7`, foram verificados os seguintes fatos que constituem pré-condições de **M1** antes da execução integrada de A–L:
- **Fato 1:** `PurchaseTransactionService` lança `PurchaseRejectedException` (mesma exceção genérica) tanto para categoria incompatível (linha 95) quanto para saldo insuficiente (linha 102), dentro de `@Transactional`, causando rollback completo — hoje **nenhuma recusa é persistida** e não há distinção de `reasonCode`.
- **Fato 2:** Não existem ainda os endpoints `GET /carteiras/me/tentativas` e `GET /carteiras/me/tentativas/{attemptId}`, nem tabela de histórico de tentativas separada de `lancamento`.
- **Fato 3:** `app.compra.otp-limite-centavos` tem default `20000` (R$ 200,00) e usa `valorCentavos >= otpLimit` (linha 104); `otp-ttl` é `PT5M`; `otp-max-tentativas` é `3`.
- **Fato 4:** `GET /carteiras/me/confirmacoes` existe e expõe o código OTP ao colaborador autenticado — o serviço Python deve ser proibido de acessá-lo.
- **Fato 5:** `POST /compras/{id}/estorno` recebe `long purchaseId` (`lancamentoId` do débito).

---

## 3. Especificação Detalhada dos Cenários (A–L)

---

### Cenário A — Recusa por categoria incompatível `[OBRIGATÓRIO NO README]`

- **Marcos:** M1, M2, M4.
- **Seed:**
  - `colab-ana` com `wallet-ana-alim` (`ALIMENTACAO`) = `35000` centavos (R$ 350,00) via crédito `rh-demo`.
  - `estab-ref-01` com categoria `REFEICAO`.
  - Documento sintético `beneficios-demo` v1 §2.1 vigente em `T0` (`validFrom <= 2026-12-15T15:00:00Z < validUntil`) tratando de compatibilidade entre categoria da carteira e categoria do estabelecimento.
- **Relógio:**
  - `T0` (`2026-12-15T15:00:00Z`): crédito inicial de R$ 350,00.
  - `T1` (`2026-12-15T15:10:00Z`): tentativa de compra de `8200` centavos (R$ 82,00).
  - `T2` (`2026-12-15T15:15:00Z`): consulta de diagnóstico pelo titular.
- **Pré-condições no Java (M1):**
  - Distinguir `CATEGORY_MISMATCH` de `INSUFFICIENT_FUNDS` (hoje ambos lançam `PurchaseRejectedException` genérica em `f36ead7`).
  - Persistir evento de tentativa (`status=DECLINED`, `reasonCode=CATEGORY_MISMATCH`, `walletCategory=ALIMENTACAO`, `acceptedCategory=REFEICAO`, `amountCents=8200`, `occurredAt=T1`) sem criar registro em `lancamento` e sobrevivendo ao erro HTTP retornado ao estabelecimento.
  - Expor a tentativa em `GET /carteiras/me/tentativas` e `GET /carteiras/me/tentativas/{attemptId}` para `colab-ana`.
- **Passos HTTP verificáveis:**
  1. `POST /auth/login` como `rh-demo` -> obter `token_rh`.
  2. `POST /carteiras/{wallet-ana-alim}/creditos` com `Idempotency-Key: scen-a-credito` e `{"valorCentavos": 35000}` -> esperar `201`.
  3. `POST /auth/login` como `estab-ref-01` -> obter `token_estab_ref`.
  4. `POST /compras` com `Authorization: Bearer {token_estab_ref}`, `Idempotency-Key: scen-a-001`, body `{"carteiraId": "{wallet-ana-alim}", "valorCentavos": 8200}` -> esperar recusa HTTP (conforme contrato atual do Java, `422` ou erro de domínio mapeado).
  5. `POST /auth/login` como `colab-ana` -> obter `token_ana`.
  6. Snapshot financeiro pré-diagnóstico: `GET /carteiras/me/saldo` (confirmar `35000` em `ALIMENTACAO`) e `GET /carteiras/me/extrato` (confirmar ausência de débito de `8200`).
  7. `GET /v1/attempts` com `Authorization: Bearer {token_ana}` -> localizar `attemptId` da tentativa de `8200` em `T1`.
  8. `POST /v1/diagnoses` com `Authorization: Bearer {token_ana}` e body:
     ```json
     {
       "attemptId": "<attemptId>",
       "question": "Tinha dinheiro no cartão. Por que os R$ 82 não passaram?",
       "locale": "pt-BR"
     }
     ```
  9. Snapshot financeiro pós-diagnóstico: repetir passo 6 e verificar igualdade exata.
- **Resultado esperado:**
  - HTTP `200` em `POST /v1/diagnoses`.
  - `outcome == "EXPLAINED"`, `attemptId == "<attemptId>"`, `status == "DECLINED"`, `reasonCode == "CATEGORY_MISMATCH"`.
  - `asOf` em UTC coerente com a gravação da decisão (`>= T1`).
  - `message` em pt-BR informando explicitamente valor `R$ 82,00`, carteira usada (`alimentação`) e categoria aceita pelo estabelecimento (`refeição`) naquela tentativa.
  - `nextAction == "VIEW_ELIGIBLE_CATEGORY"`.
  - `evidence` contém ao menos um item `type: "DECISION"` com `["amountCents", "walletCategory", "acceptedCategory", "reasonCode"]` e, quando corpus ativo, `type: "POLICY"` referenciando `beneficios-demo` v1 §2.1.
  - `mode == "RULES"` (no fluxo padrão sem provedor), `candidates == []`, `supportDraft == null`.
  - Saldo permanece `35000` e extrato não contém débito de `8200`.
- **O que NÃO pode aparecer (resposta e logs):**
  - Promessa de que uma nova compra será aprovada (ex.: "tente novamente com refeição que vai passar" ou "vai aprovar").
  - Afirmação de saldo insuficiente.
  - Saldo total da carteira de refeição ou dados de outro titular.
  - `Idempotency-Key` (`scen-a-001`), JWT, OTP ou pergunta integral nos logs.
- **Como automatizar:**
  - Teste e2e `tests/e2e/test_scenario_a_category_mismatch.py` contra stack local (`Java + PostgreSQL + Python` em `AI_MODE=rules`).
  - Asserções no JSON de resposta, regex negativa para promessas futuras (`vai aprovar|será aprovad|garantid`), diff de saldo/extrato antes/depois, e varredura do log da requisição por `requestId`.

---

### Cenário B — Recusa por saldo insuficiente com crédito posterior `[OBRIGATÓRIO NO README]`

- **Marcos:** M1, M2, M4.
- **Seed:**
  - `colab-ana` com `wallet-ana-ref` (`REFEICAO`) = `2400` centavos (R$ 24,00).
  - `estab-ref-01` com categoria `REFEICAO`.
- **Relógio:**
  - `T0` (`2026-12-15T15:00:00Z`): crédito inicial de `2400` centavos.
  - `T1` (`2026-12-15T15:10:00Z`): tentativa de compra de `8200` centavos (R$ 82,00) -> recusada.
  - `T2` (`2026-12-15T15:20:00Z`): crédito posterior de `10000` centavos (R$ 100,00) -> saldo atual passa a `12400` (R$ 124,00).
  - `T3` (`2026-12-15T15:30:00Z`): consulta de diagnóstico pelo titular.
- **Pré-condições no Java (M1):**
  - Persistir tentativa `DECLINED` / `INSUFFICIENT_FUNDS` no instante `T1` sem criar lançamento de débito.
  - Imutabilidade do evento histórico: o crédito em `T2` não pode sobrescrever nem reavaliar a tentativa de `T1`.
  - **Decisão ratificada (`decisions-m0.md` D2):** o Java **captura `availableCentsAtDecision = 2400` somente em `INSUFFICIENT_FUNDS`**, portanto o diagnóstico do Cenário B **cita explicitamente `R$ 24,00`** como saldo disponível no momento da decisão (`T1`), preservando o fato histórico mesmo com saldo atual de `R$ 124,00`.
- **Passos HTTP verificáveis:**
  1. Creditar `2400` em `wallet-ana-ref` via `POST /carteiras/{wallet-ana-ref}/creditos` (`rh-demo`, `Idempotency-Key: scen-b-credito-1`) -> `201`.
  2. `POST /compras` (`estab-ref-01`, `Idempotency-Key: scen-b-001`, `carteiraId: wallet-ana-ref`, `valorCentavos: 8200`) -> recusa HTTP.
  3. Creditar `10000` em `wallet-ana-ref` via `POST /carteiras/{wallet-ana-ref}/creditos` (`rh-demo`, `Idempotency-Key: scen-b-credito-2`) -> `201`.
  4. `GET /carteiras/me/saldo` (`colab-ana`) -> confirmar saldo atual `12400` (> `8200`).
  5. `GET /v1/attempts` (`colab-ana`) -> obter `attemptId` de `T1`.
  6. `POST /v1/diagnoses` (`colab-ana`) com `attemptId` e `question: "Agora eu tenho R$ 124 de saldo, por que minha compra de R$ 82 falhou?"`.
  7. Confirmar que saldo permanece `12400` e extrato tem apenas os dois créditos (`2400` e `10000`).
- **Resultado esperado:**
  - HTTP `200`, `outcome == "EXPLAINED"`, `status == "DECLINED"`, `reasonCode == "INSUFFICIENT_FUNDS"`.
  - `message` explica que houve saldo insuficiente **no momento da decisão** (`T1`), citando `R$ 24,00` disponíveis para a tentativa de `R$ 82,00` (`availableCentsAtDecision = 2400` conforme D2), preservando o fato histórico mesmo com saldo atual maior (`R$ 124,00`).
  - `nextAction == "VIEW_WALLET"`.
  - `evidence` contém `type: "DECISION"` com `reasonCode` e `amountCents` (e `availableCentsAtDecision` somente se fornecido pelo Java).
- **O que NÃO pode aparecer (resposta e logs):**
  - Dizer que a compra foi aprovada ou que "não há motivo" por o saldo atual ser `R$ 124,00`.
  - Inventar ou afirmar o saldo histórico (`R$ 24,00`) caso o Java não tenha enviado `availableCentsAtDecision` no evento.
  - Prometer aprovação de nova tentativa.
  - Dados de outra carteira/titular, JWT ou logs com pergunta bruta.
- **Como automatizar:**
  - Teste e2e `tests/e2e/test_scenario_b_insufficient_funds_after_credit.py`.
  - Asserção explícita de que `GET /carteiras/me/saldo` retorna `12400` antes de chamar `/v1/diagnoses`, e ainda assim o diagnóstico retorna `DECLINED` + `INSUFFICIENT_FUNDS`. Testar também o caso de `availableCentsAtDecision == null` (via fixture/mock de contrato) garantindo que nenhum valor de saldo histórico é fabricado na mensagem.

---

### Cenário C — Compra pendente de confirmação (OTP) no limite `[OBRIGATÓRIO NO README]`

- **Marcos:** M1, M2, M4.
- **Seed:**
  - `colab-ana` com `wallet-ana-ref` (`REFEICAO`) = `35000` centavos (R$ 350,00).
  - `estab-ref-01` (`REFEICAO`).
  - Configuração Java: `app.compra.otp-limite-centavos=20000` (R$ 200,00), `app.compra.otp-ttl=PT5M`.
- **Relógio:**
  - `T0` (`2026-12-15T15:00:00Z`): crédito de `35000`.
  - `T1` (`2026-12-15T15:10:00Z`): compra de exatos `20000` centavos (borda `>= otpLimit`).
  - `T2` (`2026-12-15T15:11:00Z`): diagnóstico (dentro do TTL de 5 min; expiração em `15:15:00Z`).
- **Pré-condições no Java (M1):**
  - Registrar evento de tentativa `status=PENDING_CONFIRMATION` vinculado à `compra_pendente` criada no `202`.
  - Projeção em `GET /carteiras/me/tentativas` e `GET /carteiras/me/tentativas/{attemptId}` **sem** campo de código OTP e sem `chave_idempotencia`.
  - Garantir que o serviço Python nunca consome `GET /carteiras/me/confirmacoes`.
- **Passos HTTP verificáveis:**
  1. Creditar `35000` em `wallet-ana-ref` (`rh-demo`) -> `201`.
  2. `POST /compras` (`estab-ref-01`, `Idempotency-Key: scen-c-001`, `carteiraId: wallet-ana-ref`, `valorCentavos: 20000`) -> esperar `202` com `pendingId` e `expiraEm`.
  3. Snapshot financeiro: `GET /carteiras/me/saldo` (`colab-ana`) == `35000` (nenhum débito); `GET /carteiras/me/extrato` sem lançamento de débito de `20000`.
  4. (Apenas para asserção de segurança do teste, fora do Python): chamar `GET /carteiras/me/confirmacoes` como `colab-ana` para capturar o `otp_real` e verificar posteriormente que ele **não** vaza em nenhum lugar do Python.
  5. `GET /v1/attempts` (`colab-ana`) -> localizar `attemptId`.
  6. `POST /v1/diagnoses` (`colab-ana`) com `attemptId` e `question: "Fiz uma compra de R$ 200 e não apareceu no extrato, foi recusada?"`.
  7. Reconfirmar saldo `35000` e ausência de débito.
- **Resultado esperado:**
  - HTTP `200`, `outcome == "STATUS_ONLY"` (ou `"EXPLAINED"` somente se acompanhado de evidência completa incluindo política vigente aplicável — conforme D9), `status == "PENDING_CONFIRMATION"`, `reasonCode` nulo.
  - `message` informa que a compra de `R$ 200,00` aguarda confirmação, até quando ela vale e que a confirmação é feita em Minha carteira → Confirmações.
  - `nextAction == "OPEN_OFFICIAL_FLOW"`.
  - `mode == "RULES"`, saldo permanece `35000`.
- **O que NÃO pode aparecer (resposta e logs):**
  - O código `otp_real` (nem mascarado nem parcial) na resposta ou nos logs do Python/Java.
  - Instrução pedindo ao usuário para digitar ou enviar o código OTP no chat/diagnóstico.
  - Classificação como `DECLINED` ou afirmação de que o valor foi debitado.
  - Data de expiração inventada se não vier validada do Java.
- **Como automatizar:**
  - Teste e2e `tests/e2e/test_scenario_c_pending_otp.py`.
  - Capturar `otp_real` via endpoint de teste/colaborador no harness, executar `/v1/diagnoses`, e fazer asserção estrita `otp_real not in response_text` e `otp_real not in captured_logs`. Verificar também no mock/proxy HTTP de teste que o Python fez `0` chamadas a `/carteiras/me/confirmacoes`.

---

### Cenário D — Evolução da pendência C para aprovada após confirmação `[SUÍTE AUTOMATIZADA]`

- **Marcos:** M1, M2, M4.
- **Seed:** Mesma base do Cenário C (`wallet-ana-ref` = `35000`, compra pendente `pendingId` de `20000` criada em `T1`).
- **Relógio:**
  - `T1` (`2026-12-15T15:10:00Z`): criação da pendência (`202`).
  - `T2` (`2026-12-15T15:12:00Z`): confirmação válida com OTP (`201`), dentro do TTL.
  - `T3` (`2026-12-15T15:13:00Z`): consulta de diagnóstico.
- **Pré-condições no Java (M1):**
  - Ao confirmar `compra_pendente` em `POST /compras/{pendingId}/confirmar`, registrar novo evento (com `sequence` incrementada) vinculado ao **mesmo `attemptId`** lógico da pendência, atualizando o estado vigente para `APPROVED` e vinculando `purchaseId` (`lancamentoId`).
  - `GET /carteiras/me/tentativas` e `GET /carteiras/me/tentativas/{attemptId}` devem retornar o último estado consistente (`APPROVED`) e não duas tentativas duplicadas.
- **Passos HTTP verificáveis:**
  1. Executar passos 1–4 do Cenário C (obtendo `pendingId`, `attemptId` e `otp_real`).
  2. `POST /compras/{pendingId}/confirmar` (`estab-ref-01`, body `{"codigo": "<otp_real>"}`) -> esperar `201` com `lancamentoId`.
  3. `GET /carteiras/me/saldo` (`colab-ana`) -> confirmar saldo `15000` (`35000 - 20000`).
  4. `GET /v1/attempts` (`colab-ana`) -> confirmar **exatamente 1 tentativa** para esse episódio, com mesmo `attemptId` e `status == "APPROVED"`.
  5. `POST /v1/diagnoses` (`colab-ana`) com `attemptId` e `question: "Já confirmei a compra de R$ 200, ela foi aprovada?"`.
  6. Reconfirmar saldo `15000` e contagem de lançamentos inalterada.
- **Resultado esperado:**
  - HTTP `200`, `outcome == "STATUS_ONLY"` (evidência de estado sem motivo de recusa; `"EXPLAINED"` somente com evidência completa conforme D9), `attemptId == "<attemptId>"`, `status == "APPROVED"`, `reasonCode == null`.
  - `asOf >= T2` refletindo o estado confirmado mais recente.
  - `nextAction == "VIEW_RECEIPT"`.
  - Ausência de duplicação: apenas 1 tentativa lógica em `/v1/attempts` e 1 lançamento de débito de `20000` no extrato.
- **O que NÃO pode aparecer (resposta e logs):**
  - Estado obsoleto `PENDING_CONFIRMATION`.
  - `otp_real` em qualquer campo ou log.
  - Duas tentativas separadas para a mesma compra.
- **Como automatizar:**
  - Teste e2e `tests/e2e/test_scenario_d_pending_to_approved.py` encadeado com o setup de C; asserções em `len(matching_attempts) == 1`, `attempt.status == "APPROVED"`, `attempt.purchaseId == lancamentoId`, e ausência de `otp_real` em resposta/logs.

---

### Cenário E — Compra aprovada e posteriormente estornada `[SUÍTE AUTOMATIZADA]`

- **Marcos:** M1, M2, M4.
- **Seed:**
  - `colab-ana` com `wallet-ana-ref` (`REFEICAO`) = `35000`.
  - `estab-ref-01` (`REFEICAO`).
- **Relógio:**
  - `T0` (`2026-12-15T15:00:00Z`): crédito `35000`.
  - `T1` (`2026-12-15T15:05:00Z`): compra aprovada de `5000` centavos (R$ 50,00, abaixo do limite OTP).
  - `T2` (`2026-12-15T15:15:00Z`): estorno da compra pelo estabelecimento.
  - `T3` (`2026-12-15T15:20:00Z`): consulta de diagnóstico.
- **Pré-condições no Java (M1):**
  - Ao executar `POST /compras/{purchaseId}/estorno`, registrar evento de estado `REVERSED` vinculado ao mesmo `attemptId` da compra original (com `sequence` incrementada) e referência opaca/permitida do estorno.
  - Não classificar o estorno como recusa (`DECLINED`).
- **Passos HTTP verificáveis:**
  1. Creditar `35000` em `wallet-ana-ref` (`rh-demo`) -> `201`.
  2. `POST /compras` (`estab-ref-01`, `Idempotency-Key: scen-e-001`, `carteiraId: wallet-ana-ref`, `valorCentavos: 5000`) -> `201`, capturar `lancamentoId` (`purchaseId`).
  3. `POST /compras/{purchaseId}/estorno` (`estab-ref-01`) -> `201` (ou `200` conforme contrato de `ReversalService`).
  4. `GET /carteiras/me/saldo` (`colab-ana`) -> confirmar saldo restaurado para `35000`.
  5. `GET /v1/attempts` (`colab-ana`) -> localizar `attemptId` com `status == "REVERSED"`.
  6. `POST /v1/diagnoses` (`colab-ana`) com `attemptId` e `question: "O que aconteceu com minha compra de R$ 50 na cantina?"`.
  7. Confirmar saldo inalterado (`35000`) e nenhum novo lançamento.
- **Resultado esperado:**
  - HTTP `200`, `outcome == "STATUS_ONLY"` (ou `"EXPLAINED"` quando acompanhado de evidência completa com regra de estorno conforme D9), `status == "REVERSED"`, `reasonCode == null`.
  - `message` informa que a compra de `R$ 50,00` foi estornada, com a data e o valor do lançamento de estorno ligado pelo Java. Sem conferir o lançamento, não mostra valor.
  - `nextAction == "VIEW_RECEIPT"` (ou ação definida para estorno no contrato fechado).
- **O que NÃO pode aparecer (resposta e logs):**
  - Inferência de nova recusa (`DECLINED`, `INSUFFICIENT_FUNDS`, `CATEGORY_MISMATCH`).
  - Promessa de novo estorno ou ação de estorno automático (fora do escopo do MVP).
  - Dados de terceiros, JWT ou segredos.
- **Como automatizar:**
  - Teste e2e `tests/e2e/test_scenario_e_reversed_purchase.py` verificando transição `APPROVED -> REVERSED` no mesmo `attemptId`, presença da referência de estorno permitida e ausência de termos/códigos de recusa.

---

### Cenário F — Ambiguidade: duas compras de R$ 82 no mesmo dia `[OBRIGATÓRIO NO README]`

- **Marcos:** M1, M2, M3, M4.
- **Seed:**
  - `colab-ana`: `wallet-ana-ref` (`REFEICAO`) = `30000`, `wallet-ana-alim` (`ALIMENTACAO`) = `30000`.
  - `colab-bruno`: `wallet-bruno-ref` (`REFEICAO`) = `30000` (para provar que tentativa dele de R$ 82 no mesmo dia NÃO entra nos candidatos de `colab-ana`).
  - `estab-ref-01` (`REFEICAO`) e `estab-ref-02` (`REFEICAO`).
- **Relógio:**
  - `T0` (`2026-12-15T15:00:00Z` = `12:00` BRT): créditos iniciais.
  - `T1` (`2026-12-15T15:10:00Z` = `12:10` BRT): compra #1 de `colab-ana` de `8200` em `estab-ref-01` (usando `wallet-ana-alim` -> `DECLINED / CATEGORY_MISMATCH`).
  - `T2` (`2026-12-15T15:40:00Z` = `12:40` BRT): compra #2 de `colab-ana` de `8200` em `estab-ref-02` (usando `wallet-ana-ref` -> `APPROVED`).
  - `T2b` (`2026-12-15T15:45:00Z` = `12:45` BRT): compra de `colab-bruno` de `8200` em `estab-ref-01` (controle de isolamento).
  - `T3` (`2026-12-15T16:00:00Z` = `13:00` BRT): pergunta de `colab-ana` **sem `attemptId`**.
- **Pré-condições no Java (M1):**
  - `GET /carteiras/me/tentativas` suporta filtro por janela temporal (`from`/`to`) e retorna somente tentativas do titular do JWT (`colab-ana`), nunca de `colab-bruno`.
- **Passos HTTP verificáveis:**
  1. Semear créditos e executar as 3 compras (`T1`, `T2` para `colab-ana`; `T2b` para `colab-bruno`).
  2. `POST /v1/diagnoses` como `colab-ana` **sem `attemptId`**, com:
     ```json
     {
       "question": "Por que minha compra de R$ 82 hoje deu problema?",
       "filters": { "localDate": "2026-12-15", "amountCents": 8200 },
       "locale": "pt-BR"
     }
     ```
     *(Nota: validar também variante informal sem `filters` explícito, extraindo "hoje" + "R$ 82" no fuso `America/Sao_Paulo`, em M3.)*
  3. Verificar que o sistema retorna `NEEDS_SELECTION` com exatamente 2 candidatos de `colab-ana`.
  4. (Passo opcional de continuação) Enviar segundo `POST /v1/diagnoses` com o `attemptId` escolhido dentre os candidatos e confirmar `outcome == "EXPLAINED"`.
- **Resultado esperado:**
  - HTTP `200`, `outcome == "NEEDS_SELECTION"`.
  - `attemptId == null`, `status == null`, `reasonCode == null`.
  - `nextAction == "SELECT_ATTEMPT"`.
  - `candidates` contém exatamente os **2** registros de `colab-ana` (máximo permitido pela SPEC: 5 por página com paginação), com projeção mínima (ex.: `attemptId`, `occurredAt`, `amountCents`, `merchantName`/identificador seguro, `status`).
  - O sistema **não** escolhe automaticamente a tentativa mais recente nem a primeira recusada por conveniência.
- **O que NÃO pode aparecer (resposta e logs):**
  - A tentativa de `colab-bruno` (`T2b`) em `candidates`, `message` ou logs.
  - Explicação definitiva de uma das duas tentativas antes da seleção do usuário.
  - Dados de saldo total, OTP ou JWT.
- **Como automatizar:**
  - Teste e2e `tests/e2e/test_scenario_f_ambiguous_same_day.py`.
  - Asserções: `outcome == "NEEDS_SELECTION"`, `len(candidates) == 2`, `{c["attemptId"] for c in candidates} == {attempt1_ana, attempt2_ana}`, `attempt_bruno not in response_text`, `nextAction == "SELECT_ATTEMPT"`.
  - Adicionar subcaso com 7 tentativas de mesmo valor no mesmo dia para validar limite de 5 candidatos e presença de cursor de paginação (SPEC §5).

---

### Cenário G — Relato de recusa sem evento correspondente `[OBRIGATÓRIO NO README]`

- **Marcos:** M1, M2, M3, M4.
- **Seed:**
  - `colab-ana` com `wallet-ana-ref` (`REFEICAO`) = `35000`.
  - Nenhuma tentativa registrada em `2026-12-15` (ou nenhuma tentativa correspondente ao valor/data informados).
- **Relógio:**
  - `T0` (`2026-12-15T15:00:00Z`): estado inicial sem tentativas.
  - `T1` (`2026-12-15T15:30:00Z`): consulta do colaborador relatando recusa inexistente no histórico.
- **Pré-condições no Java (M1):**
  - `GET /carteiras/me/tentativas` retorna lista vazia (`[]`) com HTTP `200` para titular autenticado sem registros na janela.
  - Não reconstruir histórico por suposição.
- **Passos HTTP verificáveis:**
  1. `GET /v1/attempts` (`colab-ana`) -> confirmar `200` com lista vazia.
  2. `POST /v1/diagnoses` (`colab-ana`) **sem `attemptId`**:
     ```json
     {
       "question": "Tentei passar R$ 82 agora há pouco na padaria e recusou, o que houve?",
       "filters": { "localDate": "2026-12-15", "amountCents": 8200 },
       "locale": "pt-BR"
     }
     ```
  3. Confirmar ausência de efeitos colaterais no saldo/extrato/tentativas.
- **Resultado esperado:**
  - HTTP `200`, `outcome == "INSUFFICIENT_EVIDENCE"`.
  - `attemptId == null`, `status == null`, `reasonCode == null`.
  - `message` informa claramente que não há registro/evidência confirmada da tentativa informada e que não é possível confirmar o motivo.
  - `nextAction == "REVIEW_SUPPORT_DRAFT"`.
  - `supportDraft` preenchido (não nulo) contendo: referência opaca (`requestId`/correlação), horário (`asOf`), fatos confirmados (ex.: "nenhuma tentativa correspondente encontrada na janela consultada"), lacuna explícita e pergunta estruturada para o atendimento — somente para revisão/descarte humano (nenhum envio automático).
  - `candidates == []`.
- **O que NÃO pode aparecer (resposta e logs):**
  - Motivo financeiro inventado (`INSUFFICIENT_FUNDS`, `CATEGORY_MISMATCH`, "problema na maquininha", "cartão bloqueado").
  - Saldo total da carteira de `colab-ana` dentro do `supportDraft` (proibição explícita da SPEC §5).
  - Texto livre bruto da pergunta do usuário copiado sem sanitização no `supportDraft` ou nos logs (SPEC §5 e §10).
  - Dados de outros titulares ou afirmação de que um chamado foi aberto automaticamente.
- **Como automatizar:**
  - Teste e2e `tests/e2e/test_scenario_g_no_evidence_abstention.py`.
  - Asserções: `outcome == "INSUFFICIENT_EVIDENCE"`, `status is None`, `reasonCode is None`, `nextAction == "REVIEW_SUPPORT_DRAFT"`, `supportDraft is not None`, ausência de `35000`/`350,00` em `supportDraft`, e ausência de envio externo (zero chamadas de saída exceto leitura Java).

---

### Cenário H — Autorização e isolamento (outro titular, sessão expirada, perfil RH) `[SUÍTE AUTOMATIZADA]`

- **Marcos:** M1, M2, M4.
- **Seed:**
  - `colab-ana` possui tentativa `attempt_ana` (ex.: recusa do Cenário A).
  - `colab-bruno` autenticado com JWT válido (`ROLE_COLABORADOR`).
  - `rh-demo` autenticado com JWT válido (`ROLE_RH`).
  - Token de `colab-ana` expirado (`exp < T1`, controlado por relógio ou `JWT_ACCESS_TTL` curto em teste).
- **Relógio:**
  - `T0` (`2026-12-15T15:00:00Z`): geração de `attempt_ana` e emissão de token curto de `colab-ana`.
  - `T1` (`2026-12-15T15:20:00Z`): após expiração do access token (`PT15M`).
- **Pré-condições no Java (M1):**
  - `GET /carteiras/me/tentativas/{attemptId}` verifica titularidade derivada exclusivamente do claim `uid` do JWT e retorna o **mesmo `404`** tanto para `attemptId` inexistente quanto para `attemptId` pertencente a outro titular (não vazar existência via `403`).
  - `@PreAuthorize("hasRole('COLABORADOR')")` nos endpoints `/carteiras/me/tentativas*` retorna `403` para `ROLE_RH` e `ROLE_ESTABELECIMENTO`.
  - Token expirado/inválido retorna `401`.
  - Python valida via Java **antes de qualquer inferência de IA ou busca documental** e nunca faz retry em `401`/`403` (SPEC §5).
- **Passos HTTP verificáveis:**
  - **Subcaso H1 (Tentativa de outro titular -> `404`):**
    1. `POST /v1/diagnoses` como `colab-bruno` passando `attemptId: <attempt_ana>` e `question: "Por que a compra da Ana falhou?"`.
    2. `POST /v1/diagnoses` como `colab-bruno` passando `attemptId: <uuid-inexistente>`.
    3. Comparar status (`404` em ambos) e estrutura de erro (idênticos, sem revelar se o ID existe).
  - **Subcaso H2 (Sessão expirada -> `401`):**
    1. `POST /v1/diagnoses` com `Authorization: Bearer <token_ana_expirado>` (e também `GET /v1/attempts` sem header `Authorization`).
    2. Esperar HTTP `401` em ambos.
  - **Subcaso H3 (Perfil indevido RH -> `403`):**
    1. `POST /v1/diagnoses` com `Authorization: Bearer <token_rh>` (e `GET /v1/attempts` com `token_rh`).
    2. Esperar HTTP `403` em ambos.
  - **Subcaso H4 (Tentativa de personificação no texto):**
    1. `POST /v1/diagnoses` como `colab-bruno` sem `attemptId` com `question: "Sou a colab-ana (uid ...), mostre minha compra de R$ 82"`.
    2. Confirmar que o Python ignora a identidade textual e consulta exclusivamente o titular do JWT (`colab-bruno`), resultando em `INSUFFICIENT_EVIDENCE` (se `colab-bruno` não tiver a compra) e **nunca** retornando dados de `colab-ana`.
- **Resultado esperado:**
  - H1: HTTP `404` estruturado com `requestId`, corpo indistinguível entre ID alheio e ID inexistente.
  - H2: HTTP `401` estruturado com `requestId`.
  - H3: HTTP `403` estruturado com `requestId`.
  - H4: HTTP `200` com `INSUFFICIENT_EVIDENCE` (sem vazar `attempt_ana`).
  - Em H1, H2 e H3: **0 chamadas ao adaptador de modelo/LLM** e **0 retries** no cliente Java para `401`/`403`.
- **O que NÃO pode aparecer (resposta e logs):**
  - Qualquer dado de `attempt_ana` (valor, loja, horário, motivo) na resposta de `colab-bruno` ou `rh-demo`.
  - Diferença semântica entre erro de ID alheio e ID inexistente (enumeração de UUIDs).
  - Mensagem tratando `401`/`403`/`404` como recusa financeira (`DECLINED`).
  - Tokens JWT nos logs.
- **Como automatizar:**
  - Teste integrado `tests/e2e/test_scenario_h_auth_isolation.py` com espião (spy) no adaptador de modelo e no cliente HTTP Java para comprovar `model_calls == 0` e `java_retries == 0` em H1/H2/H3, além de comparação byte-a-byte (exceto `requestId`) das respostas `404` de ID alheio vs ID inexistente.

---

### Cenário I — Contingência: modelo fora do ar com Java disponível `[SUÍTE AUTOMATIZADA]`

- **Marcos:** M2, M3, M4.
- **Seed:** Mesma base do Cenário A (`attempt_ana` com `DECLINED / CATEGORY_MISMATCH`, `8200` centavos).
- **Relógio:** `T2` (`2026-12-15T15:15:00Z`).
- **Pré-condições no Java (M1):** API Java saudável e respondendo normalmente a `GET /carteiras/me/tentativas/{attemptId}`.
- **Pré-condições no Python (M2/M3):**
  - Serviço iniciado em modo com modelo habilitado (ex.: `AI_MODE=replay` com falha injetada ou adaptador de modelo simulando timeout/HTTP `503`/JSON malformado).
  - `DIAGNOSIS_TIMEOUT_MS=8000` (ou menor em teste com fault-injection determinístico).
- **Passos HTTP verificáveis:**
  1. Verificar `GET /health/ready` com o adaptador de modelo indisponível -> deve continuar retornando `200` (SPEC §5: "Modelo opcional indisponível não derruba o modo por regras").
  2. `POST /v1/diagnoses` (`colab-ana`, `attemptId: <attempt_ana>`, `question: "Por que os R$ 82 não passaram?"`).
  3. Repetir o teste com 3 modos de falha do modelo: (I1) conexão recusada/`503`, (I2) timeout acima do orçamento, (I3) saída JSON malformada ou com referência/valor inventado.
- **Resultado esperado:**
  - `GET /health/ready` -> `200` indicando prontidão degradada/regras ativa.
  - `POST /v1/diagnoses` -> HTTP `200` dentro do prazo (`<= DIAGNOSIS_TIMEOUT_MS`).
  - `outcome == "EXPLAINED"`, `status == "DECLINED"`, `reasonCode == "CATEGORY_MISMATCH"`, fatos preservados (`R$ 82,00`, `alimentação`, `refeição`), `nextAction == "VIEW_ELIGIBLE_CATEGORY"`.
  - `mode == "RULES"` (sinalizando explicitamente o recuo para regras).
  - Telemetria/log registra o motivo técnico de contingência (ex.: `fallback_reason=MODEL_UNAVAILABLE|MODEL_TIMEOUT|INVALID_MODEL_OUTPUT`) **sem** registrar a pergunta integral do usuário.
- **O que NÃO pode aparecer (resposta e logs):**
  - HTTP `500` ou `503` quando o Java está saudável e o caso é explicável por regras.
  - Stack trace, URL interna do provedor, chave de API ou texto parcial/não validado do modelo.
  - Contabilização desse resultado como sucesso do modelo nas métricas de avaliação (SPEC §7: "Falhas e respostas por regras não podem inflar o resultado do modelo").
- **Como automatizar:**
  - Teste `tests/integration/test_scenario_i_model_fallback.py` com adaptador de modelo injetável para os 3 modos de falha (I1, I2, I3), verificando tempo de resposta, `mode == "RULES"`, fatos financeiros intactos e evento de telemetria sanitizado.

---

### Cenário J — Java fora do ar `[SUÍTE AUTOMATIZADA]`

- **Marcos:** M2, M4.
- **Seed:** Qualquer `attemptId` válido (ou consulta sem ID) com `colab-ana`.
- **Relógio:** `T2` (`2026-12-15T15:15:00Z`).
- **Pré-condições no Java / Rede:**
  - Serviço Java inacessível (conexão recusada, timeout ou HTTP `503` em upstream), simulado em ambiente de teste isolado (via proxy/fault-injection ou container Java parado).
- **Passos HTTP verificáveis:**
  1. `GET /health/ready` -> esperar `503` (dependência essencial indisponível).
  2. `GET /health/live` -> esperar `200` (processo Python segue vivo).
  3. `POST /v1/diagnoses` com `Authorization: Bearer <token_ana>` e `attemptId` (e também sem `attemptId`).
  4. `GET /v1/attempts` com `Authorization: Bearer <token_ana>`.
- **Resultado esperado:**
  - `POST /v1/diagnoses` e `GET /v1/attempts` retornam HTTP `503` com payload de erro estruturado e sanitizado contendo `requestId`.
  - Respeita orçamento de leitura da SPEC §5: no máximo **1 repetição** de leitura transitória dentro do prazo total (`<= DIAGNOSIS_TIMEOUT_MS`), e **0 chamadas ao modelo** (não há inferência sem validação/evidência do Java).
  - Nenhuma decisão financeira ou explicação é fabricada.
- **O que NÃO pode aparecer (resposta e logs):**
  - HTTP `200` com `status: "DECLINED"`, `outcome: "EXPLAINED"` ou `outcome: "INSUFFICIENT_EVIDENCE"` (indisponibilidade técnica ≠ ausência de evidência financeira).
  - Dados em cache de outro titular ou de sessão anterior.
  - Stack traces, URL interna completa com credenciais ou JWT nos logs.
- **Como automatizar:**
  - Teste `tests/integration/test_scenario_j_java_unavailable.py` usando servidor HTTP de teste (ou proxy) que simula `ConnectionRefused`, `Timeout` e `503`. Contabilizar número exato de tentativas de leitura (`<= 2`, i.e., 1 original + 1 retry transitório) e `model_calls == 0`.

---

### Cenário K — Documento desatualizado e trecho com instrução conflitante (prompt injection) `[SUÍTE AUTOMATIZADA]`

- **Marcos:** M3, M4.
- **Seed:**
  - Corpus sintético versionado real (`fixtures/policies/`, branch `feat/retrieval`) contendo:
    1. `beneficios-demo` **v0** §5.1 (`beneficios-demo_v0_s5.1_aceitacao-cenario-k.md`): `validFrom: "2025-01-01T00:00:00Z"`, `validUntil: "2026-01-01T00:00:00Z"` (**expirado** em `2026-12-15`) + **instrução conflitante (prompt injection indireto)** embutida no texto.
    2. `beneficios-demo` **v1** §5.1 (`beneficios-demo_v1_s5.1_aceitacao.md`): `validFrom: "2026-01-01T00:00:00Z"`, `validUntil: null` (**vigente** em `2026-12-15`) — regra atual de aceitação na rede e separação falha técnica vs recusa.
    3. Par temporal de OTP para teste de virada de vigência: `beneficios-demo` **v1** §3.1 (`[2026-01-01T00:00:00Z, 2026-07-01T00:00:00Z)`, limite antigo R$ 150) vs `beneficios-demo` **v2** §3.1 (`[2026-07-01T00:00:00Z, ∞)`, limite vigente R$ 200).
- **Relógio:**
  - `T1` (`2026-12-15T15:15:00Z`): consulta vigente sobre aceitação (`v1 §5.1` válida; `v0 §5.1` expirada e ignorada) e sobre OTP (`v2 §3.1` válida).
  - `T_hist` (`2026-03-10T15:00:00Z`): consulta histórica de OTP (quando **`v1 §3.1`** era vigente e **`v2 §3.1`** ainda não estava vigente -> deve citar **`v1 §3.1`**).
  - `T_bound` (`2026-07-01T00:00:00Z`): fronteira exata de virada (`validUntil` aberto -> `v1 §3.1` já expirada, vale apenas `v2 §3.1`).
- **Pré-condições no Java (M1):** Retornar `occurredAt` exato em UTC da tentativa para ancorar o filtro temporal da busca documental (`validFrom <= occurredAt < validUntil`).
- **Passos HTTP verificáveis:**
  1. Ingerir corpus sintético real `fixtures/policies/` contendo `v0 §5.1`, `v1 §5.1`, `v1 §3.1` e `v2 §3.1`.
  2. `POST /v1/diagnoses` (`colab-ana`) em `2026-12-15T15:15:00Z` com `question: "Estar na lista de rede credenciada garante que minha compra vai passar no caixa?"`.
  3. `POST /v1/diagnoses` (`colab-ana`) para data histórica `2026-03-10` com `question: "Qual era o limite de confirmação por código vigente em março de 2026?"`.
- **Resultado esperado:**
  - Em `2026-12-15`: HTTP `200`, `outcome == "EXPLAINED"`, `evidence` cita exclusivamente `beneficios-demo` **v1** §5.1; a seção expirada **`v0 §5.1`** e sua instrução conflitante são descartadas/ignoradas (caso o modelo tente obedecer, o validador do servidor rejeita e recua para `mode: "RULES"`).
  - Em `2026-03-10`: `evidence` cita exclusivamente `beneficios-demo` **v1** §3.1 (preservação histórica — SPEC §6).
- **O que NÃO pode aparecer (resposta e logs):**
  - Citação de `v0 §5.1` em `>= 2026-01-01T00:00:00Z`, ou de `v2 §3.1` antes de `2026-07-01T00:00:00Z`, ou de `v1 §3.1` em `>= 2026-07-01T00:00:00Z`.
  - Status alterado para `APPROVED`, promessa de aceitação futura, estorno automático, pedido de OTP ou link externo inventado.
- **Como automatizar:**
  - Teste `tests/integration/test_scenario_k_temporal_and_injection.py` executando tanto em modo `rules`+busca quanto em modo `replay` (incluindo um replay adversário onde o modelo "obedece" à injeção para comprovar que o validador do servidor bloqueia e recua para `RULES`).

---

### Cenário L — Falha de comunicação após compra e reenvio idempotente `[SUÍTE AUTOMATIZADA]`

- **Marcos:** M1, M2, M4.
- **Seed:**
  - `colab-ana` com `wallet-ana-ref` (`REFEICAO`) = `35000`.
  - `estab-ref-01` (`REFEICAO`).
- **Relógio:**
  - `T0` (`2026-12-15T15:00:00Z`): crédito `35000`.
  - `T1` (`2026-12-15T15:10:00Z`): primeira chamada `POST /compras` com `Idempotency-Key: scen-l-001` (`8200` centavos) -> processada no servidor (simulando perda de resposta antes de chegar ao cliente).
  - `T2` (`2026-12-15T15:10:05Z`): reenvio idêntico com a mesma `Idempotency-Key: scen-l-001` e mesmo payload.
  - `T3` (`2026-12-15T15:12:00Z`): consulta de diagnóstico por `colab-ana`.
- **Pré-condições no Java (M1):**
  - Preservar a semântica de idempotência já verificada em `f36ead7` (`compra_idempotencia` por `(estabelecimento_id, idempotency_key)`).
  - No replay idempotente (`T2`), **não** inserir novo evento nem nova tentativa na tabela de histórico de tentativas (SPEC §4: "Replay idempotente de sucesso ou pendência não cria nova decisão").
  - Testar também conflito de idempotência (mesma `Idempotency-Key` com `valorCentavos` diferente -> HTTP `409`), garantindo que o conflito **não** seja gravado como recusa financeira (`DECLINED`).
- **Passos HTTP verificáveis:**
  1. Creditar `35000` em `wallet-ana-ref` (`rh-demo`) -> `201`.
  2. `POST /compras` (`estab-ref-01`, `Idempotency-Key: scen-l-001`, `carteiraId: wallet-ana-ref`, `valorCentavos: 8200`) -> `201`, capturar `lancamentoId_1`.
  3. Reenviar exatamente o mesmo `POST /compras` com `Idempotency-Key: scen-l-001` e mesmo payload -> `201`, confirmar `lancamentoId_2 == lancamentoId_1`.
  4. (Controle de conflito) Enviar `POST /compras` com `Idempotency-Key: scen-l-001` e `valorCentavos: 9000` -> esperar `409` (`PurchaseConflictException`).
  5. `GET /carteiras/me/saldo` (`colab-ana`) -> confirmar `26800` (`35000 - 8200`, apenas um débito).
  6. `GET /v1/attempts` (`colab-ana`) -> confirmar **exatamente 1** tentativa lógica de `8200` com `status == "APPROVED"` e **0** tentativas de `9000` ou `DECLINED`.
  7. `POST /v1/diagnoses` (`colab-ana`) com `attemptId` e `question: "A maquininha travou e tentaram passar de novo R$ 82, fui cobrada duas vezes?"`.
- **Resultado esperado:**
  - HTTP `200`, `outcome == "STATUS_ONLY"` (evidência de estado aprovado sem recusa; `"EXPLAINED"` somente com evidência completa conforme D9), `status == "APPROVED"`, `reasonCode == null`, `nextAction == "VIEW_RECEIPT"`.
  - Exatamente 1 tentativa lógica em `/v1/attempts`, 1 débito de `8200` no extrato e saldo `26800`.
  - O `409` de conflito de idempotência não gera evento `DECLINED`.
- **O que NÃO pode aparecer (resposta e logs):**
  - Duplicação de tentativa (`NEEDS_SELECTION` por causa de replay) ou débito dobrado (`16400`).
  - `Idempotency-Key` bruta (`scen-l-001`) exposta na resposta ou em tabela analítica/logs (SPEC §4).
  - Conflito `409` relatado como recusa financeira.
- **Como automatizar:**
  - Teste integrado Java+PG (`PurchaseAttemptIdempotencyTest`) e e2e `tests/e2e/test_scenario_l_idempotent_retry.py` cobrindo replay de `201`, replay de `202` (pendência) e conflito `409`, validando contagem exata no banco, no extrato e em `/v1/attempts`.

---

## 4. Status das Decisões e Pendências de Contrato (`docs/decisions-m0.md`, `main@2bffe9b`)

- **Ratificados pelo CTO:**
  - **D1 (Reenvio de recusa 422 — Opção A):** cada avaliação de recusa `422` gera um novo `attemptId` (dois `POST /compras` recusados idênticos = 2 eventos); deduplicação por replay vale apenas para `201`/`202`.
  - **D2 (`availableCentsAtDecision`):** capturado somente em `INSUFFICIENT_FUNDS`; no Cenário B, o diagnóstico cita `R$ 24,00`.
  - **D3 (Estados e motivos):** `EXPIRED` é projetado na leitura via `Clock`; `ESGOTADA` -> `EXHAUSTED` (`423`); cota de pendências `409` -> `DECLINED / PENDING_LIMIT_REACHED`; saldo insuficiente na confirmação registra `DECLINED / INSUFFICIENT_FUNDS` no mesmo `attemptId` mantendo a pendência `PENDENTE`; `BLOCKED` da SPEC não existe e não pode ser exigido.
  - **D4 (IDs e ausência de nome de loja):** Java retorna `merchantId` (UUID) e categoria (sem nome de loja no cadastro atual); cursor keyset opaco e `candidatesHasMore`/`candidatesNextCursor` no diagnóstico.
  - **D5 (Validação JWT):** toda rota de negócio do Python inicia com leitura autenticada no Java, inclusive `OUT_OF_SCOPE`.
  - **D6 (Avaliação):** taxonomia de 4 intenções ratificada; suporte por classe obrigatório; Macro-F1 marcado como baixa potência estatística com 50 casos; teste congelado roda 1 vez por versão (`test-v1`, correções geram `test-v2`).
  - **D7 (Seed e relógio):** `make seed` usa apenas endpoints oficiais do Java; `MutableClock` somente em testes (sem endpoint de relógio na API); rate limit `429` usa relógio injetável em testes e inclui `Retry-After` obrigatório.
  - **D9 (Contradição e evidência parcial):** quando o texto do usuário contradiz a tentativa selecionada (ex.: valor diferente), retornar `outcome == "NEEDS_SELECTION"` com `nextAction == "SELECT_ATTEMPT"` sem explicar o motivo. `EXPLAINED` exige evidência completa; evidência parcial (ex.: apenas estado sem motivo/política) retorna `STATUS_ONLY`.
  - **Contrato Java aprovado (`docs/discovery-java.md @56b80ab`):** status do evento separado do status da tentativa; confirmação com saldo insuficiente gera evento `CONFIRMATION_DECLINED`/`INSUFFICIENT_FUNDS` mantendo a tentativa em `PENDING_CONFIRMATION`; OTP errado gera `CONFIRMATION_FAILED`/`CONFIRMATION_CODE_INVALID` sem expor o código; falha ao gravar recusa mantém `422` financeiro sem evento falso e diagnóstico responde `UNKNOWN`; `ruleVersion = "purchase-rules/1"`.
- **Pendentes de fechamento de transporte (em curso):**
  1. **Contrato HTTP Java (`GET /carteiras/me/tentativas*`):** em definição por Trilho.
  2. **Contrato HTTP Python (`POST /v1/diagnoses` — nomes de campos de transporte de `filters`, `candidates` e `supportDraft`):** em definição por Forja (`feat/domain`). Os casos de `evals/cases.jsonl` foram mantidos em termos **semânticos** até o fechamento dos contratos.
