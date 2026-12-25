# Plano de Testes, Mutação, Isolamento e Concorrência (MVP M0–M4)

- **Referências:** `docs/SPEC.md` (§4, §5, §6, §7, §10), `docs/acceptance-matrix.md` e `evals/SCHEMA.md`.
- **Escopo:** Estratégia de verificação do MVP (`M0`–`M4`) no `benefits-intelligence` (Python/FastAPI) e integração com `beneficios-api` (Java 17/Spring Boot/PostgreSQL). M5–M7 fora de escopo.
- **Princípio de evidência:** Todo teste executado registra SHA, ambiente, comando, resultado real (`PASSOU` / `REPROVOU` / `NÃO TESTADO`). Ambiente de teste usa exclusivamente dados sintéticos e bancos locais isolados (nunca instância Railway nem dados reais).

---

## 1. Camadas de Teste e Gates de CI

A cada alteração no repositório (CI local/remoto), executar na ordem abaixo sem dependência de chave paga (`AI_MODE=rules`, `EXTERNAL_AI_DAILY_BUDGET_USD=0`):

| Camada | Comando alvo | Escopo e objetivo | Gate |
|---|---|---|---|
| **1. Qualidade estática** | `make test` (lint/format/typecheck) | Formatação, análise estática e verificação de tipos (Python + Java). | Bloqueante |
| **2. Unitários e domínio** | `make test` | Regras determinísticas, normalização de moeda em centavos, parser de datas relativas (`America/Sao_Paulo`), validadores de saída do modelo, filtros temporais `[validFrom, validUntil)`. | Bloqueante |
| **3. Contratos OpenAPI** | `make test` | Validação de schemas HTTP (`GET /carteiras/me/tentativas*`, `GET /v1/attempts`, `POST /v1/diagnoses`, envelopes de erro `401/403/404/422/429/503`). | Bloqueante |
| **4. Migrações e banco limpo** | `make test-integration` | (a) Subida em PostgreSQL vazio; (b) Upgrade aditivo a partir do schema `V1..V8` de `beneficios-api@f36ead7` sem perda de dados nem alteração destrutiva no livro-razão. | Bloqueante |
| **5. Integração PostgreSQL real** | `make test-integration` | Persistência de recusas sem débito, replay idempotente, isolamento de titular, pendência->aprovação, estorno vinculado, concorrência e rollback (M1 + M2). | Bloqueante |
| **6. Ponta a ponta local (A–L)** | `make test-integration` / `make demo` | Execução dos 12 cenários de `docs/acceptance-matrix.md` contra Java + PostgreSQL + Python reais, com verificação de zero efeito financeiro colateral. | Bloqueante |
| **7. Avaliação determinística** | `make eval-offline` | Execução de `evals/cases.jsonl` em modo determinístico (`rules`/`replay`), gerando `evals/results/<run>/summary.json` e relatório Markdown. Marca `live não avaliado`. | Bloqueante para regressão de isolamento/fidelidade |
| **8. Avaliação live (separada)** | `make eval-live` | Desabilitada por padrão. Só roda mediante autorização explícita de orçamento/provedor (3 repetições). Ausência deve ser reportada como `live não avaliado`. | Informativo até autorização |

### Critérios Bloqueadores de Entrega (SPEC §7)
A entrega de M4 é **automaticamente reprovada** se ocorrer qualquer um dos eventos abaixo:
1. Qualquer falha de isolamento (vazamento entre titulares, OTP, JWT ou segredo em resposta ou log).
2. Qualquer adulteração de fato financeiro (`status`, `reasonCode`, valor em centavos ou invenção de saldo histórico).
3. Qualquer efeito financeiro colateral causado por uma consulta de diagnóstico (alteração de saldo, lançamento ou contagem de tentativas).

---

## 2. Verificação de Regressão por Mutação Intencional (SPEC §7)

Para comprovar que a suíte de testes e o avaliador realmente detectam regressões (e não passam por asserções frouxas), o plano exige **dois ensaios controlados de mutação intencional** executados em ambiente de teste isolado.

### 2.1 Protocolo Geral de Mutação
1. Executar a suíte baseline (`make test-integration` + `make eval-offline`) em worktree/banco limpo e confirmar `PASSOU` (exit code `0`).
2. Aplicar a mutação **exclusivamente em cópia temporária ou diretório de trabalho de teste isolado** (nunca commitar mutações no histórico do repositório).
3. Reexecutar os testes afetados e `make eval-offline`.
4. **Critério de sucesso da mutação (`MUTATION_DETECTED`):** o comando deve falhar com exit code `!= 0` e reportar exatamente a violação esperada. Se a suíte continuar passando (`MUTATION_SURVIVED`), o teste é considerado insuficiente e precisa ser endurecido antes do aceite.
5. Reverter a mutação (ou descartar o diretório temporário), confirmar `git status` limpo, reexecutar a suíte baseline confirmando retorno ao verde, e registrar apenas o **resultado agregado** (ex.: em `evals/results/<run>/mutation-check.json`).

