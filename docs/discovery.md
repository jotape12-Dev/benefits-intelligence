# Descoberta consolidada · M0

**Como explicar uma compra que não aparece no extrato?** A reprodução local mostrou que tanto uma recusa quanto uma pendência podem deixar o extrato intacto. Para distinguir essas situações é preciso consultar a decisão no instante da tentativa. Uma política geral ajuda a contextualizar a decisão, mas o saldo atual e o texto do colaborador não provam a causa.

## Evidência nas bases originais

Esta síntese reúne as inspeções de [Java](discovery-java.md) em `f36ead7` e [iOS](discovery-ios.md) em `65bacd4`. A revisão iOS `19bb8e2` da proposta não estava no clone. As constatações abaixo descrevem M0, antes das mudanças dos marcos seguintes.

| Fluxo | Resultado observado com dados fictícios | Onde conferir |
|---|---|---|
| Compra aceita | O estabelecimento inicia a operação. O débito aparece no extrato e a repetição com a mesma chave e corpo devolve o recibo sem novo débito. | `PurchaseController.java`, `PurchaseTransactionService.java`, reprodução Java §4 |
| Recusa | Sob bloqueio da carteira, a categoria é verificada antes do saldo. As duas falhas devolvem o mesmo 422 e o rollback não deixa evidência consultável. A chave continua disponível. | `PurchaseIntegrationTest.failedBalanceCheckDoesNotConsumeKey`, descoberta Java §§2–4 |
| Confirmação | O 202 cria pendência sem reserva. Código errado incrementa o contador. A confirmação válida revalida o saldo e só então debita. | `PendingPurchaseTransactionService.java`, `PendingPurchaseService.java`, reprodução Java §4 |
| Estorno | O serviço vincula o estorno ao débito original. O extrato preserva o lançamento. | `ReversalTransactionService.java`, descoberta Java §2.3 |
| Cliente iOS | O decodificador esperava recibo também no 202. A sessão expirada exigia login e as mensagens não distinguiam falhas de confirmação. | `URLSessionBeneficiosAPI.swift`, `Models.swift`, `ErrorMessageMapper.swift`, descoberta iOS §3 |

## Contrato escolhido depois da descoberta

- O Java registra eventos separados do livro-razão a partir da migração V9. A fachada traduz uma recusa depois de confirmar a evidência sem débito. Se faltar registro, o diagnóstico se abstém. Compras antigas ficam sem reconstrução.
- Repetir um sucesso ou uma pendência com a mesma chave não duplica a decisão. Cada nova avaliação de recusa pode gerar outra tentativa. Isso limita a interpretação de volume e mantém o [risco de registros provocados por terceiros](risks.md).
- O [contrato Java](../contracts/java-attempts.openapi.yaml) restringe a leitura à lista e ao detalhe do titular. A autorização ocorre no Java. Ausência e objeto alheio têm a mesma resposta. A rota de confirmações expõe código e pode atualizar estado, por isso fica fora do adaptador.
- O [diagnóstico](../contracts/diagnosis.openapi.json) distingue estado da tentativa e motivo do último evento. Uma confirmação frustrada pode manter a pendência. Conflito de chave, sessão inválida e indisponibilidade técnica não comprovam recusa. Em caso de ambiguidade, pede seleção.
- O app precisa de uma entrada para tentativas independente do extrato. O Java identifica o estabelecimento sem fornecer nome de unidade. As alternativas usam catálogo fictício separado.

Consulte as [decisões D1–D11](decisions-m0.md) e o [roteiro de reprodução](../README.md). A hipótese de que a explicação facilita o atendimento permanece [em aberto](product-validation.md).
