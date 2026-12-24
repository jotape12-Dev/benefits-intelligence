export JAVA_DATASET ?= demo
export JAVA_API_REF ?= 255ae57b5ef345d0ab5d5aac2eca40c20decfc97
export JAVA_API_CLONE ?= .local/java
PYTHON ?= python3
PY := .venv/bin/python
COMPOSE := $(shell if docker compose version >/dev/null 2>&1; then echo docker compose; elif test -x .venv/bin/docker-compose; then echo .venv/bin/docker-compose; elif command -v docker-compose >/dev/null; then echo docker-compose; fi)
PROJECT := intelligence-$(shell pwd | cksum | cut -d' ' -f1)
STACK := $(COMPOSE) -p $(PROJECT) -f compose.yaml

.PHONY: install doctor up down lint test test-db mutation-check ci seed test-integration eval-offline eval-live demo
install:
	$(PYTHON) -m venv .venv
	$(PY) -m pip install --require-hashes --no-deps -r requirements.lock -r requirements-dev.lock
	$(PY) -m pip check

doctor:
	@test -x $(PY) || { echo "Execute make install antes de make doctor." >&2; exit 1; }
	PATH="$(CURDIR)/.venv/bin:$$PATH" $(PY) -m app.doctor

.local/db_password .local/ops_token .local/operacao_token .local/report_key:
	@mkdir -p .local
	@umask 077 && python3 -c "import secrets; open('$@', 'x').write(secrets.token_hex(32))"

.PHONY: compose-check
compose-check:
	@test -n "$(COMPOSE)" || { echo "Instale Docker Compose v2 com --wait." >&2; exit 1; }

.PHONY: up-python
up-python: compose-check .local/db_password .local/ops_token
	$(STACK) up --wait --wait-timeout 90 db
	STACK_HEALTH_PATH=live $(STACK) up --no-deps --build --wait --wait-timeout 90 api

up: compose-check .local/db_password .local/ops_token
	$(PY) -m scripts.build_java
	STACK_JAVA_ENABLED=true $(STACK) up --build --wait --wait-timeout 300

down: compose-check
	$(STACK) down

# make down preserva os volumes. Este alvo apaga os relatos do app e as revisões do painel.
.PHONY: apagar-relatos
apagar-relatos: down
	@if docker volume inspect $(PROJECT)_ops_data >/dev/null 2>&1; then docker volume rm $(PROJECT)_ops_data; else echo "Nada a apagar."; fi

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

# Mutação do leitor Java (sem Docker) e, em seguida, de fixture e de fonte; esta salva resultado.
mutation-check:
	@test -x $(PY) || { echo "Execute make install." >&2; exit 1; }
	$(PY) -m evals.reader_mutation_check
	$(PY) -m evals.mutation_fixture_check

# Tudo o que roda sem Java, sem Ollama e sem rede além do Docker.
ci: test test-db eval-offline mutation-check

.PHONY: seed-financial test-confirmation
seed seed-financial test-integration test-confirmation: compose-check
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
	$(PY) -m scripts.build_java
	ENABLE_MERCHANTS=true ENABLE_STREAMING=true OPS_ALERTS_FILE=/ops-input/m6.jsonl STACK_JAVA_ENABLED=true $(STACK) up --build --wait --wait-timeout 300
	@$(PY) -m scripts.scenarios seed "$$($(STACK) port beneficios-api 8080)" "$$($(STACK) port api 8000)"
	@$(PY) -m scripts.scenarios demo "$$($(STACK) port beneficios-api 8080)" "$$($(STACK) port api 8000)"
	@$(PY) -m scripts.demo_ops before "$$($(STACK) port beneficios-api 8080)" "$$($(STACK) port api 8000)"

# Recusas feitas no Java local viram alerta no painel. Dataset e volume próprios, sem tocar os da demo.
.PHONY: demo-ciclo-full
demo-ciclo-full: CICLO = $(STACK) -f compose.ciclo.yaml
demo-ciclo-full: compose-check .local/db_password .local/ops_token .local/operacao_token .local/report_key
	@test -x $(PY) || { echo "Execute make install." >&2; exit 1; }
	@mkdir -p .local/ops
	$(PY) -m scripts.build_java
	STACK_JAVA_ENABLED=true $(CICLO) up --build --wait --wait-timeout 300
	@$(PY) -m scripts.demo_ciclo "$$($(CICLO) port beneficios-api 8080)" "$$($(CICLO) port api 8000)"

.PHONY: demo-ops
demo-ops: compose-check
	@$(PY) -m scripts.demo_ops "$(PHASE)" "$$($(STACK) port beneficios-api 8080)" "$$($(STACK) port api 8000)"

.PHONY: demo demo-local demo-ios demo-ciclo
demo-ciclo:
	@command -v python3 >/dev/null 2>&1 || { echo "Falta python3. Instale Python 3.15 com venv/pip e inclua-o no PATH." >&2; exit 1; }
	python3 scripts/demo_local.py --ciclo

demo-ios: export JAVA_PORT ?= 8080
demo demo-local demo-ios:
	@command -v python3 >/dev/null 2>&1 || { echo "Falta python3. Instale Python 3.15 com venv/pip e inclua-o no PATH." >&2; exit 1; }
	python3 scripts/demo_local.py
