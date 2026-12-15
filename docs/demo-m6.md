# M6 · Demonstração local com dados sintéticos

## Preparar a fila

Execute na raiz de uma worktree própria, com `make install`, Docker Compose e JDK 17.
O repositório precisa conter o commit do Vitral `6faa597` (REL-1, agrupador de `a0160ca` e D14 de `0378155`).
Ajuste o caminho para o clone que contém o Java. O preparo gera localmente
as projeções de desenvolvimento usando o gerador versionado
`scripts/project_ops_dev.py` e o detector de `6faa597`, sem executar avaliação M6.
Reserve portas livres para este projeto.

```sh
export JAVA_API_CLONE=../beneficios-api-trilho JAVA_API_REF=dbc956c
export JAVA_DATASET=forjam6 JAVA_PORT=19872 API_PORT=19871
export ENABLE_MERCHANTS=true OPS_ALERTS_FILE=/ops-input/m6.jsonl
sh scripts/prepare_ops.sh
make up
make seed
make demo-ops PHASE=before
```

O script gera M5 com seed 20261215 e usa o código do detector extraído por
`git archive` em diretório temporário. Executa `python -m scripts.export_ops`
de 23/11 a 13/12/2026, repete até 09/12 e roda `python -m evals.m5_eval`
sobre M5 isolado. Só depois reúne os dados do painel. Valida com
`python -m scripts.validate_ops --detector`. Os artefatos ficam em `.local/`.

| Entrada | Registros e significado |
|---|---|
| `ops.jsonl` | 37 registros. Sete sinais diários da regra viram cinco episódios. Nove retratos de atividade recente e 23 de amostra insuficiente em 13/12. |
| `balance.jsonl` | Só entra o retrato da unidade 047 em **09/12**, outro corte dos mesmos dados sintéticos. |
| `dev-groups.jsonl` | 19 grupos de desenvolvimento do Vitral, com pelo menos dois relatos distintos cada. Sem inferência de causa por coincidência de unidade. |
| `ops/group.jsonl` | Demonstração de integração, NÃO é avaliação. O agrupador de a0160ca processou os três textos de `fixtures/demo/`. A paráfrase conta e a cópia mantém dois distintos e prioridade 2,0. |
| `ops/m6.jsonl` | 58 registros, 25 na triagem e 33 informativos. Nenhum exemplo do contrato. |

Nos relatos originais do simulador M5 o exportador encontrou **zero grupos com
dois ou mais distintos** no corte de teste. Cópias idênticas não passam pelo
critério. Os 19 grupos vêm de outro conjunto. Nenhuma entrada da demonstração
alimenta as métricas.

Em `.local/d14.json`, teste de 23/11 a 13/12 da regra em 1.260 unidades-dia,
houve 2 de 4 incidentes detectados, 2 acertos em 5 episódios, 3 falsos e
mediana de 24 h entre início e detecção dos dois acertos. A medida diária
secundária foi 4/7, com menos de dez alertas em cada dia com emissão.
Baixa potência estatística. MAD permanece em sombra.

## Conferir e revisar

