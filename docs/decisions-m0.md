# Decisões M0 (CTO) — rascunho v1, sujeito a confirmação por docs/discovery-java.md

Base: revisão crítica `docs/spec-review.md` (branch feat/spec-review, eabecd4). Cada decisão: escolha, alternativa, custo.

| # | Decisão | Alternativa | Custo assumido |
|---|---|---|---|
| D1 | **Opção A**: cada avaliação de recusa 422 gera um novo `attemptId`. Não-duplicação por replay vale só para 201/202 (mesma Idempotency-Key). Preserva `failedBalanceCheckDoesNotConsumeKey`. | B: correlacionar por hash de chave/payload e permitir DECLINED→APPROVED | Reenvio de transporte de um 422 aparece como duas tentativas; documentar. Evita mexer na semântica atual (SPEC §4). |
| D2 | Padrão D1 do PendingPurchaseService: resultado de domínio sealed `PurchaseOutcome`, commit do evento (sem débito) sob lock da carteira, tradução para 422 numa fachada não transacional. `availableCentsAtDecision` só em INSUFFICIENT_FUNDS. | Transação separada `REQUIRES_NEW` para o evento | Refatora a fachada de compra; coberta por teste de rollback e pela suíte existente. |
| D3 | Estados: ESGOTADA→`EXHAUSTED` (423); EXPIRED projetado na leitura via `Clock` injetado (expiração lazy, sem job); saldo insuficiente na confirmação registra evento DECLINED/INSUFFICIENT_FUNDS no mesmo `attemptId` mantendo PENDENTE; quota de pendências (409)→DECLINED/`PENDING_LIMIT_REACHED`. Uma tentativa = um `attemptId` com eventos sequenciados (202→201→REVERSED). BLOCKED da SPEC não existe e não é exposto. | Expor BLOCKED genérico | UNKNOWN cobre o que o Java não prova. |
| D4 | IDs: `attemptId` UUID, `ledgerEntryId` int64 nullable, `merchantId` UUID (nunca `username`). Sem nome de loja no Java (só id+categoria): a API devolve `merchantId` e categoria; nome é lacuna registrada. Python NUNCA chama `/carteiras/me/confirmacoes`. Cursor keyset (`occurredAt`,`attemptId`) opaco; `candidatesHasMore`/`candidatesNextCursor` no diagnóstico. | Criar tabela de lojas | Lacuna de UX documentada; fora de escopo alterar cadastro. |
| D5 | Validação do JWT no Java: toda rota de negócio do Python começa com uma leitura Java autenticada (a própria `GET /carteiras/me/tentativas[...]`), contabilizada nas 3 leituras. Perguntas OUT_OF_SCOPE também validam token antes de responder. Sem segredo JWT no Python. | Validar assinatura no Python | 1 chamada Java extra em OUT_OF_SCOPE. |
| D6 | Protocolo de avaliação: Prova fecha taxonomia de intenções, denominadores e regra anti-vazamento em evals/SCHEMA.md. Iteração só em dev(30); teste(50) congelado e executado uma vez por versão de gabarito; correção de falha → nova versão `test-v2` com relatório de ambas; Macro-F1 reporta suporte por classe e é marcado "baixa potência estatística" com 50 casos. | Ajustar pelo teste | Metas não atingidas ficam REPORTADAS, não escondidas. |
| D7 | `make seed` usa só endpoints oficiais do Java (créditos/compras) e o seed local existente; relógio controlado só em testes (MutableClock) — nenhum endpoint de relógio na API. | Endpoint de avanço de relógio | EXPIRED/fuso cobertos por teste, não por demo ao vivo. |
| D8 | Variante C: modo `live` só com modelo local/credencial autorizada; senão `replay` + `live não avaliado`. Matriz de wheels Python 3.15.3 validada em `make doctor`/CI (Forja). | — | MVP fecha com A e B reais e C em replay. |
| D9 | Texto do usuário contradiz a tentativa selecionada (ex.: valor diferente) → `NEEDS_SELECTION` (pedir confirmação), sem explicar o motivo. `EXPLAINED` exige evidência completa; evidência parcial → `STATUS_ONLY`. A SPEC não fixa o outcome da contradição; decisão do CTO a partir da proposta da Forja. | Novo outcome `NEEDS_CONFIRMATION` | Reaproveita o contrato existente; a UI precisa distinguir "escolha" de "confirme" pelo campo `candidates`. |

