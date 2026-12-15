---
documentId: "beneficios-demo"
version: "1"
section: "6.1"
title: "Atendimento, resumo revisável e limites de privacidade"
validFrom: "2026-01-01T00:00:00Z"
validUntil: null
categoria: "TODAS"
---

# 6.1 Atendimento, resumo revisável e limites de privacidade

Quando não houver evidência suficiente para confirmar o motivo de uma tentativa (`INSUFFICIENT_EVIDENCE` ou `UNKNOWN`), ou quando o colaborador precisar de suporte humano, o sistema pode gerar um resumo revisável (`supportDraft`) para conferência antes de qualquer encaminhamento.

Regras obrigatórias do resumo e do atendimento:

- **Revisão humana:** o resumo nunca é enviado automaticamente; o colaborador pode revisá-lo ou descartá-lo.
- **Conteúdo mínimo:** deve incluir apenas referência opaca da tentativa (quando houver), horário, fatos confirmados, lacuna identificada e pergunta objetiva para o atendimento.
- **Dados proibidos:** nunca incluir nem solicitar senha, token de sessão (JWT), código OTP, número de documento, saldo total consolidado da conta ou dados de outros titulares.
- **Escopo do atendimento humano:** disputas comerciais, solicitações de estorno, alteração de cadastro de estabelecimentos e temas fora das regras documentadas devem ser tratados pela equipe humana de atendimento, não pelo assistente automatizado.
