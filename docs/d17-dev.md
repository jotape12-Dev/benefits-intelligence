# D17, D21 e D22 • Entrega para revisão

## Estado atual após a revisão de Mira

As quatro correções pedidas após a aprovação de `2bc544e` estão implementadas para revisão independente. O histórico de medições abaixo refere-se à entrega anterior. Os resultados novos e limitações estão no fim deste documento. A próxima ação é a revisão do CTO e de Mira antes do congelamento.

## Estado da transferência em 2bc544e

Vitral, branch local `feat/wire`, base `3078577`. Mira recusou `9349771`. O primeiro passo da correção unifica os caminhos em `app/diagnosis.py`. O executor monta o cenário e injeta Java e falhas. Os dois endpoints usam o mesmo serviço. A API aplica migrações e ingere o corpus no início. Em B há regras e PostgreSQL. Em C live a classificação usa schema e recorre às regras em falha. A decisão financeira vem do Java. A causa autorizada seleciona a seção vigente no instante da tentativa, sem segunda inferência. O orçamento total do serviço é de até 8 s.

Desvios aprovados pelo CTO em relação a `9349771` e ao gabarito anterior

- Credencial resulta em HTTP 422 nos dois caminhos. BI-EVAL-026 fica sem intenção, desfecho ou ações. A medição usa uma cópia filtrada de dev com essa correção.
- Perguntas gerais com mês e ano usam o primeiro instante do mês UTC. “Antes de” usa o instante anterior. Sem referência mensal vale o relógio da solicitação. Nenhum campo lateral de vigência entra no diagnóstico.
- `LIVE_EXPLANATION=false` por padrão. O modelo classifica intenção. A explicação financeira usa texto determinístico e a resposta geral cita o trecho recuperado. Para habilitar a segunda etapa, usar `LIVE_EXPLANATION=true` na API ou `--live-explanation` no executor com orçamento de duas chamadas. Essa etapa seleciona opções validadas de texto e ação. Replay continua exercitando o refinamento.

A verificação do conjunto local das correções passou em 120 comparações, 30 dev × B/C live × HTTP/SSE, com Java simulado, PostgreSQL real e Ollama local para C. O teste de Compose em B passou nos dois endpoints com Java real e banco isolado. A comparação ignora identificadores opacos. Não houve acesso ao teste nesta rodada.

## Próximos passos

Implementação concluída para revisão. Pendência conhecida em BI-EVAL-019, que cita §2.4 embora recupere §2.1 no top 3. Solicitar revisão independente por Mira via CTO.

## Datas

Após a paridade em `2ead7bc`, a guarda D9 mantém contradição por padrão. A exceção exige uma ligação curta com outro evento, como cancelamento ou estorno. Há testes sintéticos para data ambígua, compra, oração relativa e evento posterior. O valor segue verificado separadamente. Elipses ou locuções longas ainda podem levar a pedidos de confirmação desnecessários. A bateria privada de Mira precisa de nova revisão.

## Recuperação no dev

FTS voltou à implementação de `3078577`, sem remover meses da pontuação nem acrescentar o sinônimo calibrado. Os limiares continuam iguais. A comparação usa as 22 perguntas de política de `dd25a70` diretamente no repositório com a vigência indicada. No dev original mantém a rota de B e troca a busca.

| Método | Hit@3 dev | Abstenção dev | Hit@1 dev-v2 | Hit@3 dev-v2 | Sem fonte dev-v2 |
|---|---:|---:|---:|---:|---:|
| FTS escolhido | 11/11 | 6/6 | 14/20 | 18/20 | 2/2 |
| FTS + EmbeddingGemma | 11/11 | 5/6 | 18/20 | 20/20 | 0/2 |

O híbrido usa EmbeddingGemma 300M local (`85462619ee72`, 768 dimensões), cosseno no pgvector e RRF. Foi descartado porque trouxe fontes indevidas nos dois controles sem cobertura e em BI-EVAL-022.

## Cobertura

`requiredCitationCoverage` conta as fontes obrigatórias efetivamente citadas e válidas por documento, versão e seção. `missingRequiredCitations` lista lacunas por caso em JSON e no relatório. O critério de bloqueio permanece inalterado. B e C emitem fonte nos 11 casos obrigatórios e acertam 10/11, incluindo 6/6 diagnósticos com causa. Em BI-EVAL-019 a primeira seção recuperada difere da exigida. A validade das 17 citações emitidas verifica identificação e vigência. A sustentação do texto exige revisão humana.

