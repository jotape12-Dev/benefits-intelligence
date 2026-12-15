# Benefits Intelligence · scaffold M2

O serviço FastAPI expõe somente saúde. A porta de leitura Java em
`app/integrations/java.py` é provisória e tem um fake para testes com dados
fictícios. O contrato Java, o adaptador HTTP e o diagnóstico estão pendentes.

## Execução local

Use Python 3.15 (testado com 3.15.3), Make, Docker e Compose v2 com suporte
a `up --wait`. O Makefile aceita o plugin ou o binário `docker-compose` no
PATH ou em `.venv/bin`. A primeira instalação precisa de rede.

```sh
make install
# Opcional em checkout novo, para personalizar a configuração
cp -n .env.example .env
make doctor
make test
make up
curl -i http://127.0.0.1:18000/health/live
curl -i http://127.0.0.1:18000/health/ready
make down
```

Execute `doctor` antes de iniciar. Ele exige a porta local `API_PORT` livre
e também verifica JDK 17 e os clones `JAVA_CLONE` e `IOS_CLONE` para o futuro
fluxo completo. Os testes unitários e a stack atual funcionam sem esses
clones ou JDK. Ajuste a porta dos exemplos se mudar `API_PORT`. As variáveis
do processo têm precedência sobre `.env`. Apenas `AI_MODE=rules` e orçamento
externo zero são aceitos. Não há chamadas ao Java ou a provedores.

O projeto Compose deriva do caminho do checkout. O banco PostgreSQL 16 fica
na rede interna, sem porta publicada. A senha aleatória em `.local/db_password`
deve ser preservada junto com o volume. No primeiro boot do volume vazio,
`migrations/001_vector.sql` habilita pgvector. Ainda não há migrações incrementais.
O alvo `up` aguarda a prontidão da API. `live` indica processo ativo e `ready`
executa uma consulta vetorial, com HTTP 503 em caso de indisponibilidade.
`down` preserva o volume. Use os alvos Make para manter o mesmo projeto Compose.

## Verificação

`make install` cria o venv com `python3 -m venv .venv` e instala as versões
diretas e transitivas de `requirements.lock`. Para renovar o lock, use um venv
novo e instale as dependências de `project.dependencies` e `dependency-groups.dev`
do pyproject, depois execute `python -m pip freeze > requirements.lock` e valide
em ambiente limpo. A imagem local inclui as ferramentas de teste do mesmo lock.

`make test` executa Ruff, mypy estrito e pytest. A CI local também descreve
um teste de saúde com PostgreSQL. Os alvos `seed`, `test-integration` e `demo`
falham explicitamente até existir o fluxo Java real. `eval-offline` aguarda
o conjunto de avaliação e o executor. `eval-live` permanece desabilitado.
