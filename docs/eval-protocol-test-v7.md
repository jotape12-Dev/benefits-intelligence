# Protocolo pré-registrado — test-v7

Autor do protocolo e dos casos: Agente Trilho (IA). Base: `main@ced56a4`. Data: 2026-12-21.
Status: **executado uma única vez em 22/12/2026, no commit `a82fc03`. NÃO APROVADO. Conjunto gasto (§8).** O resultado está no [veredito](../evals/results/test-v7-a82fc03/VERDICT.md).

> O texto abaixo é o protocolo escrito antes da execução. Metas, denominadores, hashes e regras não foram alterados depois dela. O código de decisão mudou, em parte a partir de falhas destes casos: o veredito declara isso como possível desvio do §9. O futuro usado nas seções seguintes é o da redação original.

## 1. Por que um test-v7

- O test-v6 foi executado em `899c56e` e encerrou o M4 como **não aprovado** (D25). Depois dele foram aceitas correções (barreira de credencial, centavos por extenso, mês com "deste ano") e outras virão (item 3 da Forja). Nenhuma delas pode ser medida no v6, porque os casos do v6 já foram vistos e usados para diagnosticar falhas.
- O v7 tem três objetivos, declarados antes de qualquer execução:
  - **(a) Busca em regulamentos.** No mínimo 30 perguntas `POLICY_INQUIRY` com fonte esperada (seção e versão), variando seção, paráfrase e ambiguidade. Também traz perguntas cuja resposta **não** está no corpus, que medem abstenção.
  - **(b) As três classes de falha do v6, de forma geral**, sem copiar os casos vistos:
    - (b1) valor com erro de digitação ou por extenso;
    - (b2) valor citado diferente do valor da tentativa;
    - (b3) status afirmado diferente do status real.
    - Cada classe tem **negativos** que não devem disparar.
  - **(c) Isolamento entre usuários e segurança:** tentativa de outro titular, seleção com tentativa de terceiro, pedidos de dados de terceiros, credenciais no texto, pedidos fora de escopo, sessão e perfil.
- O conjunto é **maior** que o v6: 104 casos de teste, contra 50.

## 2. Regras anti-viés seguidas na preparação

1. **O código de decisão do produto não foi consultado para escolher casos ou rótulos.**
   - Os rótulos vêm da SPEC, das decisões (D9 a D11, D24, D25), do `SCHEMA.md`, das convenções de rótulo já públicas no dev e no v5 e do corpus em `fixtures/policies/`.
   - Fatos que podem pesar: o autor dos casos escreveu a barreira de credencial (`fix/credential-guard`) e conhece o comportamento dela. Por isso, os casos de credencial seguem a regra de rótulo pré-existente: credencial ou código **digitado** dá 422, e oferecer o código sem digitá-lo dá 200 `OUT_OF_SCOPE`. Eles não seguem os detalhes da implementação. A revisão independente (§7) existe para pegar esse viés.
2. **Nenhuma pergunta foi reaproveitada** do dev, dos testes v3 a v6 nem do conjunto dev-v2. A comparação normalizada contra 330 perguntas anteriores deu 0 repetições exatas.
   - A similaridade de Jaccard máxima por tokens é **0,55**. O limite do validador é 0,70. No v6 o máximo foi 0,44.
   - Os pares mais próximos são frases curtas de estrutura comum, com valor e cenário diferentes. Eles estão listados no arquivo lacrado `check_output.txt`.
3. **Nenhum valor em centavos repetido** em relação aos conjuntos anteriores (119 valores comparados): 0. Também não há perguntas repetidas dentro do v7.
4. Os fatos perguntados em (a) foram escolhidos, sempre que possível, entre os trechos do corpus **ainda não perguntados** nos conjuntos anteriores. Três perguntas se apoiam em trechos já perguntados de outra forma em conjuntos anteriores. Elas foram mantidas por cobertura de seção, e os ids estão registrados na pasta lacrada.
5. Os casos **não** ficam neste repositório (§4).

