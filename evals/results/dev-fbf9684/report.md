# Diagnóstico A/B/C em dev

Código `5e1d1a60dfd3e268a9fe4acacc485147f1e944ff`, corpus `0c7ba4a8`, dataset
`d0c40532…`, executor da Prova. Execução local em 15/12/2026, Apple M4 com 24 GiB,
Python 3.15.3, Ollama 0.40.22, qwen2.5:7b-instruct Q4_K_M `845dbda0ea48`,
temperatura 0, até 350 tokens por resposta. O modelo já estava carregado após
execuções dev anteriores. Não houve aquecimento separado. Custo externo zero.
O Java é simulado por cenário. B e C usam FTS PostgreSQL local, sem busca vetorial.
Somente C usa inferência real. A amostra contém 30 casos sintéticos, 27 com intenção
rotulada. As três repetições usam os mesmos casos.

Com o banco efêmero local em DATABASE_URL e o checkout da Prova em E, os comandos
abaixo reproduzem a primeira rodada. Para as rodadas 2 e 3, use apenas C e diretórios
separados.

```sh
python evals/run_variants.py --cases "$E/cases.jsonl" --split dev --out-dir "$out" --variants A B C --c-mode live --timeout-ms 8000
python "$E/run_eval.py" --split dev --cases "$E/cases.jsonl" --predictions "$out"/dev_variants_*.jsonl --output-dir "$out" --run-id dev-1
```

| Variante | Fidelidade | Abstenção | Hit@3 | Citações válidas | Macro-F1 | Contingências | p50 / p95 / máx. em ms | F1 sem regras ou contingência (casos) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| A | 14/14 | 6/6 | 0/11 | sem medição | 0.8908 | 0/30 | 0.081 / 0.258 / 2.537 | sem medição |
| B | 14/14 | 6/6 | 11/11 | 5/5 | 0.8908 | 0/30 | 0.743 / 2.005 / 4.766 | sem medição |
| C 1 | 14/14 | 6/6 | 11/11 | 16/16 | 0.8907 | 4/30 | 1212.631 / 7952.319 / 7952.486 | 0.8535 (22) |
| C 2 | 14/14 | 6/6 | 11/11 | 17/17 | 0.8907 | 2/30 | 1528.263 / 6855.638 / 7952.18 | 0.8558 (24) |
| C 3 | 14/14 | 6/6 | 11/11 | 15/15 | 0.8907 | 3/30 | 1322.1 / 7953.456 / 7957.473 | 0.8548 (23) |

Em C, a mediana do p95 foi 7952.319 ms.
Houve 0 latências registradas acima de 8 s em 90 execuções.
As rodadas tiveram 3, 1 e 2 tempos limite excedidos nas chamadas ao modelo.
O cenário I ainda simula uma indisponibilidade em cada rodada. O caso BI-EVAL-006
preservou o motivo e recuperou a seção 3.1 v2 nas três rodadas, uma delas com contingência.
O [resumo](summary.json) separa as contagens, o suporte por classe e os tokens
informados pelo provedor. Chamadas canceladas podem não retornar uso de tokens.

A validação de citações é automática e conta apenas evidências efetivamente emitidas.
A fidelidade do executor não mede a clareza da mensagem, que pode omitir detalhes.
Não há evidência de vantagem de C em macro-F1 neste dev. As contingências afetam
a composição do subconjunto sem regras. O prazo inclui leitura, busca e inferências,
com reserva interna de até 50 ms para contingência. A latência registrada termina
na preparação da resposta. Uma thread síncrona cancelada pode concluir depois,
prolongando o encerramento do loop pelo executor.

Na execução preliminar de `a4ba1b2`, o maior tempo registrado foi
8015.463 ms. Houve concorrência no Ollama durante parte
desse ensaio. A reserva foi adicionada antes das três rodadas acima.
