# Recuperação M4 após revisão de 5072ac7

Vitral, branch `feat/vitral-m4-wallet-retrieval`, base `ec3094d`. A decisão do CTO foi retirar integralmente `e2bcd0a` e manter apenas a cobertura das carteiras de `5072ac7`. Aplicada em `0e82757`. O serviço de diagnóstico e os testes de stream estão idênticos à base. O caminho adicional que poderia gerar 503 foi removido desta branch.

## Mudança mantida

Duas perdas do antigo v5 vinham do filtro automático TODAS quando a pergunta mencionava as duas carteiras. Ele excluía de antemão as seções específicas 2.3 e 2.4. A busca agora mantém a melhor norma comum e a melhor fonte elegível de cada categoria no top 3, quando disponíveis. A norma comum vem primeiro. Filtro explícito por categoria continua prevalecendo. Não há ajuste de limiar nem regras que enumerem perguntas, IDs ou seções.

## Resultado medido novamente

Replay de desenvolvimento com as intenções registradas de C1, executado após a retirada. Banco PostgreSQL 16/pgvector próprio, Java simulado, sem nova chamada live. O script reproduziu o resultado histórico na base antes da comparação. Nenhum material do v6 foi lido.

| Medida | Base | Candidato |
|---|---:|---:|
| C fonte top 3 | 21/25 | 23/25 (92%) |
| C cobertura de fonte emitida | 20/25 | 20/25 (80%) |
| C fidelidade | 21/21 | 21/21 |
| C abstenção obrigatória | 9/9 | 9/9 |
| C isolamento, violações | 0 | 0 |
| C Macro-F1 | 0,859858 | 0,859858 |
| B fonte top 3 nos 80 casos antigos | 30/36 | 31/36 |
| B cobertura emitida | 30/36 | 30/36 |

BI-EVAL-063 e 064 passam a ter a seção esperada recuperada. BI-EVAL-061 e 066 continuam sem busca por classificação fora do escopo. Comparação por caso, excluindo o timestamp de consulta gerado pelo Java simulado em `supportDraft.occurredAt`, confirmou nenhuma mudança em mensagem, resultado, estado, motivo, ação, citações, rascunho, candidatos ou intenção, tanto em B quanto em C. A melhora é de cobertura interna da recuperação. Não é evidência de melhora das respostas exibidas. O relatório de avaliação deve apresentar Hit@3 junto da cobertura efetivamente emitida, antes da prova v6.

## Verificações e reprodução

- `make test` passou com Ruff, mypy e 331 testes.
- `.venv/bin/python -m pytest tests/integration/test_retrieval_postgres.py` passou com 19 testes, usando `DATABASE_URL` de banco isolado. Esses testes limpam as tabelas.
- Para repetir o replay, criar `.local`, definir `DATABASE_URL` e executar `PYTHONPATH=. .venv/bin/python docs/tools/replay_retrieval_development.py`. O script usa somente os arquivos históricos desta base. Saídas locais em `.local/B-summary.json` e `.local/C-summary.json`. Logs desta repetição em `.local/make-wallet.log`, `.local/pg-wallet.log` e `.local/metrics-wallet.log`.

## Limites e próximo passo

Mira demonstrou deslocamento de outras normas comuns do top 3 em consultas adversariais. A diversidade por categoria pode piorar a recuperação quando a fonte esperada é outra norma comum. Também apontou a hipótese de resposta específica sem uma norma comum elegível. Essa hipótese não foi reproduzida nesta rodada. A seleção da primeira fonte e a utilidade da resposta continuam pendentes de melhoria independente.

O v5 é desenvolvimento. Nenhum resultado daqui aprova o M4 por si. Não medi live, latência, concorrência, Compose ou generalização nesta repetição. Não alterei prompt, contratos, cenários ou gabaritos. Próximo passo é revisão independente e prova pelo responsável, com as duas métricas de fonte visíveis. Checkout pronto para revisão, sem bloqueio técnico local, sem push ou merge.
