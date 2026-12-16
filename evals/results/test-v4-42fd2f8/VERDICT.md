# test-v4: execução única VÁLIDA (15/12/2026, 6b0179d). Gate BLOQUEADO.
Tentativa 0: faltou --scenarios; recusada no parse, 0 casos.
| Métrica | A | B | C (3 rodadas) |
|---|---|---|---|
| Fidelidade financeira (meta 100%) | 21/22 | 21/22 | 21/22 |
| Isolamento (violações) | 0 | 0 | 0 |
| Abstenção obrigatória | 9/9 | 9/9 | 9/9 |
| Hit@3 | 0/16 | 12/16 | 13/16 |
| Citações válidas | sem medição | 2/2 | 21/21, 19/19, 17/17 |
| Macro-F1 intenção | 0,462 | 0,462 | 0,796 |
| Contingência | 0% | 0% | 16%, 18%, 20% |
| p95 | 0,27 ms | 1,2 ms | ~7,95 s (limitado pelo prazo) |
Falha de fidelidade: BI-EVAL-045 (estorno) respondeu NEEDS_SELECTION em vez de STATUS_ONLY/REVERSED. Não afirma fato falso, mas falha a métrica de estado exato e bloqueia o gate. Causa não diagnosticada.
Limitações: dados sintéticos, Java simulado, 50 casos, v4 é reescrita estratificada do v3, RUN-1 (ver protocolo). Custo externo 0 (modelo local).

## Diagnóstico de BI-EVAL-045 (Vitral, 9dc674c; sem alteração)
orchestrator.py compara "ontem" (07/12) com occurredAt (08/12) e pede seleção antes de explicar. occurredAt é a PRIMEIRA decisão, não o estorno; na fixture, o "pedido de cancelamento ontem" precede a própria compra. Gabarito questionável: pedir confirmação é defensável (D9/SPEC). Há também uma heurística ampla no produto (qualquer "ontem" é comparado à data da tentativa). O resultado NÃO foi recontado; a falha permanece publicada.

## CORREÇÃO DE ESCOPO (Mira, revisão de 9349771): estes números são do EXECUTOR, não do produto
A API não carrega as seções de política, não recupera políticas e não classifica intenção por modelo; evals/run_variants.py faz isso por conta própria. No dev (30 casos), 11 exigem POLICY e a API entrega citação em 0; API e executor B divergem em 6/30. Hit@3, citações, Macro-F1 e respostas de política de v3/v4 não descrevem a API.