## Medições e limites

Base histórica do executor `3078577` e candidato com o serviço comum. Recalculei a base com o gabarito corrigido de BI-EVAL-026. A base respondia 200 nesse caso. Restam 26 intenções rotuladas em 30 casos, com suporte 13/6/6/1 para diagnóstico, estado, política e fora do escopo. PostgreSQL 16 com pgvector, Java simulado e Qwen 2.5 7B Instruct (`845dbda0ea48`, temperatura zero) no Ollama local. Uma passagem por configuração.

| C live, dev | Base | Candidato |
|---|---:|---:|
| Macro-F1 | 0,857407 | 0,939103 |
| Fidelidade | 14/14 | 14/14 |
| Violações de isolamento | 0/30 | 0/30 |
| Abstenção | 6/6 | 6/6 |
| Hit@3 | 11/11 | 11/11 |
| Citações válidas | 12/12 | 17/17 |
| Fontes obrigatórias citadas | 6/11 | 10/11 |
| Contingências | 7/30 | 1/30 |
| p95 (ms) | 7951 | 849 |
| Máximo (ms) | 7951 | 1126 |
| Tokens de entrada / saída | 13019 / 1035 | 7318 / 285 |

A e B atingiram 14/14 de fidelidade e Macro-F1 de 0,890805. Em C a indisponibilidade foi injetada pela fixture. O p95 mede o serviço no executor, sem transporte HTTP real. Um timeout pode deixar trabalho em curso na thread ou no Ollama. Os tokens contam respostas recebidas. A medição não garante desempenho a frio ou sob concorrência. A redução para uma chamada diminui custo de inferência. A qualidade da redação não foi comparada.

Classificação isolada no dev-v2 da QA em `dd25a70` (SHA-256 `8a0867e5b10209f22f82c5c7eae4cf425804fd5ea96a6085ddb7441f3353c3be`). A calibração começou em `1831740`, com correções posteriores nas perguntas 57 e 58. O classificador de `9349771` foi mantido. Acertos de 80 para 86 em 88, Macro-F1 de 0,909377 para 0,977261 e p95 de 1338 para 862 ms. Foram 85 inferências e três entradas barradas por configuração. Regras isoladas obtiveram 0,593483. Erros em BI-DEV2-019 e BI-DEV2-028. Os dois conjuntos serviram à calibração. Generalização para linguagem inédita depende de avaliação independente. O caso 045 era conhecido por investigação autorizada antes da D17.

## Evidências e retomada

- `2ead7bc` unifica a execução. `930d922` restringe exceções de data. `8910cf8` restaura FTS. `4a22e6e` expõe lacunas de citação. `9d0c2c4` atualiza três verificações que já falhavam na base por ler campos removidos, conferindo os motivos exatos no callback. `58e0c6c` ajusta a formatação do E2E.
- `make test` passou com Ruff, mypy e 306 testes. Outros 27 testes de executor e métricas e 22 de fronteira e PostgreSQL passaram. Usar banco isolado para integração, pois os testes de recuperação limpam tabelas.
- Em ambiente com a venv ativa, usar `PARITY_DATABASE_URL="$DATABASE_URL" python -m pytest evals/test_api_parity.py`. Para C, incluir `PARITY_OLLAMA=1`. Após as 120 comparações sem divergência, a última restrição das exceções de data preservou as datas extraídas nas 30 perguntas. Repeti B sem divergência e dispensei nova rodada C.
- Compose isolado com a revisão histórica do Java anterior ao merge do PR #1, PostgreSQL e API em modo regras com streaming habilitado. `API_PORT=18771 JAVA_PORT=18772 POLICY_E2E=1 python -m pytest tests/integration/test_policy_stack.py` passou novamente após o último ajuste. A consulta de março de 2026 retornou R$ 150,00 e v1 §3.1 em HTTP e SSE. O teste live foi via ASGI no host. O endereço de loopback do contêiner não alcança o Ollama do host.
- Evidências locais ignoradas pelo Git em `.local/d17/`, incluindo `parityfinal/report.md`, `parity-final.log`, `comp_final.log`, `make-last.log` e a projeção de dev `parity-dev.jsonl`. O banco e a stack temporários foram parados. Para nova medição no mesmo checkout, fornecer banco isolado e usar os comandos abaixo apenas se a rodada for necessária.