## Aprovação do contrato Java (CTO, após docs/discovery-java.md @56b80ab)
Aprovados: V9 aditiva, `contracts/java-attempts.openapi.yaml`, mapeamento §6.2, padrão D1 §6.3, replay §6.4.
- (a) Status do EVENTO separado do status da TENTATIVA; confirmação com saldo insuficiente = evento `CONFIRMATION_DECLINED`/INSUFFICIENT_FUNDS e a tentativa segue `PENDING_CONFIRMATION`. Substitui a redação ambígua de D3.
- (b) OTP errado = evento `CONFIRMATION_FAILED`/`CONFIRMATION_CODE_INVALID`, sem mudar estado; nunca expor o código.
- (c) Falha ao gravar a recusa: manter o mesmo 422 financeiro, métrica `attempt_evidence_unavailable`, sem evento falso; o diagnóstico responde "evidência indisponível" (UNKNOWN), nunca inventa causa.
- (d) Compras/estornos anteriores à V9 ficam sem tentativa; não reconstruir histórico.
- `ruleVersion` = `purchase-rules/1`. `merchantUnitId` não existe: usar `merchantId` (UUID) sem nome de loja (lacuna registrada).
- Risco aceito e documentado: um estabelecimento que conheça o UUID de uma carteira pode gerar recusas no histórico do titular. Mitigação do MVP: só gravar se a carteira existir; sem notificação ao titular; limite por carteira fica como pendência para M5+ (registrar em docs/risks).
- Ambiente: testes Java exigem `DOCKER_HOST=unix://$HOME/.colima/default/docker.sock TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE=/var/run/docker.sock`.

## D10 (CTO, 15/12/2026) — reasonCode em pendência com falha de confirmação
Em `PENDING_CONFIRMATION` com último evento `CONFIRMATION_DECLINED/INSUFFICIENT_FUNDS` ou `CONFIRMATION_FAILED/CONFIRMATION_CODE_INVALID`, o diagnóstico mantém `status=PENDING_CONFIRMATION` e preenche `reasonCode` com o motivo do último evento da tentativa, derivado pelo Python a partir de `events[]` do detalhe `GET /carteiras/me/tentativas/{attemptId}`. O Java NÃO muda: `AttemptSummary.reasonCode` segue nulo em PENDING_CONFIRMATION e a lista não traz eventos (contrato dbc956c preservado; Opção A do Trilho). Alternativa: reasonCode nulo + campo separado `confirmationReason` (descartada: duplica contrato). Custo: `reasonCode` em estado pendente não indica recusa terminal; a mensagem fixa deixa isso explícito.

## D11 (CTO, 15/12/2026) — outcome por estado (alinha regras ao gabarito revisado)
Medição real no dev mostrou Fidelidade 6/14 idêntica em A/B/C porque rules.py devolve EXPLAINED onde o gabarito (test-v1/v2, revisado pela Mira) espera STATUS_ONLY. Regra única: `EXPLAINED` somente quando há CAUSA de recusa a explicar (DECLINED com INSUFFICIENT_FUNDS, CATEGORY_MISMATCH ou PENDING_LIMIT_REACHED, com a evidência completa). `STATUS_ONLY` quando o Java prova o estado mas não há recusa a explicar: APPROVED, REVERSED, PENDING_CONFIRMATION (inclui falha de confirmação), EXPIRED, EXHAUSTED. Alternativa descartada: reescrever o gabarito congelado (custo: test-v3 e perda de revisão). Contradição entre texto e tentativa continua NEEDS_SELECTION (D9); dois valores no texto (compra e saldo) NÃO são contradição: só se compara o valor ligado à compra/tentativa.

