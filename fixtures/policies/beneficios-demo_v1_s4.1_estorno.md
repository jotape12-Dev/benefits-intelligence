---
documentId: "beneficios-demo"
version: "1"
section: "4.1"
title: "Estorno de compra aprovada"
validFrom: "2026-01-01T00:00:00Z"
validUntil: null
categoria: "TODAS"
---

# 4.1 Estorno de compra aprovada

Uma compra já aprovada e debitada pode ser estornada pelo estabelecimento no fluxo autorizado da plataforma, gerando um lançamento de estorno (`ESTORNO`) vinculado ao identificador da compra original no livro-razão imutável.

Quando uma tentativa aparece no estado `REVERSED`, isso indica que a compra original foi estornada e o valor retornou à carteira de origem — não se trata de uma nova recusa.

Regras e limites aplicáveis:

- **Apenas compras são estornáveis:** lançamentos de crédito (`CREDITO`) ou de estorno anterior não podem ser estornados; a mesma compra não pode ser estornada duas vezes.
- **Sem estorno automático pelo assistente:** o serviço de diagnóstico é estritamente de leitura e nunca executa estornos ou ajustes financeiros. Caso o colaborador discorde de uma cobrança aprovada sem estorno registrado, deve contatar o estabelecimento ou o atendimento humano.