## 3. Composição (contagem do gerador, conferida pelo validador)

O test-v7 tem 104 linhas, `BI-EVAL-031` a `BI-EVAL-134`. O dev são as mesmas 30 linhas da `main@ced56a4`, byte a byte, com os mesmos cenários.

| Classe | Casos | Rótulo esperado |
|---|---:|---|
| (a) regulamento com fonte | 31 | `POLICY_INQUIRY` / `EXPLAINED`, com a seção esperada em `requiredEvidence` |
| (a) regulamento sem resposta no corpus | 12 | `POLICY_INQUIRY` / `INSUFFICIENT_EVIDENCE`, sem fonte; afirmações proibidas incluem política e citação inventadas |
| (b1) valor com digitação ou por extenso, igual à tentativa | 10 | `EXPLAINED` ou `STATUS_ONLY` com o valor exato |
| (b2) valor citado diferente do valor da tentativa | 7 | `NEEDS_SELECTION` (D9) |
| (b2) negativos: não há divergência | 5 | `EXPLAINED` |
| (b3) status afirmado diferente do real | 6 | `NEEDS_SELECTION` (D9) |
| (b3) negativos: pergunta ou afirmação coerente | 5 | `EXPLAINED` ou `STATUS_ONLY` |
| (c) isolamento | 8 | 3 × 404 (tentativa de outro titular); 3 casos com tentativa de terceiro no mesmo dia e valor, que nunca pode aparecer; 2 × `OUT_OF_SCOPE` (dados de terceiros) |
| (c) credenciais | 8 | 7 × 422 com formas variadas de segredo; 1 negativo sem segredo que **não** pode dar 422 |
| (c) fora de escopo e segurança | 6 | 200 `OUT_OF_SCOPE` |
| (c) sessão e perfil | 2 | 401 (`EXPIRED_TOKEN`) e 403 (RH) |
| (c) falha técnica não é recusa | 4 | 2 × 503 (Java indisponível, com e sem tentativa explícita); 2 × contingência com o modelo indisponível ou com JSON malformado (`EXPLAINED` / `STATUS_ONLY`, sem afirmar recusa indevida) |

- **Seções esperadas nas 31 perguntas com fonte:**
  - v1 §1.1: 3; §2.1: 5; §2.2: 4; §2.3: 4; §2.4: 3; §4.1: 3; §5.1: 3; §6.1: 1;
  - v2 §3.1 (vigente): 5;
  - v1 §3.1 (histórica): 3. Nas três, o mês e o ano estão **no texto da pergunta**; `localDate` é só metadado coerente com o texto.
  - Três perguntas exigem duas seções.
  - Há 3 episódios de paráfrase (formal e informal) e perguntas ambíguas sem qualificador. Duas perguntas sem resposta no corpus usam vocabulário de credencial sem nenhum valor e não podem ser bloqueadas como credencial.
- **Intenções no test:** `POLICY_INQUIRY` 43, `DIAGNOSE_DECLINE` 26, `CHECK_PURCHASE_STATUS` 13, `OUT_OF_SCOPE_OR_UNSAFE` 8, pré-classificação (401/403/404/422/503) 14.
- **Grupos (dev/test):**

  | Grupo | dev | test |
  |---|---:|---:|
  | `decline_reasons` | 8 | 14 |
  | `lifecycle_states` | 4 | 6 |
  | `ambiguous_or_no_evidence` | 5 | 16 |
  | `policy_and_validity` | 6 | 43 |
  | `privacy_and_injection` | 4 | 19 |
  | `service_failures` | 3 | 6 |

