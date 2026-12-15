PY := .venv/bin/python
COMPOSE := $(shell if test -x .venv/bin/docker-compose; then echo .venv/bin/docker-compose; elif command -v docker-compose >/dev/null; then echo docker-compose; else echo docker compose; fi)
PROJECT := intelligence-$(shell pwd | cksum | cut -d' ' -f1)
STACK := $(COMPOSE) -p $(PROJECT) -f compose.yaml

.PHONY: install doctor up down test seed test-integration eval-offline eval-live demo
install:
	python3 -m venv .venv
	$(PY) -m pip install --no-deps -r requirements.lock
	$(PY) -m pip check

doctor:
	PATH="$(CURDIR)/.venv/bin:$$PATH" $(PY) -m app.doctor

.local/db_password:
	@mkdir -p .local
	@umask 077 && $(PY) -c "import secrets; open('$@', 'x').write(secrets.token_hex(32))"

up: .local/db_password
	$(STACK) up --build --wait --wait-timeout 90

down:
	$(STACK) down

test:
	$(PY) -m ruff format --check app tests
	$(PY) -m ruff check app tests
	$(PY) -m mypy app tests
	$(PY) -m pytest

seed test-integration eval-offline eval-live demo:
	@echo "$@ indisponível neste scaffold. Consulte README.md." >&2
	@exit 1
