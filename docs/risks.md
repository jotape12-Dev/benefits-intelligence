# Riscos registrados

Dono: Agente Trilho (IA). Legenda: **[FATO]** verificado em código ou teste; **[HIP]** hipótese ainda não medida; **[PENDENTE]** sem mitigação implementada.

## R1 • Recusas geradas por terceiros no histórico do titular

**Origem.** Aprovação do contrato Java em `docs/decisions-m0.md`, que aceita este risco, e `docs/discovery-java.md` §5.3.

### Descrição
- [FATO] A compra é iniciada pelo **estabelecimento**: `POST /compras` com o perfil `ESTABELECIMENTO`, e o corpo `{carteiraId, valorCentavos}` vem dele (`PurchaseController.java`). O colaborador não participa da chamada.
- [FATO] Desde a V9 (`beneficios-api` `feat/attempt-evidence`, `e2db88d`), cada recusa por categoria, por saldo ou pela cota de pendências cria uma tentativa ligada ao titular da carteira (`tentativa_compra.titular_id = carteira.colaborador_id`), visível em `GET /carteiras/me/tentativas`.
- Consequência: **qualquer estabelecimento autenticado que conheça o UUID de uma carteira** consegue criar tentativas recusadas no histórico de outra pessoa, sem débito nenhum. Pela decisão D1, cada 422 é uma tentativa nova; repetir a chamada gera N registros.
- [FATO] Os UUIDs do seed local são previsíveis (`10000000-…-0001`). Em produção são aleatórios (`UUID.randomUUID()` no cadastro de teste), mas aparecem para o estabelecimento em cada compra legítima (`carteiraId` no recibo 201) e para o próprio titular no extrato.

### Impacto
| Vetor | Efeito | Gravidade |
|---|---|---|
| Ruído no histórico | Lista de tentativas poluída e diagnóstico menos útil ("várias recusas que não fiz") | Média |
| Engenharia social | Recusas falsas usadas como pretexto ("sua carteira está com problema, informe o código") | Média |
| Diagnóstico enganoso | O assistente explica uma recusa real do Java que o titular não reconhece | Baixa: o fato registrado é verdadeiro (houve uma tentativa) |
| Financeiro | Nenhum: a recusa não debita, não reserva saldo e não consome a chave | Nula |
| Vazamento | [FATO] A recusa não revela saldo ao estabelecimento: o 422 é idêntico para categoria e saldo; `availableCentsAtDecision` só aparece para o titular | Nula para terceiros |

### Atenuações vigentes
1. [FATO] Só grava se a carteira existir. Carteira inexistente devolve 404 e não registra nada (teste `technicalFailuresAreNeverRecorded`).
2. [FATO] Sem notificação ao titular. A tentativa só é vista quando o titular consulta, então não há canal ativo para assédio.
3. [FATO] Requisições sem autenticação, com perfil indevido, com chave inválida, com conflito de idempotência, de estabelecimento inexistente ou que caem em timeout de lock não geram evento.
4. [FATO] Cada tentativa expõe `merchantId`. O diagnóstico e o atendimento conseguem atribuir o ruído a um estabelecimento específico.
5. [FATO] A cota de pendências (2 por estabelecimento e carteira, 5 por carteira, na janela do TTL) limita apenas pendências de valor alto, **não** recusas.
6. Orientação ao diagnóstico (M2/M3): várias recusas idênticas próximas no tempo devem ser descritas como "possível repetição", sem afirmar que o titular fez várias compras (§6.4 do discovery). Nunca pedir código OTP.

### Pendências
- [PENDENTE, M5+] **Limite de recusas por carteira e estabelecimento**, por exemplo N recusas por janela antes de responder 429 ou parar de registrar. Exige decidir se uma recusa acima do limite ainda deve ser registrada, que é evidência útil para a operação.
- [PENDENTE, M5/M6] **Sinal operacional**: agregar recusas por `merchantId` e carteiras distintas como indicador de abuso ou de divergência de rede, usando apenas agregados sanitizados.
- [PENDENTE] **Prova de presença do titular**: a compra não tem fator do colaborador (exceto o OTP acima do limite). Isso está fora do escopo do MVP e mudaria o fluxo de pagamento.
- [HIP] O volume desse abuso não foi medido. Não há dado real; não estimar frequência.

### Teste que mostra o comportamento atual
`AttemptEvidenceIntegrationTest.ownersAreIsolatedWithTheSame404AndWrongProfilesGet403` gera uma recusa na carteira de outro titular a partir de um estabelecimento qualquer, e ela aparece na lista **desse** titular. É o comportamento aceito e documentado, não um defeito.

## R2 • Repetição de transporte de um 422 aparece como duas tentativas

- [FATO] É uma consequência da D1. O Java não distingue o reenvio da mesma chave de uma nova tentativa legítima.
- Atenuação: o diagnóstico trata recusas idênticas e próximas como possível repetição (veja R1, item 6).
- Pendência: nenhuma no MVP. Exigiria que o estabelecimento enviasse um identificador de tentativa de caixa.

## R3 • Evidência indisponível em falha de gravação

- [FATO] Pela decisão (c), uma falha ao gravar a recusa mantém o 422 e incrementa `attempt_evidence_unavailable`, sem criar evento. A ausência de tentativa, portanto, **não prova** que não houve tentativa.
- Atenuação: o diagnóstico responde UNKNOWN ou INSUFFICIENT_EVIDENCE e nunca deduz a causa.
- [PENDENTE] O contador fica em memória e é exposto só em log WARN (não há actuator). Não existe alerta.