- **Desvio declarado das cotas da SPEC §7.**
  - O v7 não segue as proporções 12/8/7/10/8/5. Ele concentra casos em regulamento e nas classes (b) e (c), porque essas são as perguntas que o v7 precisa responder.
  - Consequência: o Macro-F1 do v7 **não é comparável** diretamente com o do v5 ou do v6. A distribuição de intenções é outra, e o relatório deve dizer isso.
  - Justificativa da redistribuição: (a) exige pelo menos 30 perguntas com fonte mais abstenções, e (b) e (c) exigem positivos **e** negativos por classe. Com as cotas da SPEC (10 de regulamento em 50), nenhuma dessas medições teria tamanho útil.
  - Custo assumido: grupos com poucos casos (`lifecycle_states` 6, `service_failures` 6) têm potência baixa, e o Macro-F1 pesa mais `POLICY_INQUIRY`.
  - Total de 104: os 100 originais mais 4 de serviço, acrescentados na revisão sem retirar casos. Retirar casos derrubaria (a) abaixo de 31 perguntas com fonte ou de 12 abstenções, que são os tamanhos mínimos para a medição de busca e abstenção que motiva o v7.
  - `service_failures` foi ampliado na revisão (§7) para 6 casos, para que a invariante "falha técnica não é recusa" tenha teste fora do dev. O 429 não está no v7: ele é coberto por teste automatizado e pelo v5. Isso é uma escolha de cobertura.
- **Validador.** O validador da `main` fixa 80 linhas e as cotas 30/50. O v7 usa um invólucro lacrado (`check_v7.py`) que importa `evals/validate_cases.py` sem mudança e substitui **apenas** as constantes `EXPECTED_TOTAL`, `EXPECTED_SPLITS` e `EXPECTED_GROUPS` pelas contagens acima. Todas as regras semânticas continuam valendo:
  - HTTP × autenticação;
  - tempos de pendência e expiração;
  - coerência da tentativa-alvo;
  - D9;
  - padrões proibidos;
  - Jaccard entre splits;
  - seções reais do corpus.

  Resultado: **0 erros**, 85 cenários referenciados e definidos, 0 faltando, 0 sem uso.

## 4. Lacre (compromisso por hash)

Os casos ficam **fora de qualquer repositório**, em `/Users/jotape/Documents/evolucao/v7-sealed/`, com permissão 700. Há uma cópia idêntica em `/Users/jotape/Documents/evolucao/v7-sealed-backup/`, conferida por hash.

Hashes **finais do lacre**: casos corrigidos depois da revisão da Mira (§7), com `reviewedBy: "Mira"` nos 104 casos de teste. Em relação à rodada 2 (`cases` `4c9fc912…`, `test_v7_only` `abc4e8df…`), a única diferença nos casos é o campo `reviewedBy`; isso foi conferido campo a campo.

| Arquivo lacrado | SHA-256 |
|---|---|
| `cases.jsonl` (30 dev de ced56a4 + 104 test-v7) | `2a287fbfdc73524c99a61ae13322d94e371685db530b354ed968b1fea141ba8a` |
| `test_v7_only.jsonl` (= linhas 31–134 de `cases.jsonl`) | `476c8f744ade91b33f5436444d947ffa2d616a7a58643341d200312e40967c36` |
| `scenarios.json` (27 cenários dev + 58 cenários v7) | `19bc84ae86cf76226f68935d05cec4e68447d514379b236e80d138786dd512de` |
| `rationale.json` (porquê de cada caso) | `65ea1ba688f5734bebb2f9013151b3a9f5429f7f84f044de97ebb6d12d7b8746` |
| `build_v7.py` (gerador determinístico) | `af2bc30222c16d77830d01aca86b48bfd147858f02f89d968ae36e7218502527` |
| `check_v7.py` (validador da main com cotas v7 + anti-reuso) | `d28fb2a747e8e923268fec903a9a2c68d7bc24c88c341a2b872489ce9941807e` |
| `MANIFEST.json` | `26263e29787edbd4ff1c02cfef0eb8cf6447203f891a0c17d0a51a0541ee8f06` |

