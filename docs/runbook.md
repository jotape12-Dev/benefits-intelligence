# Operação local

## Preparar e isolar

Siga a [instalação](../README.md) em uma worktree própria. Rode `make doctor` antes de subir. Se houver conflito de portas, exporte `API_PORT` e `JAVA_PORT` livres e distintos. O padrão é Python em 18000 e Java em 18080. Os bancos não publicam portas. A primeira inicialização instala pgvector no banco Python e aplica Flyway no financeiro.

O nome do projeto Compose deriva do caminho do checkout. O volume financeiro também depende de `JAVA_API_REF` e `JAVA_DATASET`. A fila de revisões usa SQLite persistente por projeto, para instância única. Trocar apenas o dataset não limpa o painel.

Para repetir a demonstração desde o início sem perder revisões anteriores, desligue a sua stack com os mesmos parâmetros de partida. Escolha um nome novo para o projeto e mantenha o mesmo argumento em todos os comandos dessa execução.

```sh
export JAVA_DATASET=ensaio16 AI_MODE=rules
make PROJECT=ensaio16 demo-full
make PROJECT=ensaio16 down
```

Use apenas usuários fictícios. Preserve os segredos locais em `.local/` enquanto reutilizar volumes. Não copie tokens, códigos, perguntas ou extratos para logs ou relatos de falhas. O token sintético do painel fica em `.local/ops_token`. As revisões exigem justificativa e versão atual.

## Diagnóstico

```sh
curl -fsS "http://127.0.0.1:${API_PORT:-18000}/health/live"
curl -fsS "http://127.0.0.1:${API_PORT:-18000}/health/ready"
```

| Sintoma | Verificação e ação |
|---|---|
| Falta o detector | Confira `git cat-file -e '6faa597^{commit}'`. Use um clone completo da main. Não substitua o exportador pela versão da main. |
| Java não compila | Verifique JDK 17, `mvnw` e `git -C "$JAVA_API_CLONE" cat-file -e "$JAVA_API_REF^{commit}"`. Confira a rede para baixar dependências. |
| Processo ativo, prontidão 503 | Confira se subiu com `make up` e se Java e PostgreSQL estão saudáveis. A prontidão consulta pgvector e o OpenAPI do Java. `make up-python` deixa Java desligado. |
| Seed interrompido, divergente ou pendência expirada | Use outro `JAVA_DATASET` e refaça a subida e o seed. Evite repetir compras manualmente. |
| 401, 403 ou 404 no diagnóstico | Refaça o login do colaborador, confira perfil e tentativa. Objeto ausente e alheio têm a mesma resposta. Não inferir recusa. |
| 429 | Respeite `Retry-After`. A demo pode aguardar antes de consultar alternativas. |
| Painel 409 ou alerta já descartado | Recarregue o detalhe antes de revisar. Para reproduzir a fase inicial, use projeto novo. |
| Fila 503 | Confira `ENABLE_MERCHANTS`, montagem de `.local/ops` e execute `.venv/bin/python -m scripts.validate_ops --detector .local/ops/m6.jsonl`. |

## IA opcional e custo

O orçamento externo é fixado em zero. O modo padrão dispensa Ollama. Replay é simulação. Para live, use os [exports do README](../README.md#como-ligar-o-modelo-local). O prazo total de diagnóstico é limitado a oito segundos. Com o modelo frio, a primeira chamada pode expirar e a intenção vem das regras (`model_timeout`). Perguntas sem compra vinculada reservam 1,5 s para a busca de normas, então com `DIAGNOSIS_TIMEOUT_MS` perto disso ou menor elas nunca usam o modelo. O aviso `Falha de política: retrieval_timeout` indica que a própria busca estourou o prazo: em pergunta de política a resposta é 503; com compra vinculada, ela sai sem a citação.

Em live, `/health/ready` mostra `lastModelResult` do último diagnóstico concluído neste processo. Começa em `unknown`, passa a `live` quando o modelo participa ou `fallback_rules` ao retornar por regras. Esse campo não faz sondagem ativa. O status continua pronto se Java e banco estiverem disponíveis.

Procure no log da API o aviso `Contingência live para RULES`. O código `model_timeout` indica prazo, `model_unavailable` inclui configuração ou transporte indisponível e `model_fallback` cobre outros recuos. Confira autorização, modelo instalado e resolução do host Docker. O aviso `Segunda verificação falhou` indica que uma recusa do modelo foi mantida sem ser confirmada: `scope_timeout` por prazo, `scope_unavailable` por outra falha. Veja [segunda verificação](intencao-escopo.md). O aviso `Busca semântica indisponível` indica que a busca de normas caiu para a textual. A API tenta indexar de novo após um minuto. Veja [busca híbrida](busca-hibrida.md). Não abra o serviço na rede pública. Para política de saldo, confirme a pertinência da seção manualmente devido a QA-T1 e QA-T2.

Para conferir se o contêiner alcança o Ollama do host, com a stack de pé, troque `<projeto>` pelo prefixo que `docker ps` mostra:

```sh
docker exec <projeto>-api-1 python -c "import urllib.request; print(urllib.request.urlopen('http://host.docker.internal:11434/api/version', timeout=4).read())"
```

O mapeamento foi verificado só no Colima 0.10.3, onde o contêiner alcançou um servidor do Mac que escutava em `127.0.0.1`. Não foi testado em Docker Desktop, que [já resolve o nome sozinho](https://docs.docker.com/reference/cli/docker/container/run/), nem em Linux. No Docker Engine em Linux, `host-gateway` aponta por padrão para a [bridge do Docker](https://docs.docker.com/reference/cli/dockerd/). O nome deve resolver, mas um Ollama que escuta só em `127.0.0.1` não deve ser alcançado.

## Reinício e reversão

Para desativar o modelo e recriar os serviços no projeto padrão, preserve os exports de portas, referência e dataset. Para manter o painel, conserve também os exports de operações do README.

```sh
export AI_MODE=rules ENABLE_LOCAL_LIVE_MODEL=false ALLOW_OLLAMA_DOCKER_HOST=false
export OLLAMA_BASE_URL=http://127.0.0.1:11434
make up
```

Confira a prontidão e uma resposta em regras. Para reinício completo, use `make down` seguido de `make up` com a mesma configuração. Em regressão, desative a interface afetada e retorne à revisão compatível do serviço. Não reverta migrações financeiras nem apague volumes. `make down` encerra também o Java da demo. Guarde apenas os dados sintéticos necessários à reprodução.
