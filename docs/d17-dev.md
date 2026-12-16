# D17, D21 e D22 • Entrega para revisão

## Estado da transferência

Vitral, branch local `feat/wire`, base `3078577`. Mira recusou `9349771`. O primeiro passo da correção unifica os caminhos em `app/diagnosis.py`. O executor monta o cenário e injeta Java e falhas. Os dois endpoints usam o mesmo serviço. A API aplica migrações e ingere o corpus no início. Em B há regras e PostgreSQL. Em C live a classificação usa schema e recorre às regras em falha. A decisão financeira vem do Java. A causa autorizada seleciona a seção vigente no instante da tentativa, sem segunda inferência. O orçamento total do serviço é de até 8 s.

Desvios aprovados pelo CTO em relação a `9349771` e ao gabarito anterior

- Credencial resulta em HTTP 422 nos dois caminhos. BI-EVAL-026 fica sem intenção, desfecho ou ações. A medição usa uma cópia filtrada de dev com essa correção.
- Perguntas gerais com mês e ano usam o primeiro instante do mês UTC. “Antes de” usa o instante anterior. Sem referência mensal vale o relógio da solicitação. Nenhum campo lateral de vigência entra no diagnóstico.
- `LIVE_EXPLANATION=false` por padrão. O modelo classifica intenção. A explicação financeira usa texto determinístico e a resposta geral cita o trecho recuperado. Para habilitar a segunda etapa, usar `LIVE_EXPLANATION=true` na API ou `--live-explanation` no executor com orçamento de duas chamadas. Essa etapa seleciona opções validadas de texto e ação. Replay continua exercitando o refinamento.

A verificação do conjunto local das correções passou em 120 comparações, 30 dev × B/C live × HTTP/SSE, com Java simulado, PostgreSQL real e Ollama local para C. O teste de Compose em B passou nos dois endpoints com Java real e banco isolado. A comparação ignora identificadores opacos. Não houve acesso ao teste nesta rodada.

## Próximos passos

Registrar os números finais. Pendência conhecida em BI-EVAL-019, que cita §2.4 embora recupere §2.1 no top 3. Solicitar revisão independente por Mira via CTO.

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
