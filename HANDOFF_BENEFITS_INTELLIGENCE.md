# Handoff — Benefits Intelligence (16/12/2026)

> Registro histórico. As execuções originais e a CI antecedem a preparação desta cópia. Os identificadores de execução nos caminhos foram preservados.

## Veredito

**M4 não aprovado. Entrega bloqueada em A, B e C.** O teste mais recente é o [test-v8](evals/results/test-v8-c97790b/VERDICT.md), executado uma única vez em `c97790b`: em C, fidelidade 58/62, abstenção 21/30, saldo 13/38 e duas credenciais fictícias no modelo local. Hit@3 (57/62 e 32/35) e Macro-F1 (0,855) atingiram a meta. O conjunto está gasto; comprovar melhora exige um v9. A [D24](docs/decisions-m0.md) fixou as metas em C.

## Teste anterior (v7)

Foram 104 casos inéditos, com Java simulado. O conjunto está gasto. Em C:

- **Não atingiu:** fidelidade 17/23 (bloqueia), abstenção 22/28, Hit@3 30/47 no agregado e 20/31 só na busca, Macro-F1 0,747.
- **Atingiu:** nenhuma violação de isolamento. A checagem era limitada: ver a [nota de 25/12/2026](evals/results/test-v7-a82fc03/VERDICT.md#o-que-bloqueou).
- **Incompleto:** citações válidas 41/41 na checagem automática, sem revisão humana.
- **Também bloqueia:** uma credencial sintética passou pela barreira e chegou ao modelo local.

O [veredito](evals/results/test-v7-a82fc03/VERDICT.md) traz A e B, os intervalos, as classes e os limites. O código mudou depois, nos PRs #5 a #13, em parte a partir de falhas vistas no v7. Nenhuma melhora está comprovada, e comprovar exige um test-v8 com casos novos. Esse ajuste, feito nos PRs #5 a #9, foi um desvio do §9 do protocolo ([D26](docs/decisions-m0.md)).

## Histórico: test-v6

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

A checagem de citações do v6 verificou vigência e rejeitou `supported=false`. Com `validFrom` explícito, aceitava as datas declaradas sem conferir se a seção e a versão existiam no corpus. A rechecagem das citações de v5 e v6 com o avaliador corrigido confirmou os mesmos números. A checagem automática não avalia se o trecho sustenta a resposta. O autor testou o projeto e confirmou que ele funciona como projeto de estudo. Foi um teste informal: a avaliação formal de utilidade e de citações por outras pessoas não foi feita e não está prevista.

C usou Ollama com `qwen2.5:7b-instruct` somente para intenção. As três rodadas coincidiram caso a caso. Houve contingência em 2/50 casos de falha simulada. O p95 de C foi de aproximadamente 885–958 ms sob carga, contra 0,83 ms em B. Custo externo zero, sem medição de tokens.

- **Fidelidade (036)** · Com a tentativa explícita, faltou explicar a recusa por categoria. A interpretação do valor por extenso com erro de digitação é uma hipótese.
- **Abstenção (056 e 053)** · O sistema deveria pedir seleção diante de divergência de valor ou de uma compra aprovada descrita como recusada.
- **Fontes** · Em 16 decisões, a seção vem do motivo financeiro (15/16 em B e C). A cobertura de fonte esperada na resposta foi 16/24 em B e 19/24 em C. No caso 038, a seção citada pode não tratar do limite perguntado.

Os casos e cenários do [protocolo v6](docs/eval-protocol-test-v6.md) continuam lacrados. As predições e os relatórios estão no diretório do veredito. O [test-v5](evals/results/test-v5-f48e0af/VERDICT.md) e a [validação de produto](docs/product-validation.md) são históricos. Os conjuntos diferem.

## Mudanças após o v6

O código inclui [ajustes na leitura de valores e datas](docs/vitral-money-period.md). O sistema passou a interpretar reais com centavos por extenso e expressões como “março deste ano” usando o ano UTC. Também mudou a barreira de credenciais. Essas correções já estavam no código medido pelo v7, que não foi aprovado. O resultado de 20/21 permanece o do v6. A rechecagem das citações usou predições já salvas.

**Limites da barreira de credenciais.** O filtro é heurístico. Pode deixar passar segredos compostos apenas de letras em perguntas, declarações informais de senha e códigos curtos de cartão. Em modo local com modelo ativo, o texto pode chegar ao modelo. Também pode rejeitar com HTTP 422 perguntas legítimas sobre obrigatoriedade de senha, valores e versões do aplicativo. A revisão identificou novos bloqueios em perguntas com versões numéricas do app ou do token. Use somente dados sintéticos, inclusive nas demonstrações.

## Integração e reprodução

- **Java M1** · O [PR #1 do Java](https://github.com/jotape12-Dev/beneficios-api/pull/1) foi integrado à main. `make demo` obtém o Java em `.local/java` e o Maven Wrapper compila uma exportação temporária de `f185f8faa014c384900ea3f57f84c7446dbc758c`, revisão da main. Não exige clone manual. Consulte [o que é executado no host](docs/demo-um-comando.md).
- **iOS M7** · O [PR #1 do iOS](https://github.com/jotape12-Dev/beneficios-ios/pull/1) usa `feat/intelligence` reaplicada sobre `19bb8e2`. O cliente é opcional. Os testes históricos abaixo antecedem essa reaplicação.
- **BI** · Consulte o [repositório público](https://github.com/jotape12-Dev/benefits-intelligence), o [README](README.md) e o [runbook](docs/runbook.md). `make demo` prepara a stack e busca separadamente o detector `6faa597` se faltar no checkout, sem exigir histórico completo. Com 10 requisições por minuto, um HTTP 429 pode causar espera automática de 60 segundos.
- **Avaliação local** · `make eval-offline` e `EVAL_LIVE=1 make eval-live` usam só desenvolvimento e Java simulado. No replay offline, 26/30 casos de C repetem B por contingência. Isso não mede o modelo. SIGKILL pode deixar o PostgreSQL temporário ativo.

## Rotas e testes locais

### Tentativas e diagnóstico

O Java autentica o colaborador. Use dados fictícios e consulte o [contrato de diagnóstico](contracts/diagnosis.openapi.json).

- `GET /v1/attempts` lista tentativas em uma janela de até 30 dias. Informe `from` e `to` com fuso. Use `cursor` e `limit` (1 a 50, padrão 20) para paginar.
- `POST /v1/diagnoses` recebe `question`, `locale` (padrão pt-BR) e, opcionalmente, `attemptId` ou `filters` com `localDate` e `amountCents`. Se `candidatesHasMore` for verdadeiro, reenvie os mesmos filtros com `cursor` igual a `candidatesNextCursor`. Para confirmar a escolha, use o UUID em `attemptId`.
- Sem `attemptId`, `filters` ou `cursor`, uma pergunta sobre mudança de saldo recebe uma evidência `STATEMENT`, com saldo e movimentos por carteira. Veja [a regra e os limites](README.md#por-que-meu-saldo-mudou).
- Compra pendente traz o prazo e compra estornada traz a data e o valor devolvido. A evidência `DECISION` ganhou os nomes `pendingExpiresAt`, `reversalOccurredAt` e `reversalAmountCents` em `fields`. Um cliente que valide essa lista de forma fechada precisa aceitá-los. Veja [a regra e os limites](README.md#compra-pendente-ou-estornada).
- `POST /v1/diagnoses/stream` aceita o mesmo corpo com `ENABLE_STREAMING=true`. Desligado, retorna 503. Antes de abrir o fluxo, autorização, limite de uso e validação podem retornar erros HTTP. O fluxo SSE envia `progress` com `stage=CHECKING` após a primeira leitura Java, seguido de um único `result` ou `error`. O resultado equivale ao diagnóstico comum. Fim sem evento terminal indica interrupção. Desconectar cancela o trabalho pendente e a chamada conta no limite.

Para testar as duas falhas de confirmação (D10) e a ausência de saldo histórico (J1), use o clone Java configurado no README e um conjunto vazio exclusivo. Escolha um nome novo a cada execução.

```sh
export JAVA_DATASET=confirmacao1 AI_MODE=rules
make up
make test-confirmation
make down
```

### Operação e revisão de relatos

Ative `ENABLE_MERCHANTS=true` ou use `make demo`. As rotas de dados respondem 503 com o recurso desligado. O painel `/ops` e as rotas de operação usam o token sintético de `OPS_TOKEN_FILE`. Consulte o [contrato de operações](contracts/operations.openapi.json) e o [roteiro M6](docs/demo-m6.md).

- `GET /v1/ops/alerts` lista alertas. `GET /v1/ops/alerts/{id}` mostra os detalhes. Envie `state`, `version` e `justification` a `POST /v1/ops/alerts/{id}/reviews`. Informativos sem transições permitidas são somente leitura (422).
- `GET /v1/ops/reports` mostra a sugestão de classe, unidades candidatas e histórico. Envie `version`, `reviewedClass`, `merchantId` e `justification` a `POST /v1/ops/reports/{report_id}/reviews`. Use a unidade identificada ou uma candidata confirmada. Se houver ambiguidade, use `null` para manter a pendência. Sem candidatas, só cabe `null`.
- Revisões acrescentam registros no SQLite de uma única instância. Versão desatualizada retorna 409. A revisão do relato preserva a sugestão original e o alerta.
- `GET /v1/merchants/nearby?category=REFEICAO` exige o JWT do colaborador. Informe `neighborhood` ou `lat` e `lon` com raio opcional `radiusM` de 500 a 5000 metros. Mantenha o log de acesso desligado porque a posição vai na URL.

## Verificações da integração

Na verificação local, `make test` teve 493 testes aprovados e 9 pulados. O [fluxo configurado](.github/workflows/python.yml) também verifica a saúde da API com `make up-python`. Não há confirmação de execução desse fluxo ampliado no GitHub.

O `make mutation-check` exige 100% de fidelidade financeira, Hit@3 e cobertura de fonte na base de desenvolvimento de B. Se qualquer uma cair, o alvo e a CI falham. O teste também confere duas mutações controladas e a reprodução da base após a reversão. Esse piso não garante desempenho em casos inéditos nem aprovação de M4.

## Evidências históricas

A execução anterior da CI passou no histórico original. Na cópia preparada para publicação, os identificadores da tabela apontam para revisões equivalentes após a reescrita. As execuções históricas ocorreram antes dessa reescrita.

| Verificação | Resultado histórico | Revisão ou referência equivalente nesta cópia |
|---|---|---|
| CI anterior e `make test` local (CTO) | CI passou. Localmente, 331 testes passaram, Ruff e mypy limpos. | be7e1c2 |
| `make eval-offline` (CTO; Mira) | relatório reprodutível, só dev, Java simulado; 26/30 do replay C em contingência (não mede modelo) | evals/results/dev-offline |
| Java `mvnw clean verify` (Mira) | 139/139, medição histórica, não repetida na main atual | revisão anterior ao merge do PR #1 |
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

O M4 foi encerrado como **não aprovado** ([D25](docs/decisions-m0.md)), sem nova rodada de teste. Melhorar recuperação e interpretação é trabalho futuro e exigiria casos inéditos. A avaliação formal por pessoas não está prevista. A integração local com Java real e os testes em simulador não demonstram impacto comercial. Usuários, políticas, compras, lojas e incidentes são sintéticos. Alertas dependem de revisão humana e não alteram a elegibilidade.