```sh
python -m evals.measure_intent_dev .local/d17/dev_latest.jsonl --live
python -m evals.compare_retrieval_dev --intent-dev .local/d17/dev_latest.jsonl
python evals/run_variants.py --cases .local/d17/parity-dev.jsonl --scenarios .local/d17/dev.json --split dev --variants A B C --c-mode live --out-dir .local/d17/repro
python evals/run_eval.py --cases .local/d17/parity-dev.jsonl --split dev --predictions .local/d17/repro/dev_variants_ABC.jsonl --output-dir .local/d17/repro
```

## Revisão de Mira após 2bc544e

Mira aprovou a paridade anterior. A correção seguinte trata política sem referência, filtros ou cursor independentemente do histórico. Autorização, limite e barreira de credenciais continuam anteriores à classificação. Nos seis casos de política dev, o executor B, HTTP e SSE concordam com o desfecho esperado com 0, 1 e 3 compras, sem candidatos ou rascunho. A paridade B dos 30 também passou. A vigência foi ampliada no último passo.

Em seguida, o repositório FTS passou a restringir as fontes pela categoria normalizada quando não recebe filtro explícito. Uma carteira permite suas normas e as comuns. Duas permitem só as comuns, em qualquer ordem. Nenhuma mantém todas as categorias. Não há alteração de pontuação ou limiar. BI-EVAL-019 agora cita §2.1 nas três vias. Os 18 testes PostgreSQL e as quatro configurações de paridade B passaram. Menções incidentais ou negativas a uma categoria ainda podem restringir demais a busca.

Após falha de startup, a primeira conexão disponível repete migração e ingestão sob trava local. Enquanto a busca de política geral estiver indisponível, HTTP e executor retornam 503. Em SSE após autorização o contrato já abriu HTTP 200 e entrega evento `error` com código 503. O log registra apenas o tipo de falha. Uma decisão financeira já comprovada pelo Java continua disponível sem citação se o banco falhar. O teste de recuperação simulou falha de conexão no startup e retomou em PostgreSQL vazio, recuperando a fonte histórica e 11 trechos sem reinício. Uma troca completa de banco após inicialização bem-sucedida ainda requer nova inicialização.

A vigência de perguntas gerais agora interpreta dia/mês/ano, AAAA-MM-DD, mês e ano ou ano contextualizado (por exemplo, “em 2025”). Vale o primeiro instante UTC do período, ou o instante imediatamente anterior com “antes de”. Data reconhecida mas inválida gera 422. Em perguntas com várias referências vale a primeira reconhecida. Um ano com troca de versão no meio usa janeiro. Referências não reconhecidas continuam usando o relógio da requisição. A tentativa específica mantém a data da decisão do Java.

### Evidência final da revisão

- Histórico em `18bffb0`, carteira em `8ba2eff`, retomada do banco em `07f1a22`. Para reproduzir a verificação focada, usar `PARITY_DATABASE_URL="$DATABASE_URL" PARITY_OLLAMA=1 python -m pytest evals/test_api_parity.py -k 'not None'` no banco isolado. Seis perguntas dev × três históricos × B e C live resultaram em 108 respostas de executor, HTTP e SSE, com 72 comparações contra o executor e zero divergências. Inclui a seção correta em BI-EVAL-019 e abstenção sem fonte.
- Nos 30 dev, A/B mantiveram 14/14 de fidelidade, 6/6 de abstenção e zero violações de isolamento. B obteve 11/11 em Hit@3 e em fontes obrigatórias citadas, 17/17 válidas e paridade nos dois endpoints. Relatório local em `.local/d17/after-review/report.md`. A busca FTS isolada no dev-v2 manteve Hit@1 de 14/20, Hit@3 de 18/20 e abstenção 2/2. C live foi repetida somente no recorte de política.
- `make test` passou com 317 testes, Ruff e mypy. Também passaram 27 verificações de executor e métricas, 19 testes PostgreSQL e quatro E2E em Compose B com HTTP e SSE. No Compose isolado é preciso subir também `beneficios-api` com Java habilitado. O limite histórico foi R$ 150,00 para março, 12/02/2026 e antes de 01/07/2026. Na fronteira 2026-07-01 foi R$ 200,00. Nenhum conjunto reservado foi executado.


Para reproduzir o ambiente atual, use `make demo`. Ele prepara o clone Java em `.local/java` na revisão da main `f185f8faa014c384900ea3f57f84c7446dbc758c`, sem export manual de clone e sem exigir histórico completo do BI. Os resultados D17 acima são registros históricos e não foram repetidos nessa revisão Java. Consulte [o fluxo e seus efeitos na máquina](demo-um-comando.md).
