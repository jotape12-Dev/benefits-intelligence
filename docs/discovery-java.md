# Descoberta Java (M0) • beneficios-api

Autor: Agente Trilho (IA) • Data: 2026-12-15 • Base: `beneficios-api` `f36ead7`, sem alterações de código, em clone próprio na branch `feat/attempt-evidence`.

Legenda: **[FATO]** verificado no código, num teste ou numa execução. **[HIP]** hipótese ou inferência. **[LIM]** limitação da verificação. **[PROPOSTA]** ainda não implementado e à espera de aprovação.

## 1. Estado do repositório e da suíte

| Item | Resultado |
|---|---|
| Revisão | [FATO] `git fetch`: `main = origin/main = f36ead7779e5`, árvore limpa. Branch de trabalho `feat/attempt-evidence`, sem commits |
| Suíte | [FATO] `./mvnw -B test` → **118 testes, 0 falhas, 0 erros, 0 ignorados, BUILD SUCCESS** |
| Pré-requisito de ambiente | [FATO] A primeira execução deu 7 erros (`Could not find a valid Docker environment`). O colima expõe `~/.colima/default/docker.sock` e não `/var/run/docker.sock`. Funciona com `DOCKER_HOST=unix://$HOME/.colima/default/docker.sock TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE=/var/run/docker.sock`. Nada global foi alterado |
| `docker compose` | [FATO] Plugin ausente nesta máquina. A reprodução usou `docker run postgres:16-alpine` mais `java -jar` |
| CI | [LIM] Não verificado: sem acesso remoto autorizado. A contagem histórica de 118 coincide por acaso, não é meta |

## 2. Mapa dos fluxos (evidência por arquivo)

### 2.1 Compra `POST /compras` (perfil ESTABELECIMENTO)
- `PurchaseController.java:23-31`: o `uid` do JWT é o estabelecimento. O corpo `{carteiraId, valorCentavos}` vem do estabelecimento; **o colaborador não participa da chamada**.
- `PurchaseTransactionService.java:51-116`, uma única transação `@Transactional`. A ordem das decisões é:
  1. Chave de idempotência ausente, em branco ou com mais de 128 caracteres → `InvalidIdempotencyKeyException` (400) (`:53`).
  2. `pg_advisory_xact_lock(hash(estabelecimento|chave))` (`:56`, `PurchaseLockKeys.java`).
  3. Replay concluído em `compra_idempotencia`: hash diferente dá 409; hash igual devolve o **snapshot 201 gravado** (`:58-64`).
  4. Replay pendente em `compra_pendente`: hash diferente dá 409; já usado ou expirado dá 409 `PendingPurchaseConflict`; senão, o mesmo 202 (`:66-80`).
  5. Estabelecimento inexistente → 404 (`:82-84`).
  6. `SELECT categoria FROM carteira ... FOR UPDATE`: lock da carteira (`:88`); lock ocupado → 503 (`:91`); carteira inexistente → 404 (`:94`).
  7. **Categoria diferente → `PurchaseRejectedException`** (`:95`).
  8. Saldo calculado pela soma do livro-razão sob o lock (`:98-101`). **Saldo insuficiente → `PurchaseRejectedException`** (`:102`). Estouro numérico → `ArithmeticException` (500), coberto por `PurchaseIntegrationTest.java:262`.
  9. `valor >= app.compra.otp-limite-centavos` (padrão 20000) → cota de pendências (5 por carteira e 2 por carteira+estabelecimento numa janela de TTL), excedida dá 409 (`:118-126`). Senão cria `compra_pendente` e responde 202 (`:104-107`).
  10. Débito em `lancamento` mais snapshot em `compra_idempotencia` → 201 (`:109-115`).
- [FATO] A categoria é verificada antes do saldo: quando as duas falham, o motivo efetivo é a categoria.
- [FATO] O saldo é revalidado antes de criar a pendência. A pendência **não reserva** saldo (V8 não tem coluna de reserva).