## D12 (CTO, 15/12/2026) — escolhas do M6 (proposta da Forja, feat/ops 3c3a68d)
(a) Revisões em SQLite próprio (lock por PK alert_id+version, trilha só de inserção): aprovado para demo local de instância única. Alternativa: PostgreSQL do serviço. Custo: não escala para várias instâncias; o arquivo precisa persistir em volume e sobreviver a `make down`.
(b) Operador = token sintético em OPS_TOKEN_FILE; JWT de RH/colaborador não vale: aprovado.
(c) Transições de estado definidas no README: aprovadas sob revisão da Mira.
(d) `/v1/merchants/nearby` exige JWT do colaborador validado no Java: aprovado.
(e) Arquivo de alertas como base de estado/versão: aprovado; o exemplo do contrato NÃO vale para o aceite — a demo do M6 usa a saída do detector e os relatos da Vitral.

## D13 (CTO, 15/12/2026) — detector do M5
Manter a REGRA como detector principal; mediana/MAD roda apenas em sombra (comparação, sem gerar alerta operacional). Parecer da Mira (docs/review-wire.md): orçamento top-10/dia não saturou, cobertura (2/4) e tempo até detecção empatam, e a queda de falsos (3→1 no teste) ocorre em ruído estacionário do mesmo simulador, sem prova sob mudança de regime. Alternativa: adotar MAD. Custo: possivelmente mais falsos alertas que o MAD teria evitado. Reavaliar com incidentes e ruído de outra origem.

## D14 (CTO, 15/12/2026) — instante de detecção no M5
A análise é em lote diário: o alerta só pode existir quando o dia local da janela termina. `detectedAt`/`firstDetectedAt` = 00:00 local seguinte ao dia analisado (America/Sao_Paulo), e o tempo até detecção é medido até esse instante (≈24 h no caso auditado, sem somar 24 h à abertura da loja). `episodeKey` e o UUIDv5 seguem o contrato: data local de `firstDetectedAt`. Alternativa: fechamento da loja (19,5 h); descartada por supor uma execução que o projeto não tem. Custo: métrica mais conservadora.

## D15 (CTO, 15/12/2026) — classificador de relatos do M6 como medido
Teste único (a0160ca, fixtures/m6 v1.1.0): macro-F1 0,688 (52/78) contra 1,000 no dev (66/66): o classificador por regras não generaliza. Decisão: publicar o resultado como está, sem reajuste sobre o teste; classificação tratada como sugestão sujeita a revisão humana. Melhorias futuras exigem novo conjunto de teste independente (v2) da Prova. Alternativa: iterar agora (descartada: contaminaria o teste). Custo: qualidade baixa em 'aceitação' e 'outros' permanece no MVP do M6.

Nota a D15 (parecer Mira, docs/review-m6-relatos.md): resultado 0,688 confirmado (test executado 1x). "Unidade 78/78" é trivial (merchantId já vem no relato) e não deve ser citada como extração. Pendências para M6: REL-1 (export descarta grupo em silêncio) e REL-2 (classe/confirmação invisíveis na UI, o que impede a revisão humana da sugestão).

## D16 (CTO, 15/12/2026) — M7: mapa e nomes
GET /v1/merchants/nearby não expõe coordenadas: o mapa mostra só a área pesquisada e a lista é a apresentação equivalente; contrato inalterado. Em Alternativas exibem-se os nomes (fictícios) que o serviço devolve; no local da tentativa permanece 'Estabelecimento <sufixo>' (Java não tem nome). Limitações: VoiceOver ponta a ponta e localização real concedida não verificados. Revisar se o produto exigir pinos no mapa.

## D17 (usuário, 15/12/2026) — uma rodada de melhoria, prazo 16/12
O usuário escolheu melhorar antes de entregar. Regras: melhorias calibradas SÓ em dados de desenvolvimento; autores do produto não veem test-v5 nem casos do test-v4 além do 045 já diagnosticado (contaminação declarada); test-v5 novo, escrito pela QA e revisado antes; execução única; uma rodada apenas: se ficar abaixo da meta, publica-se como está, com v3, v4 e v5.
Cronograma (America/Sao_Paulo, 16/12): congelar código 12:00; test-v5 14:00; handoff 20:00.
Metas: fidelidade 100%, isolamento 0, abstenção 100%, Hit@3 >= 90%, Macro-F1 >= 0,85, citações 100%.

