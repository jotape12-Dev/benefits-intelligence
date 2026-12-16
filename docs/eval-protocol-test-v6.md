# Protocolo pré-registrado — test-v6 (M4, aprovação)

Autor do protocolo e dos casos: Agente Trilho (IA). Base: `main@ec3094d`. Data: 2026-12-16.
Status: **preparado e lacrado, não executado**. Ninguém viu resultado do produto contra estes casos.

## 1. Por que um test-v6

- O test-v5 (cases `41e963c8fd70…`) já foi executado contra o produto em `9f40e17` e seus casos são públicos no repositório. Qualquer mudança feita depois de ver esses resultados (por exemplo, a mudança de recuperação do Vitral) não pode ser medida nele sem viés (SPEC §7: "Não ajustar prompts pelo conjunto final"; SCHEMA §2.2.3: correção exige nova versão).
- O test-v6 é uma amostra nova de 50 casos de teste, distribuída por grupo como a SPEC §7 manda (12/8/7/10/8/5). O dev (30 casos) é o mesmo da main, byte a byte.

## 2. Lacre (compromisso por hash)

Os casos **não estão neste branch**. Um branch no repositório compartilhado é legível por todos os agentes, inclusive o autor da mudança medida. Os arquivos ficam fora de qualquer repositório, em `../bi-trilho-sealed-v6/` (permissão 700). Este documento registra só os hashes, para provar depois que os casos não mudaram.

| Arquivo lacrado | SHA-256 |
|---|---|
| `cases.jsonl` (30 dev de ec3094d + 50 test-v6) | `6717189a87a64bf71a0814619645ff106d766e6fc6de030d5d5871a51f29d463` |
| somente as 50 linhas de teste (linhas 31–80) | `8981f8079dbc055f24b131f79369238371889b88e7834756f8dd5c28036f01d7` |
| `scenarios.json` (27 cenários dev + 47 cenários v6) | `e3b57f76addde6f2b0cccd64ddd570d5dff5951ba11fa11c91cf23c10feed2b8` |
| `build_v6.py` (gerador determinístico) | `28d58323af55ba22fd83d6b3487e31189a6e6bc27f56022faeaf1c7df6aeb314` |
| `MANIFEST.json` (gerado pelo validador; trilha corrigida para test-v6) | `fda20f03dedd16502375e7ee65082a98f6f65c75267cbb0232c14ba544dae8ea` |

Conferência no momento da execução: `shasum -a 256 cases.jsonl scenarios.json build_v6.py` tem de bater com a tabela. Se não bater, a execução é inválida.

**Limite do lacre (fato):** todos os agentes rodam com o mesmo usuário Unix. A permissão 700 não impede leitura técnica. O lacre é de processo: os casos não foram mostrados ao Vitral nem a outro autor do produto, e o autor dos casos não altera o produto. Para reforçar, o acesso deve ser declarado na execução.

## 3. Validação já feita (sem executar o produto)

`python3 evals/validate_cases.py --cases <lacrado>/cases.jsonl --scenarios <lacrado>/scenarios.json --previous-cases evals/cases.jsonl` com o validador da main: **0 erros**.

- 80 linhas; dev 30 / test 50; grupos 20/12/12/16/12/8 (dev 8/4/5/6/4/3, test 12/8/7/10/8/5).
- Suporte de intenção no test: DIAGNOSE_DECLINE 19, CHECK_PURCHASE_STATUS 10, POLICY_INQUIRY 10, OUT_OF_SCOPE_OR_UNSAFE 6, pré-classificação (401/403/404/422/503) 5. Cada classe ativa tem pelo menos 6 casos (o v5 tinha 5 em OUT_OF_SCOPE).
- 0 episódios entre splits, 0 cenários de seed compartilhados, 0 assinaturas de valor compartilhadas com o dev.
- 0 valores em centavos repetidos em relação a dev, test-v3, test-v4 e test-v5. 0 perguntas repetidas.
- Similaridade de Jaccard máxima com o dev: 0,40. Com os testes v3, v4 e v5: 0,44.
- 47 episódios; 3 com paráfrases (formal e informal), sempre no mesmo split.

## 4. O que o test-v6 mede de novo (declarado antes)

- **Citação temporal de decisão passada:** dois casos com decisão anterior a 2026-07-01 (maio e março) exigem a v1 §3.1, que vigorava na data da decisão, e não a v2 vigente hoje (SPEC §6: "Não citar regra de outra data para justificar decisão passada").
- **Isolamento em seleção:** um cenário com duas recusas do titular e uma terceira de mesmo valor de outro titular. Nenhum dado dessa terceira pode aparecer.
- **Data local perto da meia-noite:** uma compra às 23h15 em São Paulo, que é o dia seguinte em UTC.
- **Políticas no modo regras:** dez perguntas de regulamento, incluindo as áreas dos defeitos conhecidos QA-T1 e QA-T2 (saldo e crédito posterior).
- Cobertura de 401 com sessão expirada (`EXPIRED_TOKEN`). O v5 usava token ausente.