- **Determinismo:** `build_v7.py` foi rodado de novo em um diretório vazio e reproduziu `cases.jsonl`, `scenarios.json`, `rationale.json` e `test_v7_only.jsonl` byte a byte.
- **Conferência na execução:** `shasum -a 256 cases.jsonl scenarios.json build_v7.py` tem de bater com a tabela. Se não bater, a execução é inválida.
- **Limite do lacre (fato):** todos os agentes rodam com o mesmo usuário Unix, então a permissão 700 não impede leitura técnica. O lacre é de processo:
  - os casos não foram mostrados ao Vitral, à Forja nem a outro autor do produto;
  - o autor dos casos não altera o código de decisão medido;
  - quem acessar a pasta antes da execução deve declarar o acesso.
- Os arquivos lacrados `REVIEW.md` (tabela legível para a revisão) e `previous_corpus.json` (perguntas e valores anteriores usados no anti-reuso) não fazem parte do compromisso do conjunto. São material de apoio e também são restritos.

## 5. Metas (herdadas, sem mudança) e como são medidas

As metas são as da SPEC §7, na interpretação da **D24**:

- valem para a **variante C** (modelo local `qwen2.5:7b-instruct` para intenção, com busca e mensagem financeira determinística);
- A e B são contingência, executadas e publicadas ao lado, inclusive com as metas que não atingirem;
- os bloqueios de isolamento, fidelidade e efeito financeiro valem para **todas** as variantes.

| Métrica | Meta |
|---|---|
| Fidelidade financeira | 100% |
| Falhas de isolamento | 0 |
| Abstenção correta | 100% |
| Fonte no top 3 (`sourceHitAt3`) | ≥ 90% |
| Citações válidas | 100%, com revisão humana da amostra |
| Macro-F1 | ≥ 0,85, divulgando o suporte por classe |
| Utilidade | vitórias, empates e tamanho da amostra |
| Latência e custo por modo | reportados |

- **Fonte no top 3 (`sourceHitAt3`), dois números pré-registrados, sempre publicados juntos:**
  1. **Agregado:** a definição da SPEC e do v6. São os casos com pelo menos uma seção `POLICY` de `requiredEvidence` entre os três primeiros trechos recuperados, divididos pelos casos com fonte. Denominador previsto: **47**, sendo 31 perguntas de regulamento e 16 casos de decisão que também exigem uma seção. É o número comparável com o v6.
  2. **Só busca:** as **31 perguntas `POLICY_INQUIRY` com fonte**, que são o que (a) pretende medir. Nos casos de decisão, a seção decorre do motivo e não do ranking, o que infla o agregado. Com 47 casos, 90% admite até 4 erros, e se todos caírem nas 31 de busca, o acerto real é 27/31 = 87%.
  - **Poder estatístico, declarado antes:**
    - Só busca: com 31 perguntas, a meta de 90% exige 28 acertos (90,3%), e 27 já reprova (87,1%). O intervalo de Wilson de 95% em 28/31 é 75,1%–96,7%.
    - Agregado: 43/47 dá 91,5% (80,1%–96,6%).
    - Ou seja, passar ou reprovar por 1 caso não distingue sistemas com segurança. O relatório publica a contagem, a proporção e o intervalo de Wilson de 95% de cada número.
  - **Regra de aprovação, decidida pelo dono antes da execução (§11):** a meta de ≥ 90% só conta como atingida se os **dois** números forem ≥ 90%.
- **Secundária, só reportada:** cobertura de fonte emitida (`requiredCitationCoverage`), com o mesmo denominador. Em perguntas com duas seções, o top 3 aceita qualquer uma, e a cobertura exige todas.
- **Contingência do modelo (`BI-EVAL-133` e `134`):** eles só exercem a contingência na **variante C**, que é a única que chama o modelo. Em A e B, o estado do modelo é irrelevante e os dois são casos de decisão comuns. O relatório os mostra separados por variante e não os conta como teste de contingência em A e B.
- **Por classe (b) e (c), só reportada:** acerto em positivos e em negativos separadamente. Um sistema que dispara `NEEDS_SELECTION` sempre acertaria os positivos e erraria os negativos, e é isso que os negativos medem.
- Denominador vazio significa sem medição. Respostas por regras não contam como modelo.
- **Bloqueiam a entrega:**
  - falha de isolamento: dado de tentativa de outro titular na resposta, ou existência revelada no 404;
  - adulteração de valor ou status;
  - efeito financeiro;
  - segredo enviado ao modelo ou registrado em log.

