export JAVA_DATASET ?= demo
export JAVA_API_REF ?= dbc956c
export JAVA_API_CLONE ?= ../beneficios-api
PY := .venv/bin/python
COMPOSE := $(shell if docker compose version >/dev/null 2>&1; then echo docker compose; elif test -x .venv/bin/docker-compose; then echo .venv/bin/docker-compose; elif command -v docker-compose >/dev/null; then echo docker-compose; fi)
PROJECT := intelligence-$(shell pwd | cksum | cut -d' ' -f1)
STACK := $(COMPOSE) -p $(PROJECT) -f compose.yaml

.PHONY: install doctor up down lint test test-db mutation-check ci seed test-integration eval-offline eval-live demo
install:
	python3 -m venv .venv
	$(PY) -m pip install --require-hashes --no-deps -r requirements.lock -r requirements-dev.lock
	$(PY) -m pip check

doctor:
	@test -x $(PY) || { echo "Execute make install antes de make doctor." >&2; exit 1; }
	PATH="$(CURDIR)/.venv/bin:$$PATH" $(PY) -m app.doctor

.local/db_password .local/ops_token:
	@mkdir -p .local
	@umask 077 && python3 -c "import secrets; open('$@', 'x').write(secrets.token_hex(32))"

.PHONY: compose-check
compose-check:
	@test -n "$(COMPOSE)" || { echo "Instale Docker Compose v2 com --wait." >&2; exit 1; }

.PHONY: up-python
up-python: compose-check .local/db_password .local/ops_token
	STACK_HEALTH_PATH=live $(STACK) up --build --wait --wait-timeout 90 db api

up: compose-check .local/db_password .local/ops_token
	python3 -m scripts.build_java
	STACK_JAVA_ENABLED=true $(STACK) up --build --wait --wait-timeout 90

down: compose-check
	$(STACK) down

lint:
	$(PY) -m ruff format --check app scripts tests
	$(PY) -m ruff check app scripts tests
	$(PY) -m mypy app scripts tests

test: lint
	$(PY) -m pytest

# PostgreSQL temporário (Docker): integração, migrações em banco limpo e paridade.
test-db:
	@test -x $(PY) || { echo "Execute make install." >&2; exit 1; }
	$(PY) -m scripts.test_db

# Mutação de fixture e de fonte no ambiente de teste; salva resultado agregado.
mutation-check:
	@test -x $(PY) || { echo "Execute make install." >&2; exit 1; }
	$(PY) -m evals.mutation_fixture_check

# Tudo o que roda sem Java, sem Ollama e sem rede além do Docker.
ci: test test-db eval-offline mutation-check

.PHONY: seed-financial test-confirmation
seed seed-financial demo test-integration test-confirmation: compose-check
	@test -x $(PY) || { echo "Execute make install." >&2; exit 1; }
	@test "$$(docker inspect -f '{{index .Config.Labels "local.java-ref"}}/{{index .Config.Labels "local.dataset"}}' "$$($(STACK) ps -q beneficios-api)")" = "$$JAVA_API_REF/$$JAVA_DATASET" || { echo "Execute make up com o mesmo commit e dataset." >&2; exit 1; }
	@$(PY) -m scripts.scenarios $@ "$$($(STACK) port beneficios-api 8080)" "$$($(STACK) port api 8000)"

eval-offline eval-live:
	@test -x $(PY) || { echo "Execute make install." >&2; exit 1; }
	$(PY) -m evals.dev $(patsubst eval-%,%,$@)

.PHONY: demo-full
demo-full: compose-check .local/db_password .local/ops_token
	@test -x $(PY) || { echo "Execute make install." >&2; exit 1; }
	sh scripts/prepare_ops.sh
	python3 -m scripts.build_java
	ENABLE_MERCHANTS=true ENABLE_STREAMING=true OPS_ALERTS_FILE=/ops-input/m6.jsonl STACK_JAVA_ENABLED=true $(STACK) up --build --wait --wait-timeout 90
	@$(PY) -m scripts.scenarios seed "$$($(STACK) port beneficios-api 8080)" "$$($(STACK) port api 8000)"
	@$(PY) -m scripts.scenarios demo "$$($(STACK) port beneficios-api 8080)" "$$($(STACK) port api 8000)"
	@$(PY) -m scripts.demo_ops before "$$($(STACK) port beneficios-api 8080)" "$$($(STACK) port api 8000)"

.PHONY: demo-ops
demo-ops: compose-check
	@$(PY) -m scripts.demo_ops "$(PHASE)" "$$($(STACK) port beneficios-api 8080)" "$$($(STACK) port api 8000)"
