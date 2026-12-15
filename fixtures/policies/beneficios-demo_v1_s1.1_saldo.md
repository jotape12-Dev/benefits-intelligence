---
documentId: "beneficios-demo"
version: "1"
section: "1.1"
title: "Saldo por carteira e avaliação no instante da tentativa"
validFrom: "2026-01-01T00:00:00Z"
validUntil: null
categoria: "TODAS"
---

# 1.1 Saldo por carteira e avaliação no instante da tentativa

Cada colaborador pode possuir carteiras separadas por categoria de benefício (no domínio inicial, `ALIMENTACAO` e `REFEICAO`). O saldo é contabilizado exclusivamente em centavos inteiros em reais (BRL) e cada carteira é avaliada de forma independente.

A verificação de saldo ocorre no instante exato da tentativa de compra. Se o saldo disponível da carteira apresentada for menor que o valor solicitado naquele momento, a compra é recusada por insuficiência de saldo (`INSUFFICIENT_FUNDS`) sem gerar débito no livro-razão.

Créditos realizados após a tentativa aumentam o saldo atual da carteira, mas não alteram o motivo histórico de uma recusa anterior. Da mesma forma, saldo disponível em outra carteira de categoria diferente não é somado automaticamente para cobrir a compra.
