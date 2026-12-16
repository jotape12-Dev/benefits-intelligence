# Handoff — Benefits Intelligence (16/12/2026)

> Registro histórico. As execuções originais e a CI antecedem a preparação desta cópia. Os identificadores de execução nos caminhos foram preservados.

## Veredito

**M4 não aprovado. Entrega bloqueada em A, B e C.** O [test-v6](evals/results/test-v6-899c56e/VERDICT.md) avaliou o código `25da4d8`. A [D24](docs/decisions-m0.md) fixou as metas em C antes da execução. C já tinha sido a melhor variante no teste anterior, o que favorece a escolha. Fidelidade, isolamento e ausência de efeito financeiro são requisitos para todas as variantes.

## Resultado atual

No [test-v6](evals/results/test-v6-899c56e/VERDICT.md), foram avaliados 50 casos sintéticos com Java simulado. Pela [D24](docs/decisions-m0.md), as metas são de **C**. A e B são contingências. **B é o padrão** (`rules`, com busca). A usa só regras.

| Métrica | Meta | A | B · padrão | C · modelo e busca |
|---|---:|---:|---:|---:|
| Fidelidade financeira | 100% | 20/21 | 20/21 | 20/21 |
| Violações de isolamento | 0 | 0 | 0 | 0 |
| Abstenção quando obrigatória | 100% | 8/10 | 8/10 | 8/10 |
| Fonte esperada entre as três primeiras (Hit@3) | ≥ 90% | 0/24 | 16/24 (66,7%) | 19/24 (79,2%) |
| Intenção (Macro-F1) | ≥ 0,85 | 0,531 | 0,531 | 0,810 |
| Citações válidas na checagem automática do v6 | 100% | sem medição | 21/21 | 24/24 |

B e C ficaram abaixo das metas de fidelidade, abstenção, recuperação e intenção. Em um caso, o serviço pediu para escolher uma tentativa já indicada. Só oito perguntas mediam busca textual diretamente. B acertou uma e C acertou quatro.

A checagem de citações do v6 verificou vigência e rejeitou `supported=false`. Com `validFrom` explícito, aceitava as datas declaradas sem conferir se a seção e a versão existiam no corpus. A utilidade e o apoio da fonte à resposta ainda não foram avaliados por pessoas.

C usou Ollama com `qwen2.5:7b-instruct` somente para intenção. As três rodadas coincidiram caso a caso. Houve contingência em 2/50 casos de falha simulada. O p95 de C foi de aproximadamente 885–958 ms sob carga, contra 0,83 ms em B. Custo externo zero, sem medição de tokens.

- **Fidelidade (036)** · Com a tentativa explícita, faltou explicar a recusa por categoria. A interpretação do valor por extenso com erro de digitação é uma hipótese.
- **Abstenção (056 e 053)** · O sistema deveria pedir seleção diante de divergência de valor ou de uma compra aprovada descrita como recusada.
- **Fontes** · Em 16 decisões, a seção vem do motivo financeiro (15/16 em B e C). A cobertura de fonte esperada na resposta foi 16/24 em B e 19/24 em C. No caso 038, a seção citada pode não tratar do limite perguntado.

Os casos e cenários do [protocolo v6](docs/eval-protocol-test-v6.md) continuam lacrados. As predições e os relatórios estão no diretório do veredito. O [test-v5](evals/results/test-v5-f48e0af/VERDICT.md) e a [validação de produto](docs/product-validation.md) são históricos. Os conjuntos diferem. Correções do produto exigem um novo teste (v7).

## Integração e reprodução

- **Java M1** · Use `dbc956c` da [feat/attempt-evidence](https://github.com/jotape12-Dev/beneficios-api/tree/feat/attempt-evidence) sobre `f36ead7`, inclusive antes do merge. O Maven Wrapper compila uma exportação temporária.
- **iOS M7** · A cópia local para publicação usa a base pública `19bb8e2` e a branch `feat/intelligence` reaplicada sobre ela. O cliente é opcional. Os testes históricos abaixo antecedem essa reaplicação.
- **BI** · Siga o [README](README.md) e o [runbook](docs/runbook.md). `make demo-full` requer o detector `6faa597` no histórico Git. Com 10 requisições por minuto, um HTTP 429 pode causar espera automática de 60 segundos.
- **Avaliação local** · `make eval-offline` e `EVAL_LIVE=1 make eval-live` usam só desenvolvimento e Java simulado. No replay offline, 26/30 casos de C repetem B por contingência. Isso não mede o modelo. SIGKILL pode deixar o PostgreSQL temporário ativo.

## Verificações anteriores no histórico original

A CI passou no histórico original em `be7e1c2`. Não há evidência de CI na revisão reescrita para publicação.

| Verificação | Resultado | Onde |
|---|---|---|
| `make test` (CTO) | 331 passaram; Ruff e mypy limpos | be7e1c2 |
| `make eval-offline` (CTO; Mira) | relatório reprodutível, só dev, Java simulado; 26/30 do replay C em contingência (não mede modelo) | evals/results/dev-offline |
| Java `mvnw clean verify` (Mira) | 139/139 | dbc956c |
| `make demo-full` em clone limpo (Trilho) | A–G e L; estado financeiro inalterado | a7b0144 |
| `make test-integration` com Java real (Forja) | A–H e L | feat/ops 639e2db; NÃO repetido na revisão final |
| M6: 4 casos de aceite, painel por teclado, persistência (Trilho) | passou; um navegador, sem leitor de tela | a0bdeea |
| iOS XCUITest contra stack real (Prova) | 20/20 (claro e escuro com texto grande), simulador | 8b412ca |

## Rede e limites conhecidos

**Detector M5** (sintético): a regra continua principal — MAD só em sombra (D13). Tempo até detecção 24 h — cobertura 2/4 — precisão por episódio 2/5 (regra) e 2/3 (MAD).
**Relatos M6**: macro-F1 0,688 (52/78) no teste contra 1,000 (66/66) no dev — classe é sugestão sujeita a revisão (D15).

- [QA-T1 e QA-T2](docs/qa/qa-m6-citacoes-trilho.md) registraram falhas em perguntas sobre saldo, inclusive uma citação de categoria. A [conferência anterior](docs/reviews/review-final-a384c38.md) obteve resposta em só 5/12 perguntas de política por regras.
- Uma compra sem identificação pode receber uma regra em lugar do pedido de seleção. Veja as ressalvas de avaliação em [D18–D23](docs/decisions-m0.md).
- Mapa sem pinos individuais por falta de coordenadas no contrato (D16). VoiceOver ponta a ponta e aparelho físico sem verificação.
- No Java, um estabelecimento que conheça o UUID da carteira pode gerar recusas (risco registrado em M0).

## Pendências

Revisar utilidade e citações com pessoas, investigar as falhas de M4 e validar correções em conjunto inédito. A integração local com Java real e os testes em simulador não demonstram impacto comercial. Usuários, políticas, compras, lojas e incidentes são sintéticos. Alertas dependem de revisão humana e não alteram a elegibilidade.