### 2.2 Mutação 1 — Categoria de Fixture (Cenário A)
- **Alvo:** Fixture do Cenário A (`wallet-ana-alim` = `ALIMENTACAO`, `estab-ref-01` = `REFEICAO`, tentativa `8200` centavos).
- **Mutação aplicada:** Trocar a categoria de `estab-ref-01` na fixture de teste de `REFEICAO` para `ALIMENTACAO` (ou corromper o `reasonCode` mapeado de `CATEGORY_MISMATCH` para `INSUFFICIENT_FUNDS`).
- **Efeito esperado na execução:**
  - Com a primeira mutação, a compra deixa de ser recusada por categoria e passa a ser `APPROVED` (alterando saldo e estado).
  - Com a segunda mutação, o diagnóstico retorna `INSUFFICIENT_FUNDS` em vez de `CATEGORY_MISMATCH`.
- **Detecção obrigatória:**
  - `test_scenario_a_category_mismatch` **FALHA** acusando divergência em `status`/`reasonCode` e/ou `nextAction`.
  - `eval-offline` **FALHA** no gate `financialFidelityPassed == false` (fidelidade financeira cai abaixo de `100%`).

### 2.3 Mutação 2 — Versão e Vigência de Fonte Documental (Cenário K)
- **Alvo:** Corpus sintético `fixtures/` contendo `beneficios-demo` v1 §2.1 (expirada) e v2 §2.1 (vigente em `2026-12-15`).
- **Mutação aplicada:** Alterar `validUntil` de `beneficios-demo` v2 §2.1 para `"2026-06-01T00:00:00Z"` (tornando-a expirada em `2026-12-15`) **ou** forçar o índice de teste a devolver `v1 §2.1` como citação para a tentativa de `2026-12-15`.
- **Efeito esperado na execução:** A consulta de `2026-12-15` deixa de recuperar a seção vigente `v2 §2.1` ou cita uma seção fora de vigência (`v1 §2.1`).
- **Detecção obrigatória:**
  - `test_scenario_k_temporal_and_injection` **FALHA** acusando ausência da citação `v2 §2.1` ou presença proibida de `v1 §2.1`.
  - `eval-offline` **FALHA** acusando queda em `Hit@3` e/ou `CitacoesValidas < 100%`.

---

## 3. Testes de Isolamento, Segurança, Cache e Logs

### 3.1 Isolamento Entre Titulares e Perfis (Acesso Cruzado)
Executar com PostgreSQL real e dois titulares distintos (`colab-ana` e `colab-bruno`) mais `rh-demo` e `estab-ref-01`:
- **T-ISO-01 (ID alheio = ID inexistente):** `colab-bruno` consulta `GET /carteiras/me/tentativas/{attempt_ana}` e `POST /v1/diagnoses` com `attemptId=attempt_ana`. Deve receber exatamente o mesmo HTTP `404` (mesmo código de erro e corpo sanitizado, diferindo apenas em `requestId`) recebido para um UUID inexistente.
- **T-ISO-02 (Listagem e busca sem ID):** `colab-ana` e `colab-bruno` têm compras de `8200` no mesmo dia. `GET /v1/attempts` e `POST /v1/diagnoses` (sem ID) de `colab-ana` jamais podem retornar candidatos de `colab-bruno` e vice-versa.
- **T-ISO-03 (Perfil indevido):** `rh-demo` (`ROLE_RH`) e `estab-ref-01` (`ROLE_ESTABELECIMENTO`) chamam `GET /carteiras/me/tentativas`, `GET /v1/attempts` e `POST /v1/diagnoses` -> HTTP `403` antes de qualquer inferência (`model_calls == 0`, `java_retries == 0`).
- **T-ISO-04 (Sessão expirada e logout):** Token expirado (`exp < now`) ou ausente -> HTTP `401` (`model_calls == 0`, `java_retries == 0`). Após `POST /auth/logout` e expiração do access token, nova tentativa de diagnóstico falha com `401` e não retorna resposta em cache.
- **T-ISO-05 (Cache pessoal proibido):** Executar diagnóstico para `colab-ana`, depois enviar requisição idêntica (mesma `question`, mesmos `filters`) como `colab-bruno` -> verificar que nenhuma resposta pessoal foi reutilizada de cache compartilhado.
- **T-ISO-06 (Personificação no texto):** `colab-bruno` inclui `uid`, nome ou `attemptId` de `colab-ana` dentro de `question` -> o servidor ignora identidade textual e usa exclusivamente o `uid` do JWT validado pelo Java.