### 2.2 Confirmação OTP `POST /compras/{id}/confirmar` (ESTABELECIMENTO)
- `PendingPurchaseTransactionService.java:48-126` devolve `ConfirmationResult` (tipo selado, `:193-201`) em vez de lançar exceção. `PendingPurchaseService.java:7,16-26` só traduz para exceção HTTP **depois do commit** (padrão "D1" do próprio repositório).
- Precedência: inexistente 404 → estabelecimento alheio 403 → `ESGOTADA` 423 → não pendente 409 → expirada (grava `EXPIRADA`) 409 → código errado (grava `tentativas+1`; na 3ª vira `ESGOTADA`) **401** → saldo insuficiente **422, sem gravar nada** → débito + snapshot de idempotência + `CONFIRMADA` → 201.
- [FATO] O OTP não é persistido: é um HMAC de `(pendingId, carteiraId, criadoEm)` (`OtpCodeGenerator.java:27-48`).
- [FATO] `GET /carteiras/me/confirmacoes` (COLABORADOR) **devolve o código em claro** (`PendingPurchaseTransactionService.java:162`, `ConfirmationView.codigo`). Na reprodução, o campo `codigo` veio com 6 dígitos (valor ocultado no registro). Confirma a restrição da SPEC: o assistente nunca deve chamar essa rota.
- [FATO] Essa mesma rota é um GET que **escreve** (marca pendências vencidas como `EXPIRADA`, `:141-149`).

### 2.3 Estorno `POST /compras/{id}/estorno` (ESTABELECIMENTO)
- `ReversalTransactionService.java:29-70`: o id é o `lancamento.id` do débito. Precedência: inexistente 404 → tipo diferente de DEBITO 422 → alheio 403 → lock da carteira → já estornado 409. Insere `ESTORNO` com `lancamento_estornado_id`. A unicidade é garantida por `uq_lancamento_estornado_id` (V6) e por `ReversalService.java:18-37`.
- [FATO] O estorno não revalida a categoria atual (`ReversalIntegrationTest.java:161`) e não altera o snapshot de idempotência (`:134`).

### 2.4 Saldo e extrato
- `WalletService.java:52-79`: o saldo é a soma do livro-razão por carteira do `colaborador_id`. O extrato pagina apenas `lancamento` (CREDITO, DEBITO e ESTORNO).
- [FATO] Pendências e recusas **não aparecem** no extrato (confirmado na execução, §4).

### 2.5 Persistência (V1–V8)
| Migração | Conteúdo relevante |
|---|---|
| V1 | `app_user(profile RH/COLABORADOR/ESTABELECIMENTO)` |
| V2/V3 | `estabelecimento(id = app_user.id, categoria)`, `carteira(colaborador_id, categoria)`, `lancamento` só de inserção (triggers contra UPDATE, DELETE e TRUNCATE) |
| V4/V5 | `compra_idempotencia`: só de inserção, `status_code CHECK = 201`, FK para `lancamento` |
| V6 | Um estorno por débito |
| V7 | `refresh_token` (hash) |
| V8 | `compra_pendente`: estados `PENDENTE/CONFIRMADA/EXPIRADA/ESGOTADA`, `tentativas` 0–3, `lancamento_id` obrigatório quando `CONFIRMADA` |

## 3. Respostas às perguntas obrigatórias do M0

1. **Já existe registro de tentativas?** [FATO] **Não.** Não há tabela, log nem evento de recusa. `grep` no log da aplicação durante a reprodução: 0 ocorrências de recusa.
2. **Quais recusas sobrevivem ao rollback?**
   - Compra recusada por categoria ou saldo: **nenhuma**. A exceção é lançada dentro de `@Transactional` e o rollback é total (`PurchaseTransactionService.java:95,102`). Os testes confirmam que a recusa **não consome a chave**: `PurchaseIntegrationTest.java:246` (`failedBalanceCheckDoesNotConsumeKey`: crédito → mesma chave → 201) e `:272` (carteira inexistente → criada → mesma chave → 201).
   - Cota de pendência excedida (409): nenhuma.
   - Confirmação: o código errado e a expiração **sobrevivem** (resultado de domínio + commit). A confirmação com saldo insuficiente **não grava nada** (`OtpPurchaseIntegrationTest.java:208`: `tentativas` continua 0 e a pendência fica `PENDENTE`).
3. **Vínculo com o titular**: [FATO] apenas indireto, por `carteira.colaborador_id`. A compra pendente guarda `carteira_id` e o débito guarda `carteira_id`. Quem informa a carteira é o estabelecimento.
4. **Os dois motivos de recusa são distinguíveis hoje?** [FATO] **Não**: uma exceção única e uma mensagem única, "Compra incompatível com a categoria ou saldo disponível" (`ApiExceptionHandler.java:71-74`). O motivo só existe na pilha de execução, por um instante.

