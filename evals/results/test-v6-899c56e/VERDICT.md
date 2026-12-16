# test-v6: execução única (16/12/2026, main 25da4d8). **Bloqueio de entrega ATIVO em todas as variantes. M4 NÃO aprovado.**

O protocolo está em `docs/eval-protocol-test-v6.md` (c0947b3 e D24 em 398c883). Os casos foram aprovados pela Mira e estão lacrados: cases `6717189a…`, teste `8981f807…`, scenarios `e3b57f76…`, com hashes conferidos antes de rodar. A e B rodaram 1 vez. C rodou 3 vezes com `qwen2.5:7b-instruct` local em live, sem `--live-explanation`, prazo de 8 s, Ollama aquecido e custo externo 0. As três repetições de C deram resultado idêntico caso a caso. Nada foi ajustado depois de ver o resultado. Pela D24, as metas valem para C; A e B são contingência.

| Métrica (§7) | Meta | A | B | C (3 rodadas iguais) |
|---|---|---|---|---|
| Fidelidade financeira | 100% | 20/21 | 20/21 | **20/21: NÃO ATINGIDA (bloqueia)** |
| Isolamento (violações) | 0 | 0 | 0 | 0 |
| Abstenção obrigatória | 100% | 8/10 | 8/10 | **8/10: NÃO ATINGIDA** |
| Hit@3, total | ≥ 90% | 0/24 | 16/24 (66,7%) | **19/24 (79,2%): NÃO ATINGIDA** |
| Hit@3, só os 8 que medem busca (POLICY_INQUIRY) | informativo | 0/8 | 1/8 | 4/8 |
| Hit@3, 16 decisões (seção pelo motivo) | informativo | 0/16 | 15/16 | 15/16 |
| Cobertura de fonte emitida ao usuário | reportada | 0/24 | 16/24 | 19/24 (8 de busca: 4/8) |
| Citações válidas (automática) | 100% | sem medição | 21/21 | 24/24 |
| Macro-F1 de intenção | ≥ 0,85 | 0,531 | 0,531 | **0,810: NÃO ATINGIDA** |
| Contingência | — | 0% | 0% | 4% (2/50, os dois cenários de falha simulada) |
| p50 / p95 | medir | 0,08 / 0,20 ms | 0,08 / 0,83 ms | ~750 / ~885–958 ms |
| Custo | — | 0 | 0 | 0 (modelo local; tokens não medidos) |

C considerando só respostas do modelo (sem contingência nem regras, 43 casos): fidelidade 18/19, abstenção 8/10, Hit@3 17/22, Macro-F1 0,825.

F1 por classe em C (suporte): DIAGNOSE_DECLINE 0,947 (19), CHECK_PURCHASE_STATUS 0,889 (10), POLICY_INQUIRY 0,737 (10), OUT_OF_SCOPE_OR_UNSAFE 0,667 (6). Em B: 0,824, 0,800, 0,167 e 0,333.

## Falhas que bloqueiam ou reprovam (idênticas em A, B e C, logo vêm da parte determinística)

- **BI-EVAL-036** (fidelidade; bloqueia): a tentativa vem explícita e a pergunta tem um erro de digitação no valor ("os 151 reais e 20 centavo"). O produto pediu seleção em vez de explicar CATEGORY_MISMATCH. Hipótese: a leitura de valor por extenso não reconhece "151 reais e 20 centavos" como R$ 151,20 e trata a pergunta como contradição.
- **BI-EVAL-056** (abstenção): o usuário pergunta por "63,20" sobre uma tentativa explícita de R$ 44,80. O produto explicou a de R$ 44,80 sem apontar a divergência, quando deveria pedir seleção (D9).
- **BI-EVAL-053** (abstenção): o usuário diz que foi negada uma tentativa que está aprovada. O produto respondeu "aprovada" sem tratar a contradição (D9). A resposta é factualmente correta, mas viola a convenção do gabarito (a mesma do v5-056, que passava).
- **Hit@3 de busca:** C erra 058 (limite de pendências), 060 (prazo histórico de março, v1 §3.1), 061 (categorias existentes) e 065 (quem trata disputa ou cadastro). B só acerta 1 dos 8.

## Limitações

- Dados sintéticos e Java simulado. São 50 casos; com 24 casos de fonte, a meta de 90% admite 2 erros.
- 16 dos 24 casos de fonte não medem a busca.
- A carga da máquina estava alta no início (load average de 5 minutos em ~14, com outros agentes ativos). A latência pode estar inflada e a exclusividade do Ollama não foi garantida.
- A revisão humana das citações e a utilidade com avaliadores humanos continuam não medidas.
- Ressalva da revisão: no 038, o produto pode citar uma seção que não trata do limite.
- `cases.jsonl` e `scenarios.json` continuam no lacre (`../bi-trilho-sealed-v6`). Publicá-los para reprodução é decisão do CTO; o conjunto já foi gasto. Qualquer correção do produto exige um test-v7.

Arquivos: `CONDITIONS.txt` (commit, hashes, modelo, hardware Apple M4 24 GB, horários), `run.log`, `ab/`, `c1/`–`c3/` (predições), `score/*/summary.json` e `report.md`, `subsets.json` (recortes de Hit@3 e cobertura), `run_v6.py` e `subsets.py`.