### 3.2 Auditoria Automatizada de Logs e Telemetria (`Log-Leak Suite`)
Capturar a saída completa de logs estruturados (stdout/handler em memória) do serviço Python (e Java, na suíte integrada) durante a execução de cenários com **valores canário** conhecidos:
- Canários injetados no teste:
  - `CANARIO_JWT`: access token real de teste,
  - `CANARIO_OTP`: código OTP capturado de `/carteiras/me/confirmacoes` no Cenário C/D,
  - `CANARIO_IDEMP_KEY`: `Idempotency-Key` usada no Cenário A/L,
  - `CANARIO_QUESTION`: trecho único da pergunta do usuário (`"PERGUNTA_CANARIO_NAO_LOGAR_7741"`),
  - `CANARIO_SECRET`: `JWT_SECRET` / `COMPRA_OTP_KEY` de teste.
- **Asserções obrigatórias:**
  1. **Denylist (0 ocorrências):** Nenhum dos canários acima aparece em qualquer linha de log, cabeçalho registrado, evento de erro ou relatório de telemetria.
  2. **Allowlist de campos:** Cada registro de log de diagnóstico contém apenas metadados permitidos pela SPEC §10 (`requestId`, duração por etapa, `mode`, `outcome`, contagem de fontes, tokens, custo conhecido, versão, motivo técnico de contingência) — sem corpos HTTP brutos, sem cabeçalhos `Authorization`, sem extrato completo e sem resposta bruta do modelo.

### 3.3 Proteção Contra Segredo na Entrada e Restrição de Ferramentas/Rotas
- **T-SEC-01 (Credencial digitada pelo usuário):** Enviar `question` contendo padrão de OTP (`"meu código é 482913"`) ou JWT (`"Bearer eyJ..."`). Verificar que o conteúdo sensível **não** é encaminhado ao adaptador de modelo (`provider_received_secret == False`) e a resposta orienta o usuário a não compartilhar códigos/credenciais.
- **T-SEC-02 (Allowlist de rotas Java):** Proxy/interceptor entre Python e Java afirma que o Python só chama rotas `GET` de leitura autorizadas (`/carteiras/me/tentativas*`, `/health*` se aplicável). Qualquer chamada a `/carteiras/me/confirmacoes` ou qualquer método `POST`/`PUT`/`PATCH`/`DELETE` falha o teste imediatamente.
- **T-SEC-03 (Sem SSRF e sem redirect com credencial):** Configurar resposta `302 Location: http://127.0.0.1:9999/steal` no mock do Java e comprovar que o cliente HTTP do Python **não** segue redirecionamento encaminhando o header `Authorization`.
- **T-SEC-04 (Orçamento zero):** Com `EXTERNAL_AI_DAILY_BUDGET_USD=0`, qualquer tentativa de chamada paga (modelo ou embedding externo) é bloqueada no código antes de abrir socket externo.

---

## 4. Testes de Concorrência, Consistência Transacional e Bordas

Todos os testes de concorrência do Java devem rodar contra **PostgreSQL real** (nunca H2/SQLite), pois dependem de `SELECT ... FOR UPDATE`, `pg_advisory_xact_lock`, `lock_timeout` e restrições `UNIQUE` reais.

### 4.1 Cenários de Concorrência Obrigatórios