## 4. Reprodução local (usuários fictícios do seed `R__seed_local_users.sql`)

Ambiente: `postgres:16-alpine` em `127.0.0.1:55432`, API em `:18080`, perfil `local`, segredos aleatórios descartáveis. **Railway não foi usada.** Os dois foram removidos depois da execução. O script está em `scripts/repro-m0-java.sh` (proposto para versionar com este documento).

| Passo | HTTP | Banco (`lancamento` / `compra_idempotencia` / `compra_pendente`) | Extrato |
|---|---|---|---|
| Crédito RH 30000 | 201 | CREDITO:30000 / 0 / – | – |
| **Aceita** 1500 (REFEICAO) | 201 `{lancamentoId:2,…}` | +DEBITO:1500 / 1 / – | mostra o débito |
| Replay aceita, mesma chave | 201, **corpo idêntico** | sem mudança | sem mudança |
| **Recusa saldo** 29000 | 422 "categoria ou saldo" | **sem mudança** | **nada** |
| **Recusa categoria** (estabelecimento ALIMENTACAO, carteira REFEICAO) | 422, **mesmo corpo** | **sem mudança** | **nada** |
| Replay da recusa, mesma chave | 422 (reavaliada; nada registrado) | sem mudança | nada |
| **Pendente** 20000 | 202 `{compraPendenteId, expiraEm}` | PENDENTE:t0 | **nada** |
| Replay pendente | 202 idêntico | sem mudança | nada |
| OTP errado | **401** "Código de confirmação inválido" | PENDENTE:**t1** | nada |
| OTP correto | 201 | +DEBITO:20000 / 2 / CONFIRMADA | mostra o débito |

Conclusão [FATO]: a decisão de recusa é **irrecuperável** depois da resposta. Nem o saldo atual nem a ausência de débito permitem distinguir saldo de categoria. Isso confirma a "decisão fundamental" da SPEC.

## 5. Crítica à SPEC (onde não se sustenta no código)

1. **"Replay idempotente de recusa" contraria a semântica atual.** A API Java define que a recusa não consome a chave e que a mesma chave é **reavaliada** (testes `:246` e `:272`). Guardar a recusa como snapshot idempotente quebraria esses testes e mudaria o contrato do estabelecimento, o que a própria SPEC proíbe. Resolvido pela **D1 do CTO** (`decisions-m0.md`): cada avaliação 422 gera uma nova tentativa (§6.4).
2. **`merchantUnitId` não existe.** Estabelecimento é igual a `app_user`, com **uma única categoria** e sem nome, endereço ou unidade. `acceptedCategory` é um valor único. Mensagens do tipo "a loja X aceitava…" não têm dado de nome. Para o M5/M6 isso exigirá um modelo novo; para o M1 basta o id opaco mais a categoria.
3. **A compra é iniciada pelo estabelecimento, não pelo colaborador.** O vínculo com o titular é a `carteiraId` enviada pelo estabelecimento. [HIP/risco] Qualquer estabelecimento que conheça um UUID de carteira gera recusas no histórico de outra pessoa (os UUIDs do seed são previsíveis). Isso não é falha financeira, mas é uma fonte de ruído e de engenharia social. Mitigação proposta: registrar somente quando a carteira existe; considerar um limite por estabelecimento em fase futura.
4. **401 já significa "OTP errado"** em `/compras/{id}/confirmar` (`ApiExceptionHandler.java:106-109`); 423 significa esgotada e 409 significa expirada. A regra "401 = sessão inválida, nunca repetir" vale para o Python (que não chama essa rota), mas QA e iOS precisam saber que **nessa rota** 401 não é falha de sessão.
5. **EXPIRADA é preguiçosa.** O banco só muda o estado quando alguém confirma ou lista. Um registro `PENDENTE` com `expira_em` no passado já é expirado pela regra do Java (`PendingPurchaseTransactionService.java:83`). A projeção deve aplicar essa mesma regra na leitura, sem escrever, e marcar `asOf`. Isso **não** é estimativa: é a regra implementada.
6. **`ruleVersion` não existe** no código. Proposta: uma constante versionada no Java (`purchase-rules/1`), incrementada quando a ordem ou as regras mudarem. Antes da V9, nula.
7. **A tabela de estados não cobre a cota de pendências (409)**, que é uma recusa de negócio vinculada ao titular. Resolvido pela **D3**: `DECLINED / PENDING_LIMIT_REACHED`.
8. **Dois relógios.** `lancamento.criado_em` usa `CURRENT_TIMESTAMP` do banco (início da transação), enquanto `compra_pendente` usa o `Clock` injetado. Proposta: `occurredAt` vem do `Clock` (testável) e `recordedAt` vem de `clock_timestamp()` do banco. Documentar que podem divergir em milissegundos.
9. **`BLOCKED` da SPEC não existe no domínio.** `ESGOTADA` significa apenas tentativas de OTP esgotadas, não bloqueio de cartão ou conta. **D3**: expor `EXHAUSTED`, nunca `BLOCKED`.
10. **O histórico anterior à V9 não é reconstruível.** Compras antigas não terão tentativa. Um estorno de compra antiga não terá evento. A SPEC já proíbe reconstruir; o contrato precisa expor isso (`404` ou ausência), sem inventar.
11. O M0 cita `docs/discovery.md`; este arquivo é a parte Java (`discovery-java.md`) por divisão de frente.

