---
documentId: "beneficios-demo"
version: "1"
section: "2.2"
title: "Exceção para estabelecimentos com múltiplas categorias habilitadas"
validFrom: "2026-01-01T00:00:00Z"
validUntil: null
categoria: "TODAS"
---

# 2.2 Exceção para estabelecimentos com múltiplas categorias habilitadas

Como exceção à regra de categoria única descrita na seção 2.1, uma unidade credenciada fictícia pode possuir cadastro simultâneo para `ALIMENTACAO` e `REFEICAO` (por exemplo, padarias ou empórios com área de refeição e mercearia).

Nesses casos, a compatibilidade é avaliada contra a categoria informada pelo terminal no instante da tentativa:

- Se a carteira apresentada corresponder à categoria configurada naquela tentativa, a validação de categoria é satisfeita.
- Se o terminal enviar apenas uma das categorias e o colaborador apresentar a outra carteira, a tentativa continua sujeita a recusa por `CATEGORY_MISMATCH`.

A habilitação múltipla do estabelecimento não permite combinar saldos de carteiras diferentes na mesma compra nem transferir valores entre `ALIMENTACAO` e `REFEICAO`.
