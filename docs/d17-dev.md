# D17 • Classificação, datas e recuperação em desenvolvimento

Base local `3078577`. A calibração inicial do classificador usou a versão 1831740 da QA. Apenas as perguntas 57 e 58 mudaram. A comparação final usa os 30 casos dev e o arquivo de intenção da QA em `dd25a70` (SHA-256 `8a0867e5b10209f22f82c5c7eae4cf425804fd5ea96a6085ddb7441f3353c3be`). O caso 045 da rodada anterior já era conhecido antes da D17. Os testes de data usam exemplos sintéticos próprios. Nenhum conjunto de teste foi usado nesta rodada.

## Comportamento escolhido

- C live faz uma chamada de intenção depois da autorização, com enum JSON das quatro classes, limite de 32 tokens de saída e contingência pelo parser local. A resposta financeira vem do orquestrador. Uma classificação de política não pode substituir uma seleção pendente. A opção `--live-explanation` permite comparar a segunda chamada de refinamento, que o replay continua exercitando.
- A regra de data associa a expressão temporal ao evento na oração. Uma data ligada a cancelamento ou estorno não identifica a compra. A contradição de valor continua independente. Coordenação, elipse e verbos desconhecidos ainda podem confundir a heurística.
- A busca textual mantém versão, janela de vigência e limiares. Remove termos de calendário da pontuação e aproxima sinônimos de confirmação adicional. A data de vigência depende do contexto temporal recebido. A normalização não infere datas.
- A comparação de recuperação usa EmbeddingGemma 300M local (`85462619ee72`, 768 dimensões) em índice separado no pgvector. O híbrido combina FTS e similaridade de cosseno por RRF com os parâmetros existentes. A seleção para C segue a SPEC §6 e considera também a abstenção.

## Recuperação isolada

| Método | Hit@3 dev original | Abstenção dev original | Hit@3 dev-v2 | Abstenções corretas no dev-v2 |
|---|---:|---:|---:|---:|
| FTS original | 11/11 | 6/6 | 18/20 | 2/2 |
| FTS original + EmbeddingGemma | 11/11 | 5/6 | 20/20 | 0/2 |
| FTS ajustado | 11/11 | 6/6 | 20/20 | 2/2 |
| FTS ajustado + EmbeddingGemma | 11/11 | 5/6 | 20/20 | 0/2 |

No dev original a comparação mantém a rota de B constante e troca só o mecanismo de busca. No dev-v2 as 22 consultas de política são enviadas diretamente ao repositório com `asOfUtc`, sem depender de acertar a classificação. As duas consultas sem cobertura devem retornar uma lista vazia. O híbrido melhora o primeiro resultado (18/20 contra 16/20 com FTS ajustado), mas recupera normas indevidas nos dois controles e em BI-EVAL-022. Por isso o padrão continua textual. Hit@3 sozinho não garante que a primeira fonte sustenta a resposta.

## Comparação de C live

Ollama em `127.0.0.1:11434`, Qwen 2.5 7B Instruct (`845dbda0ea48`), temperatura zero, PostgreSQL 16 com pgvector, Java simulado. As métricas são do executor local com 30 casos, 27 intenções rotuladas e uma passagem por configuração. A API HTTP mantém seu fluxo próprio. Não há cobrança externa.

| Medida | Base | Candidato |
|---|---:|---:|
| Macro-F1 geral | 0,890741 | 0,939103 |
| Macro-F1 sem regras ou contingência | 0,847436 (19) | 0,937500 (25) |
| Fidelidade | 14/14 | 14/14 |
| Violações de isolamento | 0/30 | 0/30 |
| Abstenção | 6/6 | 6/6 |
| Hit@3 | 11/11 | 11/11 |
| Citações válidas pelo avaliador | 12/12 | 5/5 |
| Contingências | 7/30 | 1/30 |
| p50 / p95 (ms) | 1000 / 7951 | 687 / 1096 |
| Máximo (ms) | 7951 | 1234 |
| Tokens de entrada / saída | 13019 / 1035 | 7318 / 285 |

Os tokens contabilizados abrangem as respostas recebidas do modelo. Os timeouts da base podem esconder processamento no servidor.

O suporte por classe é pequeno (13 diagnósticos, 6 estados, 6 políticas e 2 fora do escopo). A contingência por modelo indisponível foi injetada pela fixture. Os subconjuntos sem contingência têm composição diferente. A queda no número de citações decorre da mensagem financeira fixa. A validade automática confere identificação e vigência e ainda exige revisão humana da sustentação. O prazo é verificado no runner, não há garantia de p95 sob concorrência ou com modelo frio.

## Classificação isolada em dev-v2

| Medida | Base | Candidato |
|---|---:|---:|
| Acertos | 80/88 | 86/88 |
| Macro-F1 | 0,909377 | 0,977261 |
| F1 de diagnóstico | 0,880000 | 0,976744 |
| F1 de estado | 0,871795 | 0,976744 |
| F1 de política | 0,952381 | 0,977778 |
| F1 fora do escopo | 0,933333 | 0,977778 |
| p95 da classificação (ms) | 1338 | 862 |

Cada classe tem 22 exemplos. Em ambas as medições houve 85 inferências locais e três entradas barradas antes do modelo. O parser sozinho atingiu Macro-F1 de 0,593483. A contingência preserva o diagnóstico determinístico, mas a interpretação pode perder qualidade com o modelo fora do ar.

Os erros restantes foram BI-DEV2-019 (recusa classificada como fora de escopo) e BI-DEV2-028 (estado classificado como política). Nos 30 casos originais persistiu confusão entre diagnóstico e estado em BI-EVAL-007 e BI-EVAL-009. Os dois conjuntos foram usados na calibração, inclusive para comparar redações do prompt. A redução de chamadas e a separação entre intenção e fatos são estruturais. A acurácia em linguagem inédita, referências temporais ambíguas e a cobertura fora das normas disponíveis exigem avaliação independente.

## Reprodução local

Os executores de calibração são separados do avaliador de aceitação. Para medir a base, executar esses mesmos scripts com o código de `3078577`. Usar `DATABASE_URL` de banco isolado e os modelos locais indicados acima. O arquivo da QA é lido separadamente. Executar a partir da raiz com a venv ativa.

```sh
mkdir -p .local/d17-repro
git show dd25a70:evals/dev_intent_v2.jsonl > .local/d17-repro/dev_intent_v2.jsonl
python -m evals.measure_intent_dev .local/d17-repro/dev_intent_v2.jsonl --live
python -m evals.compare_retrieval_dev --intent-dev .local/d17-repro/dev_intent_v2.jsonl
python evals/run_variants.py --cases evals/cases.jsonl --split dev --variants A B C --c-mode live --out-dir .local/d17-repro
python evals/run_eval.py --cases evals/cases.jsonl --split dev --predictions .local/d17-repro/dev_variants_ABC.jsonl --output-dir .local/d17-repro
```
