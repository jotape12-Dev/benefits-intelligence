# Última conferência antes do test-v5: `feat/wire@f44dd4c`

## Veredito: RODAR
Sem bloqueio. Declarar as limitações abaixo. Não recomendo outra rodada de código. Test-v5 não foi executado.

## Executado
- `unit`, `evals` (paridade B e C) e `integration`: passaram, 4 pulados (E2E).
- Dev A/B/C (Ollama local): fidelidade 14/14, abstenção 6/6, Hit@3 11/11, citações 17/17, fontes obrigatórias 11/11 (B e C), Macro-F1 0,891 (A/B) e 0,939 (C).
- Paridade própria, HTTP e SSE, B e C: 120 comparações, 0 divergência. BI-EVAL-019 agora cita §2.1.
- Política com 0, 1 e 3 compras (12 frases minhas): mesmo resultado nos três. Modelo real 11/12, regras 5/12. Em `2bc544e`, com 3 compras, era 0/12.
- Startup: com o banco fora, política responde 503 e recusa segue explicada; o índice se recupera sem reiniciar; 8 pedidos simultâneos, 11 trechos.
- Preflight v5 (só montagem): 46/46 cenários, 50/50 fixtures, 0 divergência; `validate_cases` rc=0.
- Sessões Codex, inclusive a mais nova: nenhum texto de pergunta do v5.

## Limitações a declarar
1. **MÉDIA, regressão inversa.** Sem `attemptId`, pergunta sobre uma compra pode receber política em vez de seleção. Frases comuns: 1/24 (regras) e 1/24 (modelo). Frases hostis, com "regra/limite/prazo/estorno": 3/15 e 5/15. Parte vem sem fonte ("não há regulamento vigente"). Nenhuma afirma fato sobre a compra. Com `attemptId` o caminho não muda.
2. **MÉDIA (anterior): modo regras, que é o padrão do produto, responde 5 de 12 perguntas de política.**
3. **MÉDIA (anterior): fonte imprecisa.** Várias respostas citam uma seção vizinha (resultado idêntico em `2bc544e`); a resposta geral mostra só o primeiro trecho.
4. **BAIXA:** com data numérica ("em 12/02/2026, qual valor exigia..."), o modelo costuma classificar como consulta de compra e responde sem evidência. A leitura de data e a busca funcionam.
5. **BAIXA:** o filtro por carteira corrige o 019; foi motivado por um caso dev e não conta como ganho de generalização.

## Para a execução
Código `f44dd4c` com os dados de `7c8f145` (casos, cenários, `validate_cases.py`). Registrar commit, hashes, modelo e carga da máquina; rodar uma vez.