Abra [o painel local](http://127.0.0.1:19871/ops). Use o token operacional de
`.local/ops_token` no campo de senha, sem imprimi-lo em logs. Enter carrega a
fila. Tab percorre os botões. Enter abre o detalhe com identificadores da
unidade e do episódio, primeiro registro, janela UTC e evidência. A tabela
usa o horário de São Paulo. Cada lote diário fecha à meia-noite seguinte.
Dias consecutivos conservam o identificador inicial e atualizam a evidência.

| Caso | Evidência a comparar |
|---|---|
| Mesa Sul 07 · incidente | INC-TERM-05 começou em 26/11. Primeiro alerta em 27/11 às 00h locais. Última janela de 27/11 com 87 falhas técnicas em 124 elegíveis. |
| Feira Sul 38 · amostra insuficiente | Em 13/12 há 13 elegíveis. A taxa fica indisponível. O detalhe não oferece revisão. |
| Casa Leste 10 · falso positivo | Queda de atividade em 28/11, volume 0 e referência 24. Nenhum incidente correspondente em `fixtures/m5/incidents_ground_truth.jsonl`. O grupo de outubro é independente. |
| Despensa da Praça 47 · controle de saldo | Em 09/12, INC-BAL-04, 40 recusas pessoais fora do denominador, 35 elegíveis e zero falhas técnicas. A atribuição a saldo vem do cenário sintético. O retrato de 13/12 indica dados insuficientes e prevalece no nearby. |

Abra a **queda de atividade** da Casa Leste 10. Com Tab, setas e Tab escolha
“descartado” e justifique a decisão, por exemplo “Sem incidente no cenário de
28/11. O grupo de outubro pertence a outra janela.” Tab e Enter registram.
Verifique o histórico e use “Voltar à fila”. Se já houver descarte de uma
execução anterior, reabra em revisão com justificativa antes de repetir
`PHASE=before`. Preserve o histórico.

```sh
make demo-ops PHASE=after
make down
make up
make demo-ops PHASE=restart
make down
```

O verificador compara o histórico integral e a versão após reinício com o
volume SQLite preservado. Usa a API Java local para comparar saldos, extrato e
tentativas. Busca por categoria e bairro, sem GPS, exige distância nula e
compara unidade e categoria antes e depois. Um alerta ativo precede os
informativos. A Casa Leste continua em verificação enquanto o grupo de outubro
estiver aberto. O descarte vale só para o episódio de novembro.

**Limite da prova financeira.** O cadastro M5 e a presença nas alternativas
mantêm-se estáveis. A revisão só grava na fila SQLite. O Java do seed tem
um estabelecimento distinto dos UUIDs M5. A comparação financeira comprova
isolamento no ambiente local, sem provar uma compra na mesma unidade fictícia.
Não há garantia de aceitação futura.

### Condições para repetir a verificação

O seed inclui uma pendência que expira em cinco minutos por padrão no Java
`dbc956c`. Se a comparação atravessar esse instante, o estado projetado e o
motivo mudam. O verificador mantém a comparação estrita. Para uma demonstração
sem limite de tempo, deixe a pendência expirar antes de `PHASE=before`.
Se houver divergência, investigue antes de iniciar nova sequência. Não execute
outras operações financeiras neste dataset durante as três fases. Um 429
permite uma nova leitura após o prazo de `Retry-After`, com conferência do
`requestId`. As fases gravam apenas hashes, ID do alerta e versão em
`.local/m6-check.json`.

## Revisar relatos (REL-2)

Em **Revisar relatos sintéticos**, escolha um relato ou abra um grupo e use
o botão de revisão de um de seus membros. O painel distingue a sugestão
automática da classe escolhida pelo operador. O macro-F1 de **0,688** é o
resultado do teste sintético publicado pelo Vitral em `9b09ff0`, não uma
probabilidade por relato. A Forja não executou o gabarito M6.

A projeção auxiliar gerada com o classificador de `6faa597` traz 66 relatos dev vinculados, quando
agrupados, aos 19 alertas de relatos. A demonstração acrescenta três relatos
ao grupo DEMO, totalizando 69. A classe sugerida fica preservada. É possível
confirmá-la ou selecionar outra e registrar justificativa. Cada decisão
cria uma linha na trilha, sem reclassificar automaticamente o grupo original.

- `REP-M6-0010` exemplifica os seis pedidos com cinco candidatos. Nenhuma
  unidade vem selecionada. Confirme somente com evidência adicional.
- `REP-M6-0056` exemplifica os seis pedidos sem candidatos. Revise a classe
  mantendo a unidade pendente. O histórico mostra a unidade de cada decisão.
- `DEMO-1` pertence ao grupo de 10/12 da Cantina Aurora Sul. Confira a classe
  terminal, registre a decisão e volte ao grupo. A revisão de classe independe
  do estado do alerta.

O JSONL auxiliar não contém texto. O preparo seleciona IDs da projeção dev
verificada por hash e da fixture de demonstração verificada. Reproduz apenas
para esses IDs os trechos de até 160 caracteres do classificador. O servidor
confere o hash do mapa de trechos e omite o texto de IDs ausentes ou se o mapa
estiver indisponível ou divergente. **Texto visível apenas na demo sintética**
para operador autenticado. O trecho não integra a trilha nem os logs. Não
copie textos ou dados pessoais na justificativa. A interface usa `textContent`.
A indisponibilidade da projeção de relatos não impede a revisão dos alertas.

## Limitações da revisão humana

A correção de classe ou a confirmação da unidade ficam no histórico do relato.
Elas não recalculam grupos, alertas ou o resultado de nearby. Depois de confirmar
uma unidade, só é possível trocar por outra candidata. A API não permite
retornar a unidade ao estado pendente. O bloqueio de cópia do trecho compara
uma substring literal, sem distinguir variações de espaço ou paráfrases. Ele
serve para evitar cópia direta acidental e não constitui proteção de dados.

O gerador lê os metadados de split apenas para selecionar os IDs dev. Somente
estes relatos são classificados e agrupados. Não há opção de split test,
medição M6 ou leitura das classes esperadas para tomar decisões.