## 6. [PROPOSTA] Contrato M1, à espera de aprovação

### 6.1 Migração V9 aditiva (somente tabelas novas, sem alterar V1–V8)

```sql
CREATE TABLE tentativa_compra (                    -- projeção do estado atual (1 linha por tentativa lógica)
  id UUID PRIMARY KEY,                             -- attemptId opaco (aleatório)
  estabelecimento_id UUID NOT NULL REFERENCES estabelecimento(id),
  carteira_id UUID NOT NULL REFERENCES carteira(id),
  titular_id UUID NOT NULL REFERENCES app_user(id),-- colaborador_id lido sob o lock da carteira
  valor_centavos BIGINT NOT NULL CHECK (valor_centavos > 0),
  moeda CHAR(3) NOT NULL DEFAULT 'BRL' CHECK (moeda = 'BRL'),
  categoria_carteira VARCHAR(20) NOT NULL,
  categoria_aceita VARCHAR(20) NOT NULL,
  estado VARCHAR(30) NOT NULL CHECK (estado IN ('APPROVED','DECLINED','PENDING_CONFIRMATION','EXPIRED','EXHAUSTED','REVERSED')),
  motivo VARCHAR(40),
  compra_pendente_id UUID UNIQUE REFERENCES compra_pendente(id),
  lancamento_id BIGINT UNIQUE REFERENCES lancamento(id),
  estorno_lancamento_id BIGINT UNIQUE REFERENCES lancamento(id),
  versao INT NOT NULL DEFAULT 1,
  ocorrido_em TIMESTAMPTZ NOT NULL,                -- instante da 1ª decisão (Clock); chave do cursor
  atualizado_em TIMESTAMPTZ NOT NULL
);
CREATE INDEX idx_tentativa_titular_ocorrido ON tentativa_compra (titular_id, ocorrido_em DESC, id DESC);

CREATE TABLE tentativa_evento (                    -- histórico só de inserção (mesmos triggers do lancamento)
  id UUID PRIMARY KEY,                             -- eventId
  tentativa_id UUID NOT NULL REFERENCES tentativa_compra(id),
  sequencia INT NOT NULL CHECK (sequencia >= 1),
  tipo VARCHAR(40) NOT NULL,                       -- DECIDED, PENDING_CREATED, CONFIRMATION_FAILED, CONFIRMATION_DECLINED, CONFIRMED, EXPIRED, EXHAUSTED, REVERSED
  estado VARCHAR(30) NOT NULL, motivo VARCHAR(40), regra_versao VARCHAR(40),
  saldo_disponivel_centavos BIGINT,                -- só em INSUFFICIENT_FUNDS; capturado sob o lock
  ocorrido_em TIMESTAMPTZ NOT NULL,                -- Clock injetado
  registrado_em TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
  CONSTRAINT uq_evento_ordem UNIQUE (tentativa_id, sequencia)
);
```
Sem chave de idempotência nem hash na tentativa: com a D1, nada precisa correlacionar recusas pela chave (minimização). A pendência é ligada por `compra_pendente_id` e o débito por `lancamento_id`, exposto como `ledgerEntryId` (D4). A tentativa não é um lançamento: nenhuma FK de `lancamento` aponta para ela e o saldo continua sendo calculado só pelo livro-razão. `tentativa_compra` aceita UPDATE (é uma projeção); `tentativa_evento` é só de inserção.