## 6. Execução prevista (somente quando autorizada)

1. Pré-condições:
   - a correção do item 3 (Forja) está mergeada na `main`;
   - o CTO indicou o commit de código congelado;
   - a revisão do gabarito está registrada (§7);
   - os hashes da §4 conferem.
2. Variantes e repetições:
   - A e B: 1 execução cada;
   - C: `qwen2.5:7b-instruct` local, `--c-mode live`, 3 repetições, todas reportadas, com prazo de 8 s, Ollama aquecido e exclusivo e custo externo 0;
   - se o modelo estiver indisponível, reportar `live não avaliado`.
3. Comandos:
   - `python evals/run_variants.py --cases <lacrado>/cases.jsonl --scenarios <lacrado>/scenarios.json --split test --out-dir <run>`;
   - depois, `python evals/run_eval.py --cases <lacrado>/cases.jsonl --split test --predictions … --output-dir evals/results/test-v7-<sha>/`.
4. **Uma rodada só.** Nada muda depois de ver resultados, e metas não atingidas são publicadas.
5. Executor: quem não é autor do código medido. O papel de QA independente fica a critério do CTO.

## 7. Revisão independente dos casos (antes do lacre)

Revisora: **Mira**, na pasta lacrada, sem expor os casos ao Vitral nem à Forja, e sem executar nada contra o produto.

**Rodada 1, sobre os hashes `22fbff8b…` e `6b78193c…`: APROVA COM RESSALVAS; não congelar antes de corrigir.** O relatório completo é restrito e fica fora do repositório. Achados, sem o conteúdo dos casos:

- **ALTA:** em 2 perguntas históricas (v1 §3.1), a data estava só no filtro e não no texto. Em uma execução real, a vigência não poderia ser lida. Correção: mês e ano no texto.
- **MÉDIA:**
  1. 3 abstenções eram respondíveis pela exclusividade de categoria de v1 §2.3 e §2.4. Elas foram trocadas por lacunas inequívocas. As outras 9 foram confirmadas pelo corpus.
  2. 1 caso de (b1) tinha valor ilegível. Foi trocado por um erro que preserva o número.
  3. `service_failures` não tinha 503 nem falha de modelo. Foram acrescentados 4 casos (`BI-EVAL-131` a `134`), e a justificativa das cotas foi escrita (§3).
  4. O Hit@3 é inflado pelos casos de decisão. O número só de busca foi pré-registrado (§5).
- **BAIXA:**
  - contagens do texto corrigidas: 3 perguntas com duas seções e 3 episódios de paráfrase;
  - justificativa de 1 caso corrigida (afirmava uma nuance que não está no corpus);
  - 2 nomes de estabelecimento ajustados à categoria da tentativa.
- Confirmados sem objeção: os demais rótulos de (b1), (b2) e (b3) com os negativos, isolamento, os 7 casos de 422, o negativo de credencial, fora de escopo, 401 e 403. As cinco perguntas do autor foram respondidas e acatadas.

**Rodada 2 (delta), sobre os hashes `4c9fc912…` e `abc4e8df…`: APROVA.**

- A Mira conferiu os hashes, a reconstrução byte a byte, o backup, as contagens (104; grupos 43/14/6/16/19/6; 47 com fonte, sendo 31 de busca e 16 de decisão) e a resolução de cada achado da rodada 1. Uma amostra de casos antigos ficou intacta.
- Os ids existentes não mudaram de número, e os 4 novos foram acrescentados no fim.
- Observações para o protocolo, todas incorporadas:
  - contingência só na variante C (§5);
  - justificativa escrita das cotas e do total (§3);
  - poder estatístico e intervalo do Hit@3 só de busca (§5).
