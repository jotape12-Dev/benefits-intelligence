# Benefits Intelligence · domínio M2

O serviço FastAPI expõe saúde e o contrato de diagnóstico. A porta de leitura Java em
`app/integrations/java.py` é provisória e tem um fake para testes com dados
fictícios. O contrato Java está aprovado. A integração com M1 está pendente.

## Execução local

Use Python 3.15 (testado com 3.15.3), Make, Docker e Compose v2 com suporte
a `up --wait`. O Makefile prefere `docker compose` e aceita o binário
`docker-compose` em `.venv/bin` ou no PATH. Com Compose disponível no sistema,
`make up` funciona antes de `make install`. A primeira instalação precisa de rede.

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
e verifica JDK 17 e `JAVA_CLONE`. A ausência de `IOS_CLONE` gera um aviso
opcional para M7. Os testes unitários e a stack atual funcionam sem esses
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
diretas e transitivas de `requirements.lock` e `requirements-dev.lock`, com
verificação SHA-256. A imagem usa apenas o primeiro. Para renovar, use
`pip-tools==7.7.0` em um venv separado. Gere dois arquivos de entrada com
uma dependência por linha a partir de `project.dependencies` e
`dependency-groups.dev` do pyproject. Para cada um, execute
`pip-compile --generate-hashes --strip-extras --no-header --no-annotate --no-emit-index-url --no-emit-trusted-host -o <destino.lock> <entrada.in>`.
Mantenha as versões compartilhadas iguais e valide com instalação limpa.

Para executar o Python fora do Compose, ajuste `DB_HOST`, `DB_PORT`, `DB_NAME`,
`DB_USER` e `DB_PASSWORD_FILE` para um banco de testes com pgvector. A senha
fica em arquivo local. O Compose mantém o banco isolado e os padrões internos.

`make test` executa Ruff, mypy estrito e pytest. A CI local também descreve
um teste de saúde com PostgreSQL. Os alvos `seed`, `test-integration` e `demo`
falham explicitamente até existir o fluxo Java real. `eval-offline` aguarda
o conjunto de avaliação e o executor. `eval-live` permanece desabilitado.

## Contrato e limites do diagnóstico

Gere `contracts/diagnosis.openapi.json` com `.venv/bin/python -m app.export_contract`.
O teste de contrato compara o arquivo com o esquema gerado e a operação registrada.
`POST /v1/diagnoses` recebe `question`, `locale` (padrão pt-BR) e opcionalmente
`attemptId` ou `filters` com `localDate` (também aceita `date`) em AAAA-MM-DD e `amountCents` inteiro positivo.
Sem seletor, a pergunta ainda é válida. Sem adaptador injetado, a rota retorna 401 sem Bearer, 422 para entrada
inválida e 503 quando seria necessário consultar Java. Com o fake injetado,
a leitura autorizada precede a análise da pergunta e o bloqueio de segredos. Não use tokens reais.

As regras em `app/domain/rules.py` recebem somente fatos autorizados. Recusa
confirmada sem motivo permite informar apenas o estado. Sem evento, instante
ou estado confiável, a resposta se abstém. A detecção local de segredos usa
padrões conservadores e pode bloquear números legítimos ou perder formatos
desconhecidos. Não há envio ao modelo. A telemetria INFO aceita apenas ID de
correlação, duração, modo, classe de resultado e quantidade de leituras.

O orquestrador limita cada identidade autenticada por processo, com janela
móvel de 60 segundos. O prazo máximo é de oito segundos e o orçamento de três
leituras inclui autenticação e até uma repetição transitória. A lista usa
janela local convertida para UTC e filtra centavos no Python. Reenvie os
mesmos filtros com `cursor` igual a `candidatesNextCursor` enquanto
`candidatesHasMore` for verdadeiro. Uma página parcial pode não conter
correspondências. Se houver ambiguidade, confirme com o UUID em `attemptId`.
Contradição de valor ou data reconhecida solicita confirmação sem explicar.

Execute `.venv/bin/python -m pytest tests/unit/test_orchestrator.py -v` para
os cenários A–L com o fake. A suíte verifica as projeções de leitura em RULES.
I demonstra independência do modelo, sem exercitar fallback de provedor.
K usa seções sintéticas injetadas com vigência e referência permitida.
L recebe a projeção já deduplicada. Replay, débito, rollback e persistência
no Java exigem testes M1 separados.

## Adaptador HTTP Java (desligado)

`HttpJavaClient(Settings())` implementa a porta sobre os dois GETs de
`contracts/java-attempts.openapi.yaml` (cópia idêntica à aprovada em
`9cf3e42`). A origem vem de `JAVA_API_BASE_URL`, sem caminho, credenciais ou
query. HTTP simples fica restrito a destinos locais conhecidos em ambiente
local. A conexão ignora proxies do ambiente e não segue redirecionamentos.
Somente após sucesso do Java, a aplicação lê o claim `uid` para aplicar o
limite local. A autorização pertence ao Java.

Os testes usam `httpx.MockTransport` e os exemplos do contrato. O adaptador
não está registrado em `app.state.java`. A ativação aguarda a entrega do M1.