## D18 (CTO, 15/12/2026) — test-v5 congelado sem alterações
Aprovado pela Mira: branch feat/eval-test-v5 1c23b5f, cases 0e8a6cfe…, scenarios 256fb765…. Mantido como está (trocar caso após a revisão exigiria novo ciclo). Ressalvas a declarar no relatório: cobertura não mede um dos defeitos já conhecidos (verificar por teste de desenvolvimento); cegamento depende de disciplina (antes da execução, auditar se os autores acessaram o material); Hit@3 não comparável com v4 (composição diferente); uma proximidade com dev e um dado que o executor fornece e a API não recebe; RUN-1 continua.

## D19 (CTO, 15/12/2026) — test-v5 reaberto antes de qualquer execução (substitui o congelamento de D18)
Revisão corrigiu a própria aprovação: há caso cujo gabarito premia resposta que não responde, e parte dos casos tem equivalente semântico no dev-v2 já entregue aos autores. Como nada foi executado, a QA substitui esses casos (em vez de publicar com/sem), sem alterar a política; novo hash e nova revisão.

## D20 (CTO, 15/12/2026) — test-v5 congelado; autorização de push registrada
- test-v5 congelado para a execução única: feat/eval-test-v5 4b437b4, cases 53e88882…, scenarios 6450772b… (re-revisão aprovada). Ressalva baixa: restam proximidades de sentido com o dev.
- Push para origin (GitHub PRIVADO jotape12-Dev/benefits-intelligence): autorizado pelo usuário por escrito em 15/12/2026 ("como estamos produzindo a tanto tempo sem nenhum versionamento remoto? Resolva isso agora."), após a proposta de repositório privado. Executado pelo CTO. Não autoriza push aos repositórios públicos beneficios-api/beneficios-ios, nem publicação.

## D21 (CTO, 15/12/2026) — paridade API x executor é bloqueante
API e executor devem chamar a MESMA função (classificação de intenção, recuperação, resposta de política, guarda de data, barreira de credencial); o executor só monta cenários. Sem isso o test-v5 não roda como medição do produto. Os resultados de v4 e anteriores descrevem o protótipo do executor. M3 volta a ABERTO.
test-v5 congelado (substitui D20 nos hashes): 7c8f145, cases 41e963c8…, scenarios 6450772b….

## D22 (CTO, 15/12/2026) — explicação e citações
C usar o modelo só para classificar intenção é aceito (compatível com SPEC §7, parecer Mira), com mensagem financeira determinística. Porém diagnóstico de tentativa com causa regrada tem de continuar citando a política, por recuperação determinística (motivo -> seção), sem 2ª chamada ao modelo. Regras de busca feitas para consertar perguntas específicas do dev não são aceitas como ganho.

## D23 (CTO, 15/12/2026) — achados do QA pós-v5
QA-T1 e QA-T2 (respostas de política sobre saldo): defeitos conhecidos, NÃO corrigidos, para que o produto entregue continue sendo o medido no test-v5. QA-T3 (IA local inalcançável via compose, queda silenciosa para regras) e QA-T4 (demo-full exige histórico git): corrigir, pois não alteram o que foi medido; T3 com teste e sem ampliar destinos além do host local explicitamente autorizado.

## D24 (dono do produto, 16/12/2026; registrado pelo Trilho antes de executar o test-v6) — metas do M4 valem para a variante C
As metas do SPEC §7 para aprovar o M4 se aplicam à **variante C** (modelo local `qwen2.5:7b-instruct` para intenção, com busca e mensagem financeira determinística). As variantes por regras (A e B) passam a ser **contingência**. Elas continuam sendo executadas e publicadas ao lado, inclusive com as metas que não atingem. A decisão foi tomada antes de qualquer execução do test-v6 (protocolo c0947b3, casos aprovados pela Mira). Código avaliado: main 25da4d8.

