# GoalForecast developer commands. `make help` lists them.
PY ?= .venv/bin/python
export MPLCONFIGDIR ?= $(CURDIR)/.cache/matplotlib

.DEFAULT_GOAL := help
.PHONY: help venv install download backtest train models serve test test-fast lint frontend-install frontend-dev frontend-build docker-up docker-down clean

help:  ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-16s %s\n", $$1, $$2}'

venv:  ## Create the local virtualenv (.venv, gitignored)
	python3.12 -m venv .venv

install: ## Install pinned runtime + dev dependencies into .venv
	$(PY) -m pip install -r requirements-dev.txt ruff
	$(PY) -m pip install --no-deps -e .

download:  ## Download and cache all public data (football-data.co.uk, nflverse)
	$(PY) -m goalforecast download

backtest:  ## Walk-forward backtests for both sports -> reports/
	$(PY) -m goalforecast backtest --sport all

train:  ## Fit final models on all completed matches and register them
	$(PY) -m goalforecast train --sport all

models:  ## List registered model versions
	$(PY) -m goalforecast models

serve:  ## Run the API on http://127.0.0.1:8000 (docs at /docs)
	$(PY) -m goalforecast serve --port 8000

test:  ## Full test suite (unit, leakage, API); no network needed
	$(PY) -m pytest

lint:  ## Lint the Python package and the frontend
	$(PY) -m ruff check goalforecast tests
	npm run lint

frontend-install:  ## Install frontend dependencies
	npm ci

frontend-dev:  ## Run the React app on http://localhost:5173 against the local API
	VITE_API_URL=http://127.0.0.1:8000 npm run dev

frontend-build:  ## Production build of the React app
	npm run build

docker-up:  ## Download, train and serve everything with Docker Compose
	docker compose up --build

docker-down:  ## Stop the Compose stack
	docker compose down

clean:  ## Remove caches (keeps data/ and models/)
	rm -rf .pytest_cache .ruff_cache .cache dist
	find . -name __pycache__ -type d -prune -not -path './node_modules/*' -not -path './.venv/*' -exec rm -rf {} +