### 6.2 Mapeamento domínio → estado canônico

| Situação no código | `status` / `reasonCode` | Evento |
|---|---|---|
| Categoria diferente (`:95`) | `DECLINED` / `CATEGORY_MISMATCH` | DECIDED (com `walletCategory`, `acceptedCategory`) |
| Saldo insuficiente na compra (`:102`) | `DECLINED` / `INSUFFICIENT_FUNDS` | DECIDED (+ `availableCentsAtDecision`, restrito ao titular) |
| 201 direto | `APPROVED` / – | DECIDED (+ `purchaseId`) |
| 202 criado | `PENDING_CONFIRMATION` / – | PENDING_CREATED |
| OTP errado (< máx.) | continua `PENDING_CONFIRMATION` / `CONFIRMATION_CODE_INVALID` | CONFIRMATION_FAILED (sem código) |
| OTP esgotado (`ESGOTADA`, 423) | `EXHAUSTED` / `CONFIRMATION_ATTEMPTS_EXHAUSTED` (D3) | EXHAUSTED |
| Expirada gravada, ou `PENDENTE` com `expira_em <= agora` na leitura | `EXPIRED` / `CONFIRMATION_EXPIRED` | EXPIRED (gravado quando o Java persiste; projetado na leitura senão) |
| Confirmação com saldo insuficiente | tentativa continua `PENDING_CONFIRMATION`; o **evento** registra `DECLINED` / `INSUFFICIENT_FUNDS` (D3) | CONFIRMATION_DECLINED (+ saldo) |
| Confirmada | `APPROVED` | CONFIRMED (+ `purchaseId`) |
| Estorno de débito com tentativa | `REVERSED` | REVERSED (+ `reversalId`) |
| Cota de pendências (409) | `DECLINED` / `PENDING_LIMIT_REACHED` (D3) | DECIDED |
| **Não registrar:** 400, 401/403 de sessão ou perfil, 404 de estabelecimento ou carteira, 409 de conflito de idempotência, 409 de pendência usada, 503 de lock, 500 de estouro | – | nenhum (sem vínculo verificável, ou falha técnica) |

### 6.3 Recusa sem rollback (padrão D1 já existente)
- `PurchaseTransactionService.purchase` passa a devolver um `PurchaseOutcome` selado (`Approved`, `Pending`, `Declined(reason, …)`), sem lançar `PurchaseRejectedException` dentro da transação. A transação grava `tentativa_compra` + `tentativa_evento` e **confirma o commit sem débito**. A fachada `PurchaseService` lança a exceção **depois do commit**, e o `ApiExceptionHandler` continua emitindo **exatamente o mesmo 422 e o mesmo corpo** de hoje (o estabelecimento não vê mudança).
- Os caminhos aprovado e pendente gravam a tentativa **na mesma transação** do débito ou da pendência: se o registro falhar, a compra falha sem débito (a garantia financeira é preservada; não há aprovação gravada antes do commit).
- Falha ao gravar uma recusa: a recusa continua sendo recusa. A fachada responde o mesmo 422, registra uma métrica `attempt_evidence_unavailable` sem dados pessoais, e a leitura não terá o evento (o Python responde `INSUFFICIENT_EVIDENCE`). Teste com injeção de falha obrigatório.
- Lock: os inserts ocorrem sob o advisory lock `(estabelecimento, chave)` e o `FOR UPDATE` da carteira, que já existem, sem lock novo nem mudança de ordem de lock.

### 6.4 Regras de replay (D1 do CTO, Opção A)
- Replay 201 ou 202 (snapshot existente em `compra_idempotencia`/`compra_pendente`): **nenhum evento**, nenhuma linha nova. A detecção já acontece antes de qualquer decisão (`PurchaseTransactionService.java:58-80`).
- Cada avaliação que termina em 422 (ou no 409 de cota) cria **uma nova tentativa** com um evento DECIDED. Uma repetição de transporte de uma recusa aparece como duas tentativas, um custo documentado. Recusa → crédito → mesma chave → 201 gera duas tentativas (DECLINED e APPROVED), sem reescrever a primeira.
- 202 → confirmação → estorno: **um único** `attemptId`, com eventos sequenciados (`sequencia` 1..n sob o lock da pendência ou da carteira).
- [LIM] Uma repetição de transporte e uma nova tentativa legítima continuam indistinguíveis no Java. O Python deve tratar várias recusas idênticas próximas como possível repetição, sem afirmar que houve duas compras.

