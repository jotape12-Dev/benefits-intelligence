# Recuperação M4 para revisão

Recebimento em 16/12/2026. Vitral trabalha em `feat/vitral-m4-retrieval`, checkout `benefits-intelligence-vitral-m4`, base `ec3094d`. O objetivo autorizado é melhorar recuperação antes de nova prova independente. O v5 passou a desenvolvimento. Nenhum material do v6 foi lido. Estado final nesta entrega é pronto para revisão, sem aprovação própria do M4.

## Fatos e causas

O relatório histórico C marcou 21/25 fontes no top 3. As quatro perdas foram identificadas no conjunto agora de desenvolvimento.

- BI-EVAL-061 e 066 não chamavam o repositório porque a intenção registrada era fora do escopo. A primeira fonte recuperada diretamente já era a norma correta.
- BI-EVAL-063 e 064 mencionam duas carteiras. O filtro automático restringia a categoria a TODAS, excluindo de antemão as seções específicas 2.3 e 2.4. Esse filtro foi introduzido para impedir resposta sobre a carteira errada, mas também eliminava evidência relevante numa comparação.

A busca de perguntas gerais passa a consultar o corpus também quando o modelo classifica fora do escopo e as regras locais não detectam ação proibida. Referências explícitas, filtros, paginação, autorização, credenciais e decisões financeiras mantêm seus caminhos anteriores. A busca não muda a intenção nem autoriza uma resposta antes barrada. Uma experiência que promovia a intenção apenas por encontrar fonte foi descartada por reclassificar um pedido indevido.

Para perguntas que mencionam as duas carteiras, o repositório conserva no top 3 a melhor norma comum e a melhor de cada categoria elegível, quando disponíveis. A norma comum vem primeiro para evitar apresentar uma restrição exclusiva como regra das duas. Filtro explícito por categoria continua prevalecendo. Não há lista de perguntas, IDs de caso, seções fixadas nem mudança de limiar. A recuperação continua FTS com os filtros de vigência existentes, sem embeddings e sem inferência adicional.

## Medição de desenvolvimento

Reproduzi a intenção registrada de C1 do v5, com cliente sintético, no mesmo código de serviço da API e do executor. Não houve nova chamada live. O replay reproduziu exatamente as principais métricas históricas na base. Os tempos obtidos nesse replay não representam latência live.

| Métrica, 50 casos do antigo v5 | Base | Candidato |
|---|---:|---:|
| Fonte top 3 | 21/25 | 25/25 |
| Fidelidade financeira | 21/21 | 21/21 |
| Abstenção obrigatória | 9/9 | 9/9 |
| Violações de isolamento | 0 | 0 |
| Cobertura das fontes citadas | 20/25 | 20/25 |
| Macro-F1 | 0,859858 | 0,859858 |

O ganho do top 3 não equivale a mais respostas corretas. Duas perguntas continuam barradas pela classificação e as fontes específicas recuperadas nem sempre sustentam a primeira mensagem escolhida. B nos 80 casos antigos de desenvolvimento obteve 31/36 em recuperação, 35/35 de fidelidade e 15/15 de abstenção. O classificador por regras continua limitado. Nas 22 perguntas de política dev-v2, a recuperação isolada manteve Hit@1 14/20, Hit@3 18/20 e abstenção sem fonte 2/2.

## Verificações e reprodução

- `make test` passou com Ruff, mypy e 337 testes.
- `DATABASE_URL=... .venv/bin/python -m pytest tests/integration/test_retrieval_postgres.py` passou com 19 testes, em PostgreSQL 16/pgvector isolado. Esses testes limpam as tabelas.
- Testes sintéticos HTTP e SSE verificam que uma fonte recuperada não reverte uma classificação de segurança e que política permitida continua respondida. O teste PostgreSQL exige fonte comum primeiro e cobertura das duas categorias, preservando os filtros explícitos e a regressão de BI-EVAL-019.
- Para repetir a comparação, usar banco isolado, `mkdir -p .local`, definir `DATABASE_URL` e executar `PYTHONPATH=. .venv/bin/python docs/tools/replay_retrieval_development.py`. Os JSONs ficam em `.local/`. O script usa apenas os arquivos congelados nesta base e deve continuar identificado como replay de desenvolvimento.

## Hipóteses, limites e próximo passo

A diversidade por categoria deve ajudar comparações ainda inéditas. Isso depende de confirmação no v6, ao qual o autor não terá acesso. Pode deslocar outra fonte comum do top 3. Palavras de categoria em negações ou menções incidentais podem selecionar fontes menos úteis. O score de relevância permanece o score FTS original, e a ordem passa a considerar também a cobertura das categorias. A busca adicional em perguntas gerais pode aumentar latência e produzir 503 se o repositório falhar, conforme a política de indisponibilidade vigente.

Não medi live, concorrência ou nova stack Compose nesta rodada. Não alterei prompt, contratos, cenários ou gabaritos. Não proponho aprovar M4 pelo replay. Próximo passo é revisão independente da Mira, seguida da prova v6 pelo responsável, verificando também utilidade e sustentação da resposta. Sem bloqueio técnico local.
