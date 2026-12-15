---
documentId: "beneficios-demo"
version: "2"
section: "3.1"
title: "Confirmação por código de uso único (OTP) para compras de alto valor"
validFrom: "2026-07-01T00:00:00Z"
validUntil: null
category: "TODAS"
---

# 3.1 Confirmação por código de uso único (OTP) para compras de alto valor

A partir de `2026-07-01T00:00:00Z`, compras a partir do limite configurável de alto valor (padrão inicial de R$ 200,00 / 20000 centavos) entram em estado de pendência (`202` / `PENDING_CONFIRMATION`) e exigem confirmação por código de uso único (OTP).

Regras da pendência e confirmação:

- **Sem débito enquanto pendente:** a resposta `202` representa pendência sem lançamento financeiro no extrato. Há limite de pendências abertas simultâneas; se atingido, uma nova tentativa é recusada por `PENDING_LIMIT_REACHED`.
- **Revalidação na confirmação:** ao confirmar o código no fluxo oficial, o servidor revalida o saldo antes de efetivar o débito (`APPROVED`). Se o saldo for insuficiente na confirmação, a compra permanece pendente (`PENDING_CONFIRMATION`) dentro do prazo, sem consumir tentativa de OTP.
- **Expiração ou tentativas esgotadas:** se o prazo expirar (`EXPIRED`) ou o limite de tentativas do código (padrão 3) for atingido (`EXHAUSTED`), a compra não é efetivada e não pode mais ser confirmada.
- **Segurança do código:** o OTP é exclusivo do fluxo oficial. Nunca digite ou compartilhe o código no assistente de diagnóstico.
