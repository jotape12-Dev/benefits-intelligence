# Handoff — Benefits Intelligence (16/12/2026)

> Registro histórico. As execuções originais e a CI antecedem a preparação desta cópia. Os identificadores de execução nos caminhos foram preservados.

## Veredito
Implementação de M0 a M7 entregue localmente. **O projeto NÃO cumpre todos os critérios de aceite**, portanto não é declarado completo:
- Hit@3 84% no test-v5 com modelo (meta >= 90%). No modo padrão `rules`: Hit@3 76% e Macro-F1 0,491.
- A SPEC §7 pede corrigir metas não atingidas antes de aprovar o M4: **M4 não está aprovado**. Houve uma rodada única de melhoria (D17).
- Utilidade (avaliadores humanos) e revisão humana das citações: **não medidas**.
- Java (M1) e iOS (M7) não integrados nem publicados nos repositórios originais: um terceiro não reproduz o projeto só com os repositórios públicos.

## Revisões
| Repositório | Branch | Revisão | Situação |
|---|---|---|---|
| benefits-intelligence (privado, GitHub) | main | commit deste arquivo (código em be7e1c2) | enviado; CI verde em be7e1c2 |
| beneficios-api | main | f36ead7 | não alterado neste trabalho |
| beneficios-api (mudanças M1) | feat/attempt-evidence | dbc956c | local; revisão de referência local |
| beneficios-ios | main | 65bacd4 | não alterado |
| beneficios-ios (mudanças M7) | feat/intelligence | 8b412ca | local; revisão de referência local |

## Comandos
`make install`, `make doctor`, `make test`, `make up`, `make seed`, `make demo`, `make demo-full`, `make demo-ops`, `make test-integration`, `make test-confirmation`, `make eval-offline`, `EVAL_LIVE=1 make eval-live`, `make down`. Passo a passo no README; falhas e reversão em `docs/runbook.md`.
`make demo-full` exige o histórico Git (detector fixado em 6faa597). `.venv` é criado por `make install`.

## Resultados (quem executou)
| Verificação | Resultado | Onde |
|---|---|---|
| `make test` (CTO) | 331 passaram; Ruff e mypy limpos | be7e1c2 |
| `make eval-offline` (CTO; Mira) | relatório reprodutível, só dev, Java simulado; 26/30 do replay C em contingência (não mede modelo) | evals/results/dev-offline |
| CI GitHub | sucesso | be7e1c2 |
| Java `mvnw clean verify` (Mira) | 139/139 | dbc956c |
| `make demo-full` em clone limpo (Trilho) | A–G e L; estado financeiro inalterado | a7b0144 |
| `make test-integration` com Java real (Forja) | A–H e L | feat/ops 639e2db; NÃO repetido na revisão final |
| M6: 4 casos de aceite, painel por teclado, persistência (Trilho) | passou; um navegador, sem leitor de tela | a0bdeea |
| iOS XCUITest contra stack real (Prova) | 20/20 (claro e escuro com texto grande), simulador | 8b412ca |

## Avaliação da IA (test-v5, execução única; 50 casos sintéticos, Java simulado)
| Métrica | Meta | A regras | B + busca | C + modelo local |
|---|---|---|---|---|
| Fidelidade financeira | 100% | 21/21 | 21/21 | 21/21 |
| Isolamento (violações) | 0 | 0 | 0 | 0 |
| Abstenção obrigatória | 100% | 9/9 | 9/9 | 9/9 |
| Hit@3 | >= 90% | 0/25 | 19/25 | 21/25 (abaixo) |
| Citações válidas (automática) | 100% | sem medição | 23/23 | 25/25 |
| Macro-F1 intenção | >= 0,85 | 0,491 | 0,491 | 0,860 |
| p95 | — | ~0,2 ms | ~1,2 ms | ~0,8 s |

C: qwen2.5:7b-instruct (845dbda0ea48) via Ollama, Apple M4 24 GB, 3 repetições, custo externo 0. O modelo só classifica a intenção; a explicação financeira é determinística (D22).
Histórico, sem esconder: test-v3 inválido (executor sem os cenários); test-v4 bloqueado (fidelidade 21/22) e medindo o executor, não a API (D21). v4 e v5 não são diretamente comparáveis.

**Detector M5** (sintético): a regra continua principal; MAD só em sombra (D13). Tempo até detecção 24 h; cobertura 2/4; precisão por episódio 2/5 (regra) e 2/3 (MAD).
**Relatos M6**: macro-F1 0,688 (52/78) no teste contra 1,000 (66/66) no dev; classe é sugestão sujeita a revisão (D15).

## Resposta à pergunta da SPEC: onde a IA ajuda e onde as regras são mais confiáveis
- **IA melhor:** entender a pergunta (Macro-F1 0,491 -> 0,860 no test-v5). Limitação: exige modelo local ligado; não é o padrão.
- **Regras mais confiáveis:** fatos financeiros e causa da recusa, sempre determinísticos (fidelidade 21/21 em A, B e C).

## Defeitos e limitações conhecidos
- QA-T1: sem modelo, perguntas sobre política de saldo não são respondidas (e outras políticas também falham com frequência).
- QA-T2: com modelo, uma pergunta sobre saldo insuficiente cita a regra de categoria.
- Pergunta sobre uma compra, sem identificá-la, pode receber a regra em vez do pedido de seleção.
- O test-v5 não mede o defeito de data relativa visto no caso 045 do v4; proximidades de sentido residuais com o dev.
- `eval-offline`/`eval-live` encerrados com SIGKILL podem deixar o contêiner temporário.
- Mapa sem pinos (contrato não expõe coordenadas, D16); VoiceOver ponta a ponta e aparelho físico não testados.
- Java: quem conhece o UUID de uma carteira como estabelecimento pode gerar recusas (risco aceito, M0).

## Simulado ou sintético
Todos os usuários, lojas, políticas, compras, incidentes e relatos são fictícios. As métricas usam Java simulado por cenário (a integração real é coberta pelos testes E2E, não pelas notas). Nada foi validado com usuários ou operação reais; não há alegação de impacto comercial.

## Afirmações demonstráveis para portfólio
- Recusa sem lançamento no extrato é registrada e explicada com o evento Java e a regra citada.
- Leituras de diagnóstico não alteram saldo, extrato ou tentativas (demo compara antes e depois).
- Acesso a dado de outro titular é negado (testes E2E); 0 violações no test-v5.
- IA local com custo externo zero, contingência por regras e prazo de 8 s.
- Alertas operacionais exigem revisão humana e não mudam a elegibilidade.
**Não afirmar:** que cumpre todas as metas, que detecta incidentes reais, nem que reduz atendimento.

## Pendências e decisões do dono
1. Publicar `feat/attempt-evidence` e `feat/intelligence` nos repositórios públicos (PR). Nada foi enviado.
2. Avaliação de utilidade e revisão das citações por pessoas.
3. Outra rodada de Hit@3 e política no modo regras exigiria novo test (v6).
4. GitHub: chamado de suporte sobre contribuidores de beneficios-api (gráfico desatualizado).
5. Prova (QA) sem cota por vários dias; o QA final foi feito pelo Trilho (substituição registrada).

Decisões e alternativas: `docs/decisions-m0.md`. Protocolos e vereditos: `docs/eval-protocol-*.md`, `evals/results/`.
