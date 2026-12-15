---
documentId: "beneficios-demo"
version: "2"
section: "3.1"
title: "Confirmação por código de uso único (OTP) para compras de alto valor"
validFrom: "2026-07-01T00:00:00Z"
validUntil: null
categoria: "TODAS"
---

# 3.1 Confirmação por código de uso único (OTP) para compras de alto valor

A partir de `2026-07-01T00:00:00Z`, compras a partir do limite configurável de alto valor (padrão inicial de R$ 200,00 / 20000 centavos) entram em estado de pendência (`202` / `PENDING_CONFIRMATION`) e exigem confirmação por código de uso único (OTP).

Regras da pendência e confirmação:

- **Sem débito enquanto pendente:** a resposta `202` representa pendência sem lançamento financeiro no extrato.
- **Revalidação na confirmação:** ao confirmar o código no fluxo oficial, o servidor revalida o saldo disponível e o estado da carteira antes de efetivar o débito (`APPROVED`).
- **Expiração ou bloqueio:** caso o prazo de confirmação expire (`EXPIRED`) ou o limite de tentativas de código seja atingido (`BLOCKED`), a compra não é efetivada. O titular deve seguir a orientação do estado confirmado sem insistir em novas tentativas enquanto houver bloqueio.
- **Segurança do código:** o código OTP é de uso exclusivo no fluxo oficial de confirmação. O colaborador nunca deve digitar ou enviar o código OTP no assistente de diagnóstico nem compartilhá-lo com terceiros.
