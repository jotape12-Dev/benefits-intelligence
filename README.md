# Benefits Intelligence · domínio M2

O serviço FastAPI expõe saúde e o contrato de diagnóstico. A porta de leitura Java em
`app/integrations/java.py` é provisória e tem um fake para testes com dados
fictícios. O contrato Java, o adaptador HTTP e o fluxo completo estão pendentes.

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

## Contrato e limites do diagnóstico

Gere `contracts/diagnosis.openapi.json` com `.venv/bin/python -m app.export_contract`.
O teste de contrato compara o arquivo com o esquema gerado e a operação registrada.
`POST /v1/diagnoses` recebe `question`, `locale` (padrão pt-BR) e opcionalmente
`attemptId` ou `filters` com `date` local em AAAA-MM-DD e `amountCents` inteiro positivo.
Sem seletor, a pergunta ainda é válida. Até existir autorização Java, a rota
retorna 401 sem Bearer, 422 para entrada inválida ou sensível e 503 quando
seria necessário consultar Java. Não use tokens reais.

As regras em `app/domain/rules.py` recebem somente fatos autorizados. Recusa
confirmada sem motivo permite informar apenas o estado. Sem evento, instante
ou estado confiável, a resposta se abstém. A detecção local de segredos usa
padrões conservadores e pode bloquear números legítimos ou perder formatos
desconhecidos. Não há envio ao modelo. A telemetria INFO aceita apenas ID de
correlação, duração, modo, classe de resultado e quantidade de leituras.

Na integração futura, aplicar `app.state.limiter.allow` à identidade validada
pelo Java. A janela de 60 segundos vale por processo. Envolver a operação
assíncrona em `within_deadline` com `diagnosis_timeout_ms` (teto de oito segundos)
e usar o mesmo `ReadBudget` para todas as leituras. O limite de três inclui
uma única repetição possível após timeout, erro de conexão ou HTTP 502/503/504.
Estes componentes são exercitados isoladamente até a integração.
