---
documentId: "beneficios-demo"
version: "1"
section: "2.1"
title: "Compatibilidade de categoria entre carteira e estabelecimento"
validFrom: "2026-01-01T00:00:00Z"
validUntil: null
categoria: "TODAS"
---

# 2.1 Compatibilidade de categoria entre carteira e estabelecimento

Para que uma compra seja autorizada, a categoria da carteira apresentada pelo colaborador deve ser compatível com a categoria aceita pelo estabelecimento credenciado naquela tentativa.

No programa fictício de demonstração, as categorias válidas são `ALIMENTACAO` e `REFEICAO`. Uma tentativa realizada com carteira `ALIMENTACAO` em um estabelecimento habilitado apenas para `REFEICAO` (ou o inverso) é recusada por incompatibilidade de categoria (`CATEGORY_MISMATCH`), mesmo quando há saldo suficiente na carteira utilizada.

A recusa por incompatibilidade de categoria não gera débito nem lançamento financeiro no extrato. O colaborador deve verificar se possui carteira na categoria compatível registrada para o estabelecimento, sem que isso constitua garantia de aprovação de uma nova tentativa.
