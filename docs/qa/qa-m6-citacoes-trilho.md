# QA M6 + E2E de citações — Trilho (substituição formal da Prova)

- Alvo: `main` @ **a0bdeea** (clone limpo `git clone --branch main`, sem alterações de produto).
- Stack própria: Java `dbc956c` (:18580) + Python (:18500), dataset `trilhoqa`, AI_MODE=rules e live local.
- Independência: não sou autor do M6 nem da IA. Este QA não cobre o iOS (sou autor).
- Stack derrubada ao fim (`make down`). Dados 100% sintéticos; tokens nunca impressos.

## Parecer

| Frente | Resultado |
|---|---|
| `make demo-full` em clone limpo | **Passa** (78 s): A–G/L conferidos pelo Java, saldos/extrato/8 tentativas inalterados, nearby sem GPS. |
| 4 casos de aceite (SPEC §8 M6) | **Passa**: Mesa Sul 07 incidente (87/124, 1º alerta 27/11 00h SP); Feira Sul 38 amostra 13, sem revisão; Casa Leste 10 falso positivo (0 vs ref. 24) descartado; Despensa 47 saldo (35 elegíveis, taxa técnica 0). |
| Painel no navegador só com teclado | **Passa**: token → Enter carrega fila; Tab até Casa Leste; Enter abre detalhe com foco no título; Tab/seta/Tab/Enter registra "aberto → descartado" com justificativa; campo de token limpo após login. Captura `trilho-tools/qa-m6-painel-descarte.png`. |
| Controles negativos | **Passa**: informativo → 422; versão divergente → 409; JWT colaborador/RH e sem token → 401. |
| Persistência down/up | **Passa**: `PHASE=after` e `PHASE=restart` OK, versão 2 preservada, histórico íntegro. |
| Alerta sem efeito na elegibilidade | **Passa**: verificador compara hashes Java/catálogo/elegíveis; Casa Leste 10 segue no nearby por bairro após descarte. |
| Avaliação temporal (D14) | **Reproduz** `docs/demo-m6.md`: 2/4 incidentes, 2 acertos em 5 episódios, 3 falsos, mediana 24 h, diária 4/7. |
| E2E citações da Prova (`feat/e2e-citations` 6ada240, arquivo não versionado) | regras: 7/8 (1 falha = QA-T1) com limite elevado; **live local: 8/8**. |
| Política com 0 e 8 compras (matriz própria, 5 perguntas × 2 usuários × 2 rotas) | regras: 8 falhas (QA-T1); live: 4 falhas (QA-T2). Paridade `/diagnoses` × `/stream`: idêntica em todos os casos. Nenhuma consulta alterou tentativas. |

## Defeitos (produto @ a0bdeea)

**QA-T1 (MÉDIA) — modo regras (padrão) não responde perguntas de política sobre saldo.**
"Se eu não tiver saldo suficiente na carteira, o sistema debita parcial?" e "O que acontece se o saldo não for
suficiente para a compra?": colaborador com 0 compras → `INSUFFICIENT_EVIDENCE` sem citação; com 8 compras →
`NEEDS_SELECTION`. Esperado: `EXPLAINED` citando `beneficios-demo v1 §1.1`. Igual em `/v1/diagnoses` e `/stream`.
As outras políticas (§2.1, v2 §3.1, §5.1) citam corretamente para os dois usuários.
Repro: `python -I docs/qa/trilho-tools/policy_matrix.py http://127.0.0.1:<java> http://127.0.0.1:<api>`.

**QA-T2 (MÉDIA) — IA local cita a seção errada.** Com `AI_MODE=live`, `ENABLE_LOCAL_LIVE_MODEL=true`,
`qwen2.5:7b-instruct` (resposta `mode: LIVE`, `realModelStages: ["intent"]`): "O que acontece se o saldo não for
suficiente para a compra?" → `EXPLAINED` com **v1 §2.1 (categoria)** e mensagem sobre compatibilidade de categoria,
para 0 e 8 compras, nas duas rotas, reproduzido 2×. Resposta com fonte real porém impertinente à pergunta.

**QA-T3 (BAIXA) — IA local inalcançável pelo compose, com queda silenciosa para regras.**
`OllamaLocalTransport` aceita apenas `127.0.0.1`/`localhost` (`app/ai/client.py:262`); no contêiner isso é o
próprio contêiner, e o compose não repassa `OLLAMA_BASE_URL`. A API responde `mode: RULES` e o log diz só
"Modelo indisponível, resposta por regras." — o `except Exception` em `app/diagnosis.py:260` esconde o
`ValueError` de configuração. Não há caminho documentado para live com compose. Para testar usei, só em QA,
`trilho-tools/compose.live.yaml` + repassador `trilho-tools/fwd.py` dentro do contêiner (não é proposta de produto).

**QA-T4 (BAIXA) — `make demo-full` exige histórico git.** `scripts/prepare_ops.sh` faz `git archive 6faa597`;
de tarball/ZIP falha com `fatal: not a git repository` (exit 128). O README menciona o checkout de referência,
mas a mensagem não orienta. Com `git clone` passa.

## Observações (não são defeitos de produto)

- E2E da Prova recebe 429 no limite padrão (10/min/usuário): 3 falhas em < 1 s. É do teste; rodei com
  `REQUESTS_PER_USER_PER_MINUTE=200`. Sugestão: espaçar chamadas ou parametrizar o limite na suíte.
- Em `d14.json` (teste), MAD tem precisão de episódio 0,667 contra 0,4 da regra, com a mesma cobertura 2/4.
  Potência baixa; a decisão "MAD em sombra" é do CTO (SPEC: manter a regra se o modelo não melhorar).
- O roteiro documenta como esperados: Despensa 47 "dados insuficientes" no nearby (retrato de 13/12 prevalece) e
  429 com nova leitura na demo.

## Limites

- Painel testado no navegador do portal Maestri (um motor); leitor de tela não testado.
- IA local: um modelo (`qwen2.5:7b-instruct`), 5 perguntas de política + suíte da Prova; sem medição estatística.
- Live exigiu o repassador de QA (QA-T3); comportamento com Ollama nativo sem contêiner não testado.
- Não testei relatos (REL-2) além de abrir a fila; não executei `make test-integration`.