**Visibilidade da escolha:** no test-v5, C já era a melhor variante (Macro-F1 0,860 contra 0,491 de B; Hit@3 84% contra 76%). Escolher C como referência favorece o resultado. Por isso a decisão fica registrada aqui, e o relatório do v6 mostra A, B e C lado a lado. Consequência para o produto: o README e o runbook precisam dizer que o modo que atende às metas é o live local, e que `rules` (padrão sem modelo) é contingência com desempenho inferior. Os bloqueios de isolamento, fidelidade e efeito financeiro continuam valendo para **todas** as variantes.

## D25 (dono do produto, 16/12/2026) — M4 encerrado como não aprovado
O M4 fica encerrado com o resultado do test-v6, sem nova rodada: **não aprovado**. Em C, fidelidade 20/21, abstenção 8/10, Hit@3 19/24 (79,2%) e Macro-F1 0,810 ficaram abaixo das metas. As correções aceitas depois do teste (barreira de credencial, centavos por extenso, mês com "deste ano") não foram medidas em conjunto inédito e não mudam o veredito. Melhorar a recuperação e a interpretação fica como trabalho futuro e exigiria um test-v7 com casos novos.

## D26 (dono do produto, 22/12/2026; registrado pelo Trilho) — houve desvio do §9 do protocolo do test-v7
**Decisão:** ajustar o código de decisão a partir dos casos do test-v7 foi um **desvio do protocolo**. O §9 do [protocolo](eval-protocol-test-v7.md) lista "o código de decisão ajustado com base nestes casos" entre o que não pode mudar em nenhum momento. O §8 permite usar o conjunto gasto como material de desenvolvimento. Os dois trechos estão em tensão, e a decisão é tratar o caso como desvio.

**O que mudou depois da execução em `a82fc03`.** A origem foi conferida no despacho das tarefas, nos PRs e nos arquivos alterados. O despacho não está no repositório, e os textos do #5, #6 e #7 não declaram que partiram do v7:

| PRs | Origem | Desvio |
|---|---|---|
| #5 (credencial), #6 (valor e estado), #7 (escopo), #8 (busca híbrida), #9 (segunda verificação de escopo) | Falhas vistas nos casos do v7, que os autores foram autorizados a ler. O #6 também resolve pendências do #4, sem relação com o v7. | **Sim** |
| #10 (contingência da segunda verificação) | Teste de paridade que falhava desde o #7 e revisão do #9. Altera `app/`, mas só o registro da contingência, sem mudar respostas. Complementa o #7 e o #9. | Não |
| #12 (reserva de prazo para a busca) | QA posterior, feita com frases novas. Altera `app/`. | Não |
| #11 (relatório de avaliação) e #13 (stack e `mutation-check`) | Revisão do #10 e a mesma QA. Não alteram `app/`. | Não |

**Responsabilidade:** o CTO despachou as correções sem conferir o §9. O Trilho, autor do protocolo, do #8 e do #9, também não apontou o conflito ao receber a tarefa. A revisão (Mira), do #5 ao #11, também não o apontou. Ela suspeitou da origem no v7 antes do merge do #5 ao #7 e não levou a suspeita ao CTO. O conflito foi apontado na revisão do #14.

**Consequências:**
- O [resultado do v7](../evals/results/test-v7-a82fc03/VERDICT.md) não muda: **não aprovado**. Ele foi medido em `a82fc03`, antes dessas correções.
- As correções ficam.
- **Nenhuma melhora está comprovada.** O #8 e o #9 trazem medições feitas de novo sobre os casos do v7. Elas são diagnóstico, não prova.
- Só um test-v8, com casos novos escritos por quem não escreveu o código medido, pode provar melhora.
- A tensão entre o §8 e o §9 continua no texto do protocolo do v7, que não foi alterado. O protocolo do v8 precisa resolvê-la.

## D27 (CTO, 22/12/2026; proposta e registro do Trilho) — leitor do Java tolera código novo
**Decisão:** o leitor do contrato Java ignora campo desconhecido e aceita motivo ou categoria desconhecidos sem derrubar a consulta. Antes, qualquer novidade virava HTTP 503, e um item novo derrubava a lista inteira.

