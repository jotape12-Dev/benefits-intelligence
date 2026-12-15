PY := .venv/bin/python
COMPOSE := $(shell if docker compose version >/dev/null 2>&1; then echo docker compose; elif test -x .venv/bin/docker-compose; then echo .venv/bin/docker-compose; elif command -v docker-compose >/dev/null; then echo docker-compose; fi)
PROJECT := intelligence-$(shell pwd | cksum | cut -d' ' -f1)
STACK := $(COMPOSE) -p $(PROJECT) -f compose.yaml

.PHONY: install doctor up down test seed test-integration eval-offline eval-live demo
install:
	python3 -m venv .venv
	$(PY) -m pip install --require-hashes --no-deps -r requirements.lock -r requirements-dev.lock
	$(PY) -m pip check

doctor:
	@test -x $(PY) || { echo "Execute make install antes de make doctor." >&2; exit 1; }
	PATH="$(CURDIR)/.venv/bin:$$PATH" $(PY) -m app.doctor

.local/db_password:
	@mkdir -p .local
	@umask 077 && python3 -c "import secrets; open('$@', 'x').write(secrets.token_hex(32))"

.PHONY: compose-check
compose-check:
	@test -n "$(COMPOSE)" || { echo "Instale Docker Compose v2 com --wait." >&2; exit 1; }

up: compose-check .local/db_password
	$(STACK) up --build --wait --wait-timeout 90

down: compose-check
	$(STACK) down

test:
	$(PY) -m ruff format --check app tests
	$(PY) -m ruff check app tests
	$(PY) -m mypy app tests
	$(PY) -m pytest

seed test-integration eval-offline eval-live demo:
	@echo "$@ indisponível neste scaffold. Consulte README.md." >&2
	@exit 1
