# Java: quando uma compra é recusada por limite de pendências

Lido no código da `beneficios-api`, commit `4e1542d82fb328ad10612f958d01506720f8ac3d`: `PurchaseTransactionService.purchase` e `pendingQuotaExceeded`. O README de lá também descreve o teto ("Teto de pendentes"). Aqui fica o que o BI e os cenários de avaliação precisam saber. Se o Java mudar, vale o código dele.

## A regra

Uma compra nova é recusada com `PENDING_LIMIT_REACHED` (HTTP 409 para a loja) quando já existem, na janela:

- **5 ou mais** pendências na mesma carteira, em qualquer loja; **ou**
- **2 ou mais** pendências na mesma carteira **e** na mesma loja.

Ou seja, a 6ª na carteira ou a 3ª na loja é recusada. Os números 5 e 2 são fixos no código.

## O que conta

- **Conta** toda pendência que não foi confirmada: a que ainda aguarda e a que esgotou as tentativas de código. A vencida já saiu da janela, porque os dois prazos são o mesmo.
- **Não conta** a confirmada, nem a de outra carteira do mesmo titular.
- **Janela:** criadas há menos que a validade do código (`app.compra.otp-ttl`, 5 minutos por padrão). Vale a criação: esgotar as tentativas não libera a vaga nem reinicia o prazo.

Por isso a recusa pode ocorrer **sem nenhuma compra aguardando confirmação**: duas esgotadas na mesma loja bastam.

## Quando a regra é avaliada

Só para compra que exigiria código: valor igual ou maior que `app.compra.otp-limite-centavos` (R$ 200,00 por padrão). Antes dela vêm, nesta ordem, categoria e saldo. Uma compra abaixo desse valor nunca é recusada por limite de pendências, e uma sem saldo é recusada por saldo.

Repetir a mesma requisição, com a mesma chave de idempotência:

- **compra concluída, ou pendência ainda válida:** devolve o resultado anterior, sem contar de novo;
- **pendência vencida ou esgotada:** 409, e não o resultado anterior;
- **recusa:** não é gravada para repetição. A compra é avaliada de novo, e uma recusada por limite pode passar depois da janela.

## Para quem escreve cenário

Uma recusa por limite só é plausível com valor a partir do limite de código, saldo suficiente e, nos minutos anteriores, 2 pendências não confirmadas na mesma carteira e loja ou 5 na carteira. O validador de casos **não** confere isso.