### 6.5 Leitura (detalhe em `contracts/java-attempts.openapi.yaml`)
- `GET /carteiras/me/tentativas?from&to&cursor&limit`: perfil COLABORADOR, `titular_id = uid` do JWT, janela máxima de 30 dias, `limit` padrão 20 e máximo 50, cursor opaco `(criado_em,id)`.
- `GET /carteiras/me/tentativas/{attemptId}`: tentativa ausente ou alheia → **o mesmo 404**; perfil indevido → 403; sem o código OTP, a chave ou o hash.
- Somente leitura: diferente de `/confirmacoes`, não escreve `EXPIRADA`. Projeta o estado e devolve `asOf` e `version`.

### 6.6 Testes de aceite M1 propostos (PostgreSQL real via Testcontainers)
Recusa de categoria e de saldo consultável sem débito e com o mesmo 422 de hoje; replay 201/202 sem novo evento nem tentativa; recusa repetida → duas tentativas DECLINED (D1); recusa → crédito → mesma chave → uma tentativa DECLINED e uma APPROVED; cota de pendências → DECLINED/PENDING_LIMIT_REACHED; confirmação sem saldo → evento DECLINED com a tentativa ainda PENDING_CONFIRMATION; isolamento entre dois colaboradores (404 idêntico); 403 para ESTABELECIMENTO e RH; pendente → OTP errado → confirmada; pendente vencida projetada como EXPIRED sem escrita; estorno → REVERSED; 20 compras concorrentes com eventos consistentes com o livro-razão; falha injetada no registro da recusa → 422 mantido e nenhum evento falso; falha no registro de aprovação → sem débito; os testes atuais `:246`/`:272` continuam verdes **sem edição**; o OTP nunca aparece em evento, log ou resposta.

## 6.7 Confronto com `decisions-m0.md` (main `2bffe9b`)
| Decisão | Bate com o código? | Observação |
|---|---|---|
| D1 (nova tentativa por 422) | Sim | Substitui a minha proposta anterior de deduplicação. Removi `chave_ref`, `requisicao_hash` e `reavaliacoes` da V9 |
| D2 (PurchaseOutcome + commit sob lock + fachada) | Sim | O lock da carteira (`:88`) é adquirido **antes** das verificações de categoria e saldo, e a cota também vem depois dele. A D2 é silenciosa sobre **falha ao gravar a recusa**: proponho manter o 422 e registrar a métrica (§6.3), pendente de aceite |
| D3 EXHAUSTED / EXPIRED lazy / cota | Sim | **Ambiguidade:** o "evento DECLINED/INSUFFICIENT_FUNDS mantendo PENDENTE" precisa separar o status do **evento** (`DECLINED`) do status atual da **tentativa** (`PENDING_CONFIRMATION`). Senão o Python lê a pendência como recusada. O contrato modela isso com `event.type=CONFIRMATION_DECLINED`. A D3 não cita o **OTP errado**: proponho o evento CONFIRMATION_FAILED/`CONFIRMATION_CODE_INVALID` sem mudar o estado |
| D3 "202→201→REVERSED" | Parcial | O estorno só gera evento para débitos com tentativa (posteriores à V9). Estorno de compra antiga: nenhuma tentativa e nenhuma reconstrução |
| D4 ids e cursor | Sim | `merchantId` = `estabelecimento.id` = `app_user.id` (UUID, nunca `username`). Cursor por (`ocorrido_em`, `id`) |
| D5 (validação via leitura Java) | Sim | Os endpoints novos exigem um JWT de COLABORADOR. Um ESTABELECIMENTO ou RH recebe 403, o que o Python precisa tratar como perfil indevido, não como sessão inválida |
| D7 (sem endpoint de relógio) | Sim | EXPIRED só é demonstrável em teste com `MutableClockConfiguration` ou esperando o TTL de 5 min (`COMPRA_OTP_TTL` configurável no ambiente local) |

## 7. Lacunas e pendências
- O nome e a unidade do estabelecimento não existem (afeta o M2 e as mensagens e o M5/M6).
- Mitigação de ruído por carteira alheia (§5.3) fora do M1.
- CI remoto não verificado. A rodada de testes do M1 será local, com o socket do colima.