| Novidade no Java | Resposta do BI |
|---|---|
| Campo novo | Ignorado, sem aviso |
| Motivo novo numa recusa | Informa a recusa e o valor. Diz que não foi possível confirmar o motivo |
| Motivo novo em outro estado ou na confirmação | A explicação vira `INSUFFICIENT_EVIDENCE` e não afirma estado nem valor¹ |
| Categoria nova em `CATEGORY_MISMATCH` | `STATUS_ONLY`: informa a recusa por categoria, sem nomear a categoria nova nem citar a norma |
| Categoria nova com outro motivo ou estado | Resposta normal, porque a categoria não participa dela |

¹ Se a pergunta divergir do registro, a resposta continua sendo o pedido de confirmação (`NEEDS_SELECTION`), que mostra o valor e a data da tentativa.

**Continuam estritos (HTTP 503):** valor, moeda, saldo, estado, tipo e sequência de eventos, datas, identificadores, titular, limite da página e coerência entre resumo e evento. Campo conhecido ausente também falha. Saldo na decisão só é aceito com `INSUFFICIENT_FUNDS`, então um motivo novo que traga saldo continua falhando. Código novo precisa ter o formato das constantes do Java (`A-Z`, `0-9`, `_`, até 64 caracteres).

**Contrato publicado:** não muda. O código desconhecido não vai para resposta, log ou modelo. O log registra só a quantidade de tentativas afetadas.

**Prova:** `python -m evals.reader_mutation_check` afrouxa o código uma regra por vez e exige que a suíte reprove. Roda em `make mutation-check`.

**Risco aceito:** um campo novo que mude o sentido de um campo antigo passa sem ser notado. Uma mudança assim exige versão nova do contrato.

## D28 (proposta do Trilho, 25/12/2026; aguarda revisão) — pergunta sobre saldo usa até 9 leituras Java

**Problema:** o desenho previa duas leituras, saldo e extrato, e supunha que um lançamento entre elas faria a conta não fechar. Com duas leituras não há com o que comparar: o saldo inicial sai errado sem sinal.

**Escolha:** ler o extrato, o saldo e de novo o total de lançamentos. O livro só recebe inclusões, então total igual nas duas pontas prova que nada entrou no meio. São 3 leituras no caso comum e 9 no pior: duas passagens de duas páginas, saldo e total, mais a repetição de uma falha transitória. O teto de 3 continua nas demais perguntas, e o prazo total de 8 segundos vale para todas.

**Contrato:** `outcome` e `nextAction` não ganham valores. Entra um tipo de evidência, `STATEMENT`. O app iOS em `979ee6f` o decodifica como fonte não reconhecida e mostra o texto da mensagem.

**Modelo:** a pergunta é reconhecida por regra e respondida antes de criar o cliente do modelo, em qualquer modo. A classe não entrou nas intenções do classificador. Na execução de variantes ela aparece como `CHECK_PURCHASE_STATUS`; um test-v8 precisaria de rótulo próprio.

## D29 (dono do produto, 27/12/2026; registrado pela Prisma) — o produto mantém a regra no reconhecimento de saldo

**Contexto:** numa medição cega de 26/12/2026, combinar a regra com um modelo local aumentou o extrato nas perguntas sobre o próprio saldo de 18 para 49 em 80, mas entregou extrato em 7 perguntas sobre outra pessoa ou saldo fora do benefício, contra 0 da regra. O critério registrado antes não foi atendido (G1 e G2).

**Aprovação:** em 27/12/2026, à pergunta “publicar a comparação mantendo a regra no produto?”, o dono respondeu “pode publicar” (confirmado pelo CTO).

**Escolha:** manter a regra no produto. O ramo `exp/saldo-por-modelo` (`1942f305`) fica como experimento não mesclado. A comparação é publicada em [experimento-saldo-modelo.md](experimento-saldo-modelo.md).

**Custo aceito:** a maioria das perguntas legítimas do conjunto ficou sem extrato. Reabrir a escolha exige conjunto novo e critério registrado antes. Isto não é um v9 e não muda o veredito do test-v8.