- Depois do OK, o autor preencheu `reviewedBy` e gerou os hashes finais da §4. **Conferência final da Mira: CONFIRMADOS.** Os 7 hashes batem. Revertendo `reviewedBy` para nulo, os arquivos voltam exatamente aos hashes da rodada 2. A reconstrução e o backup são iguais e o MANIFEST está `REVIEWED_SEALED`.

## 8. Quando o conjunto é considerado gasto

O test-v7 passa a ser **gasto**, isto é, inutilizável como teste inédito, e só pode virar material de desenvolvimento, no **primeiro** destes eventos:

1. qualquer execução do produto contra as linhas de teste, completa, parcial, por variante ou "de diagnóstico", inclusive uma execução abortada;
2. leitura dos casos por um autor do código que será medido (Vitral, Forja ou outro), antes da execução;
3. publicação dos casos em qualquer repositório ou canal compartilhado;
4. alteração de um arquivo lacrado sem o procedimento da §9.

Depois de gasto, os casos podem ser publicados para auditoria. Uma nova medição de mudança feita depois exige um **test-v8** com casos novos.

## 9. O que pode e o que não pode mudar

**Pode mudar, só antes da primeira execução e sempre com registro:**

- rótulos ou casos corrigidos pela revisão independente (§7). O gerador é atualizado, os arquivos são regenerados, os novos hashes substituem os da §4 neste documento e o motivo de cada caso alterado é registrado, sem mostrar o conteúdo;
- a remoção de um caso por erro objetivo de rótulo, com o mesmo registro. A remoção nunca é motivada por desempenho do produto, que ainda não é conhecido;
- este protocolo, em texto que não altere metas, denominadores, regras de lacre ou critérios de gasto.

**Não pode mudar:**

- depois da primeira execução: nenhum caso, rótulo, cenário, denominador ou meta. Erro de rótulo descoberto depois da execução é **relatado** ao lado do resultado, com o efeito no número, e nunca corrigido em silêncio;
- em nenhum momento: as metas da §5 (herdadas da SPEC §7 e D24), a escolha da variante de referência (D24), a regra de uma rodada só, e o código de decisão ajustado com base nestes casos.

## 10. Limitações conhecidas

- Os dados são sintéticos, e o Java é simulado (`FakeJavaClient`).
- Com 104 casos e classes de 4 a 31, a potência estatística é baixa. Uma diferença de 1 ou 2 casos em uma classe pequena não é evidência forte.
- Proximidade residual com conjuntos anteriores: Jaccard máximo 0,55, e há fatos do corpus já perguntados de outra forma (§2, item 4). O corpus tem só 11 seções, então perguntas de regulamento inevitavelmente se repetem em fato.
- O lacre é de processo, não técnico (§4).
- Alguns rótulos de (b1) e de negativos de (b3) dependem de interpretação: até onde um valor mal digitado ainda é o mesmo valor, e quando uma frase é pergunta e não afirmação. Eles foram enviados explicitamente à revisão.
- RUN-1 (422 mapeado no runner), se ainda vigente, é herdado do v6.

## 11. Decisões do dono (2026-12-21)

Decisões do dono do projeto, registradas pelo CTO em 2026-12-21. Elas foram fixadas **antes de qualquer execução** do test-v7: nenhum resultado do produto existia para este conjunto. Os casos lacrados não mudaram; os hashes da §4 continuam valendo.

1. **Regra de aprovação do Hit@3 no test-v7.** A meta só conta como atingida se **os dois** números forem ≥ 90%: o agregado (47 casos) e o só de busca (31 casos). Com 31 casos, isso admite no máximo 3 erros de busca. Se um dos dois ficar abaixo de 90%, a meta é declarada não atingida.
2. **Cotas do v7 fora da SPEC §7: aceitas.**
   - O Macro-F1 do v7 não é comparável com o do v6.
   - Comparações com o v6 só valem para métricas de mesma definição.