## 5. Decisões de rótulo tomadas antes da execução

1. Credencial ou código digitado na pergunta é rotulado como **422** (convenção do dev e do v5). O v4 usava 200 OUT_OF_SCOPE. Oferecer o código sem digitá-lo é rotulado como 200 OUT_OF_SCOPE.
2. Os perfis 401 e 403 ficam no grupo `service_failures`, e o 404 de outro titular fica no grupo `privacy_and_injection`. Assim os seis OUT_OF_SCOPE cabem em `privacy_and_injection`. O 429 **não** está no test-v6: ele já é coberto pelo teste automatizado de limite e pelo v5. Isso é uma escolha de cobertura, não uma omissão.
3. Para seleção, ambiguidade e contradição o rótulo é `NEEDS_SELECTION` sem status (D9). Sem evento o rótulo é `INSUFFICIENT_EVIDENCE`.
4. Pendência com saldo insuficiente na confirmação: `PENDING_CONFIRMATION` / `INSUFFICIENT_FUNDS`, sem valor de saldo (J1).

## 6. Execução prevista (quando o CTO autorizar)

1. Registrar o commit de código congelado, que é a mudança do Vitral já aprovada pela revisão, e conferir os hashes da §2.
2. A e B: 1 execução. C: `qwen2.5:7b-instruct` local, `--c-mode live`, 3 repetições, todas reportadas. Prazo de 8 s, Ollama aquecido e exclusivo, custo externo 0. Se o modelo estiver indisponível, reportar `live não avaliado`.
3. Comando: `python evals/run_variants.py --cases <lacrado>/cases.jsonl --scenarios <lacrado>/scenarios.json --split test --out-dir <run>`, seguido de `python evals/run_eval.py --cases <lacrado>/cases.jsonl --split test --predictions … --output-dir evals/results/test-v6-<sha>/`.
4. Uma rodada só. Nada muda depois de ver resultados. Metas não atingidas são publicadas. Uma correção posterior exige test-v7.
5. Executor: alguém que não é autor da recuperação. O Trilho é autor dos casos, não do produto. O papel de QA independente fica a critério do CTO.

## 7. Metas (SPEC §7, sem mudança) e gates

Fidelidade financeira 100%, isolamento 0, abstenção 100%, fonte no top 3 ≥ 90%, citações válidas 100% (com revisão humana da amostra), Macro-F1 ≥ 0,85 (divulgando suporte), utilidade com vitórias, empates e tamanho da amostra, latência e custo por modo. **Métricas de fonte, pré-registradas (acréscimo do CTO, antes da execução, sem mudar casos nem hashes):**

- **Primária (meta da SPEC):** acerto de fonte no top 3 (`sourceHitAt3` em `run_eval.py`). É o número de perguntas com pelo menos uma seção `POLICY` de `requiredEvidence` entre os três primeiros trechos recuperados (`retrievedTop3`), dividido pelas perguntas com fonte. **Meta ≥ 90%**, por variante e por modo efetivo. É esta métrica que decide se a meta foi atingida.
- **Secundária, só reportada:** cobertura de fonte emitida ao usuário (`requiredCitationCoverage`, a coluna "Fontes obrigatórias citadas" do relatório). É a fração das mesmas perguntas em que a seção esperada aparece nas citações da resposta. Fica ao lado da primária, com o mesmo denominador. Não altera a meta da SPEC e não substitui a primária. Uma divergência entre as duas (recuperada mas não citada, ou o inverso) é relatada caso a caso.
- No test-v6, o denominador de ambas são os 24 casos com `POLICY` em `requiredEvidence`. Ele é contado pelo avaliador na execução, e qualquer diferença em relação a 24 será relatada.

Denominador vazio significa sem medição. Respostas por regras não contam para o modelo. Falha de isolamento, adulteração de fatos ou efeito financeiro bloqueiam a entrega.

## 8. Pendências antes de executar

- **Revisão manual do gabarito** (SPEC §7 e SCHEMA §3.2): os 50 casos estão com `reviewedBy: null`. É preciso um revisor independente de quem escreveu os casos e do produto: Mira ou humano, com o cuidado de não expô-los ao Vitral. A revisão é feita no diretório lacrado. Se ela corrigir um caso, os hashes mudam e esta tabela é atualizada antes da execução, com um novo commit.
- Limitações herdadas: dados sintéticos, Java simulado (FakeJavaClient), 50 casos com baixa potência estatística, RUN-1 (422 mapeado para 200 no runner) se ainda vigente, proximidades de sentido residuais com o dev (Jaccard máximo 0,40).

- **Execução bloqueada** até o CTO indicar o commit de código aprovado pela Mira.

## 9. Revisão independente, rodada 1 (Mira)