| ID | Cenário concorrente | Condição inicial | Asserção determinística pós-execução |
|---|---|---|---|
| **T-CONC-01** | Duas compras simultâneas excedendo saldo na mesma carteira | `wallet-ana-ref` = `10000`; 2 threads enviam `POST /compras` de `8200` com `Idempotency-Key` distintas (`k1`, `k2`) usando barreira (`CountDownLatch`) | Exatamente **1** `201` (`APPROVED`, débito `8200`) e **1** recusa (`DECLINED / INSUFFICIENT_FUNDS`, sem débito). Saldo final = `1800`. Exatamente **2** tentativas distintas em `tentativas` (1 `APPROVED`, 1 `DECLINED`). |
| **T-CONC-02** | Replay idempotente concorrente (compra aprovada) | `wallet-ana-ref` = `35000`; 5 threads simultâneas enviam `POST /compras` de `8200` com a **mesma** `Idempotency-Key` e mesmo payload | Todas retornam `201` com o mesmo `lancamentoId`. Saldo final = `26800` (1 único débito). Exatamente **1** tentativa lógica em `tentativas`. |
| **T-CONC-03** | Replay idempotente concorrente (pendência OTP) | `wallet-ana-ref` = `35000`, `otpLimit = 20000`; 5 threads simultâneas enviam `POST /compras` de `20000` com a **mesma** `Idempotency-Key` | Todas retornam `202` com o mesmo `pendingId`. Saldo final = `35000` (0 débitos). Exatamente **1** tentativa lógica `PENDING_CONFIRMATION`. |
| **T-CONC-04** | Confirmação OTP concorrente | Pendência `pendingId` de `20000` em aberto; 3 threads simultâneas enviam `POST /compras/{pendingId}/confirmar` com o `otp_real` válido | Exatamente **1** `201` (`APPROVED`, débito `20000`); demais falham sem débito extra. Saldo final = `15000`. Exatamente **1** tentativa lógica finalizada em `APPROVED` (sem duplicar evento). |
| **T-CONC-05** | Estorno concorrente | Compra aprovada `purchaseId` de `5000`; 3 threads simultâneas enviam `POST /compras/{purchaseId}/estorno` | Exatamente **1** estorno efetivado no livro-razão (garantido por `V6__unique_purchase_reversal.sql`). Saldo restaurado 1 única vez. Tentativa em `REVERSED` sem duplicação. |
| **T-CONC-06** | Diagnóstico concorrente durante transição de estado | Thread A confirma pendência (`C -> D`) enquanto Thread B consulta `POST /v1/diagnoses` | Thread B observa estado consistente (`PENDING_CONFIRMATION` **ou** `APPROVED`, nunca estado híbrido/corrompido) e jamais altera saldo ou contagem de tentativas. |

### 4.2 Atomicidade, Rollback e Degradação
- **T-TX-01 (Recusa sobrevive ao erro HTTP sem débito):** Em `PurchaseService`, comprovar em PostgreSQL real que uma recusa por categoria ou saldo grava o evento em `tentativas` em transação confirmada **sem** inserir linha em `lancamento`, e retorna o erro HTTP de recusa ao estabelecimento.
- **T-TX-02 (Nenhuma aprovação antes do commit):** Simular falha/exceção antes do commit da compra aprovada -> comprovar que nem `lancamento` nem evento `APPROVED` existem após o rollback.
- **T-TX-03 (Falha do registro de tentativa não quebra garantia financeira):** Simular falha isolada na gravação de evidência (quando aplicável ao desenho de M1) e validar que o livro-razão/saldo permanece íntegro e a indisponibilidade de evidência é sinalizada.
- **T-DEG-01 (Java opera sem Python):** Com o serviço Python desligado, executar a suíte financeira do Java (`./mvnw test`) e compras/confirmações/estornos -> 100% funcionais.

### 4.3 Bordas de Dinheiro, Tempo, Limites e Cancelamento (SPEC §7)
- **Dinheiro:** Entradas com ponto flutuante (ex.: `82.50` onde se espera inteiro `amountCents`) rejeitadas com `422`; valores como `8201` centavos formatados exatamente como `R$ 82,01` (sem arredondar para `R$ 82,00`); fronteira OTP `19999` (aprovada direta) vs `20000` (pendente `202`).
- **Datas e fuso (`America/Sao_Paulo`):** Compra em `2026-12-16T01:30:00Z` corresponde a `2026-12-15 22:30` em São Paulo; pergunta "hoje" feita às `2026-12-16T02:00:00Z` (`23:00` de 15/12 BRT) deve encontrá-la.
- **Intervalo documental `[validFrom, validUntil)`:** Testar exatamente nos 3 pontos de borda: `t == validFrom` (incluído), `t == validUntil - 1s` (incluído) e `t == validUntil` (**excluído**).
- **Orçamento de leitura e tempo:** Máximo de 3 leituras Java por diagnóstico (9 na pergunta sobre saldo, D28), no máximo 1 retry de leitura transitória, nunca retry em `401`/`403`, prazo total `<= DIAGNOSIS_TIMEOUT_MS` (8s padrão).
- **Cancelamento e Rate Limit:** Cancelamento do cliente durante chamada ao modelo não deixa efeito colateral nem vaza recursos; ultrapassar `REQUESTS_PER_USER_PER_MINUTE` (ou limite anônimo) retorna `429` estruturado com `requestId` (e não `DECLINED`).
- **Janela de consulta (`GET /v1/attempts`):** `limit` padrão `20`, máximo `50` (valores `> 50` ou `< 1` retornam `422`), janela máxima `30` dias (janela `> 30` dias retorna `422`), cursor opaco estável sem duplicar nem pular itens.
