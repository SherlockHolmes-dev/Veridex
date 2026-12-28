.PHONY: help setup migrate dev-api dev-worker dev-web test test-api test-web lint build clean benchmark smoke

PYTHON ?= /opt/homebrew/bin/python3.13
VENV := api/.venv
VENV_PY := $(VENV)/bin/python
VENV_PIP := $(VENV)/bin/pip

help:
	@echo "Veridex local commands (FREE TOOLS ONLY):"
	@echo "  make setup       Create Python venv, install API & web dependencies"
	@echo "  make migrate     Apply Supabase SQL migrations locally (requires Supabase CLI)"
	@echo "  make dev-api     Run FastAPI server on http://127.0.0.1:8000"
	@echo "  make dev-worker  Run background evaluation worker"
	@echo "  make dev-web     Run Vite dev server on http://127.0.0.1:5173"
	@echo "  make test        Run API + web tests"
	@echo "  make lint        Run ruff + tsc typecheck"
	@echo "  make build       Build web/dist for single-origin serving"
	@echo "  make smoke       Run local smoke test against /health"
	@echo "  make benchmark   Run 10-row and 100-row benchmark harness"
	@echo "  make clean       Remove runtime data, caches, and build outputs"

setup:
	$(PYTHON) -m venv $(VENV)
	$(VENV_PIP) install -r api/requirements.txt
	$(VENV_PIP) install -e api
	cd web && npm install

migrate:
	supabase db push --local

dev-api:
	PYTHONPATH=api/src $(VENV_PY) -m uvicorn veridex_api.main:app --host 127.0.0.1 --port 8000 --reload

dev-worker:
	PYTHONPATH=api/src $(VENV_PY) -m veridex_api.worker

dev-web:
	cd web && npm run dev

test: test-api test-web

test-api:
	cd api && VERIDEX_ENV=test VERIDEX_MODEL_MODE=demo_fixture PYTHONPATH=src .venv/bin/pytest

test-web:
	cd web && npm test

lint:
	cd api && .venv/bin/ruff check src tests
	cd web && npm run typecheck

build:
	cd web && npm run build

smoke:
	PYTHONPATH=api/src $(VENV_PY) scripts/smoke_test.py

benchmark:
	PYTHONPATH=api/src $(VENV_PY) scripts/benchmark.py --rows 10

clean:
	rm -rf web/dist data/ tmp/ .veridex_runtime/ api/.pytest_cache api/.ruff_cache
	find api -type d -name __pycache__ -exec rm -rf {} +