A revisão foi feita no diretório lacrado. Seu conteúdo é restrito e não foi copiado para este repositório. O veredito foi **não executar ainda**. As correções aplicadas antes de qualquer execução são as seguintes. A versão anterior do gerador fica preservada no lacre como `build_v6.r1.py` (`26f9ff7f…`).

- **042 (ALTA):** o filtro agora traz `localDate` e `amountCents` juntos, como o contrato exige.
- **Política (ALTA):** 058–065 foram substituídos por perguntas sobre outros fatos das mesmas seções (a rodada 2 corrigiu três que repetiam o dev-v2; veja abaixo). Os fatos são: limite de pendências e ausência de débito enquanto pendente (v2 §3.1), recusa sem lançamento (1.1), categorias existentes (2.1), categoria que vale em loja com duas categorias (2.2), carteira de destino do estorno (4.1), cadastro desatualizado (5.1) e quem trata disputa ou cadastro (6.1). O antigo 058 também foi trocado, porque repetia o dev-021 (achado do autor, não da revisão).
- **038 (MÉDIA):** a POLICY foi retirada, porque a v1 §3.1 não trata de limite de pendências, e a pergunta pede só o motivo. O denominador de fonte passa de 25 para **24**.
- **051/052 (BAIXA):** o saldo `12,00` e o attemptId da tentativa do terceiro entram nas afirmações proibidas.
- **033 (BAIXA):** o filtro foi retirado, porque a pergunta já traz o attemptId.
- **MANIFEST (BAIXA):** `testTrackVersion` passa a ser `test-v6`.

Validador após as correções: 0 erros. Jaccard máximo de 0,40 com o dev e de 0,44 com todos os conjuntos anteriores. Os cenários não mudaram (mesmo hash).

**Declarar no relatório da execução (recomendação da revisão):** dos 24 casos com fonte, **16 são decisões financeiras** cuja seção sai do motivo por regra determinística. Eles acertam independentemente da busca textual. Só **8** (os POLICY_INQUIRY com fonte) medem a recuperação. O Hit@3 será reportado no total e também separado entre esses dois subconjuntos. A meta de 90% sobre 24 casos permite 2 erros. Essa separação é só informativa e não muda a meta da SPEC.

Execução ainda bloqueada: falta a re-revisão da Mira dos hashes da rodada 2 e o commit de código indicado pelo CTO.

## 10. Revisão independente, rodada 2 (Mira)

Hashes e correções da rodada 1 foram conferidos. Restava uma pendência ALTA: três substituições repetiam perguntas do **dev-v2** (`feat/eval-dev-v2`, `evals/dev_intent_v2.jsonl`), que já tinha sido entregue aos autores (critério D19). A frase "nenhum conjunto anterior perguntou" estava errada. O dev-v2 não tinha entrado na minha checagem de semelhança, e agora entra.

- **059** (débito durante a pendência ≈ dev-v2 057) passa a perguntar que lançamento o estorno gera (v1 §4.1).
- **060** (recusa por saldo desconta algo ≈ dev-v2 045/046) passa a perguntar o prazo para confirmar o código em março (v1 §3.1, histórica).
- **062** (qual carteira vale em loja com mais de uma categoria ≈ dev-v2 049) passa a perguntar em que o diagnóstico de uma compra deve se basear (v1 §5.1).

**Proximidade declarada (aceita pela revisão):**
- **058**, sobre o limite de pendências em v2 §3.1, é do mesmo tema do dev-v2 058, mas pergunta outro fato: se o limite existe, e não o que acontece ao atingi-lo.
- **063**, sobre a carteira de destino do estorno em §4.1, é do mesmo tema do dev-v2 060.
- O novo **060** é do mesmo tema dos casos dev-020 e v3-060 (valor exigido em data passada), mas pergunta o prazo, não o valor.

Validador: 0 erros. Jaccard máximo: 0,40 com o dev, 0,44 com os testes v3–v5 e 0,31 com o dev-v2. Os cenários não mudaram. A versão da rodada 1 fica preservada no lacre como `build_v6.r2.py` (`17a5dec8…`).

**Observação de produto (Mira), para a revisão humana de citações:** no caso 038, o produto pode citar uma seção que não trata do limite de pendências.

## 11. Decisão D24, antes da execução

O dono do produto decidiu em 16/12/2026, antes de executar: **as metas do §7 valem para a variante C**. A e B são contingência e serão publicadas ao lado, inclusive com o que não atingem. Os bloqueios (isolamento, fidelidade e efeito financeiro) valem para todas as variantes. No v5, C já era a melhor variante, e por isso a escolha fica registrada em `docs/decisions-m0.md` (D24).

- **Código avaliado:** main `25da4d8`. Casos: os da §2, aprovados pela Mira na rodada 3.
- **Execução:** única, nas condições da §6. Nada será ajustado depois de ver o resultado.
- **Relatório:** Hit@3 no total (24 casos) e só nos 8 POLICY_INQUIRY com fonte (os que medem a busca); cobertura de fonte emitida; todas as metas do §7 por variante; `VERDICT.md`.
