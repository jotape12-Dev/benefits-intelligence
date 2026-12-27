# Roteiro de demonstração

> A IA deste projeto **não está aprovada** ([test-v8](../evals/results/test-v8-c97790b/VERDICT.md)). A entrega está bloqueada em A, B e C, inclusive no modo por regras, sem modelo. É o modo deste roteiro, que mostra as telas e o fluxo e não mede a qualidade das respostas. Use só dados fictícios.

Cinco passos, com um Mac e **um** simulador de iPhone. Os requisitos estão na [demo local](../README.md#demo-local-sem-serviço-pago).

## Preparar

1. Na raiz deste repositório, em um checkout novo: `make demo-ios`. Espere `Demo conferida`.
2. Na raiz do [beneficios-ios](https://github.com/jotape12-Dev/beneficios-ios): `xcodegen generate`, `open BeneficiosApp.xcodeproj`, esquema **BeneficiosApp**, Debug, um simulador de iPhone, executar.

Todos os usuários usam a senha pública de teste `password`. Para trocar de perfil, toque em **Sair**. A carteira de refeição é `10000000-0000-0000-0000-000000000001`.

## 1. RH credita, depois de conferir

Entre com `rh.demo@example.invalid`. Informe a carteira e `500,00` e toque em **Revisar crédito**. A folha mostra o valor e a carteira inteira. Toque em **Creditar R$ 500,00**.

## 2. Caixa cobra um valor alto

Entre com `estabelecimento.demo@example.invalid`. Informe a carteira e `200,00` e toque em **Cobrar**. A compra fica pendente, sem débito, e a tela mostra a **Referência**.

Com dois aparelhos, o colaborador veria o código em **Confirmações**. Com um simulador só, sair do caixa perderia a pendência, então o Terminal faz o papel do colaborador:

```sh
TOKEN=$(curl -sS http://localhost:8080/auth/login -H 'Content-Type: application/json' \
  -d '{"username":"colaborador.demo@example.invalid","password":"password"}' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["accessToken"])')
curl -sS http://localhost:8080/carteiras/me/confirmacoes -H "Authorization: Bearer $TOKEN" \
  | python3 -c 'import json,sys; [print(c["compraPendenteId"], c["codigo"]) for c in json.load(sys.stdin)]'
```

Pode sair mais de uma linha, porque o preparo da demo também deixa uma compra pendente. Use o código da linha com a **mesma referência** da tela. Toque em **Confirmar compra**: aparece o recibo.

Para ver o aviso no passo seguinte, cobre `200,00` mais uma vez e não confirme. O Java aceita no máximo duas pendências por estabelecimento na mesma carteira; a terceira é recusada.

## 3. Colaborador confere a carteira

Entre com `colaborador.demo@example.invalid`, em até cinco minutos. O topo avisa que há compra a confirmar. Abra o aviso: o código fica oculto até **Mostrar código**. Volte e toque em **Por que meu saldo mudou?**. A resposta vem de frases fixas, com o extrato dos últimos 7 dias.

## 4. Colaborador entende uma recusa

Em **Tentativas recentes** há duas recusas de R$ 82,00 com a mesma aparência. Abra **a de baixo**, que foi por categoria. Toque em **Entender esta compra**. Depois abra **Ver alternativas próximas**, digite `Bairro Aurora` e toque em **Buscar**. As lojas são de um catálogo fictício, separado das do Java.

## 5. Painel de operação

Abra <http://127.0.0.1:18000/ops>. Copie o conteúdo de `.local/ops_token` para **Token operacional**, sem mostrá-lo em tela compartilhada. A fila mostra alertas sintéticos. **Abrir** mostra o fato observado, a hipótese e a próxima verificação. Um alerta não bloqueia loja nem muda o resultado de compra. As compras dos passos 1 a 4 **não aparecem** no painel nesta demo.

## Encerrar

`python3 scripts/demo_local.py --down`. Os volumes são preservados. Para repetir com dados limpos, use outro checkout.

Executado em 26/12/2026, num simulador de iPhone 17 (iOS 27.2), com `make demo-ios`: passos 1 a 4 por um teste de interface temporário, não versionado, e o painel pelo navegador. O comando do passo 2 foi executado à parte. Ninguém seguiu o roteiro à mão.
