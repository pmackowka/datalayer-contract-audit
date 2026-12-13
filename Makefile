# Komendy do skopiowania i wklejenia w terminalu (linia bez znaku #):
#
# Lista dostępnych skrótów
#   cd ~/Documents/dev/datalayer-contract-audit && make help
# Lint, typy i testy jednostkowe
#   cd ~/Documents/dev/datalayer-contract-audit && make check
# Scenariusze na pmdata.pl z zablokowanym GTM
#   cd ~/Documents/dev/datalayer-contract-audit && make e2e
# Audyt i raport otwierany w Chrome (macOS)
#   cd ~/Documents/dev/datalayer-contract-audit && make audit-open

.DEFAULT_GOAL := help

-include .env
export GTM_LOADER_GLOB
SHELL := /bin/bash
.PHONY: help setup lint format typecheck test check e2e e2e-headed audit audit-open open-report clean

help: ## Lista dostępnych komend
	@grep -hE '^[a-zA-Z0-9_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

setup: ## Python 3.12, .venv, zależności, chromium-headless-shell
	uv python install 3.12
	uv sync
	uv run playwright install --only-shell chromium

lint: ## ruff check + kontrola formatowania
	uv run ruff check .
	uv run ruff format --check .

format: ## ruff format + autofix
	uv run ruff format .
	uv run ruff check --fix .

typecheck: ## mypy strict
	uv run mypy

test: ## pytest z pokryciem, bez scenariuszy E2E
	uv run pytest -m "not e2e" --cov --cov-report=term-missing

check: lint typecheck test ## Pełna bramka jakości, to samo co CI

e2e: ## Scenariusze na produkcyjnym pmdata.pl (GTM zablokowany)
	uv run pytest -m e2e -s --tracing retain-on-failure

e2e-headed: ## Scenariusze w widocznym oknie, z pauzą między kliknięciami
	uv run playwright install chromium
	uv run pytest -m e2e --headed --slowmo 500

audit: ## Audyt pmdata.pl + raport reports/audit-<data>.{json,md,html}
	AUDIT_REPORT_DIR=reports uv run pytest -m e2e --tracing retain-on-failure

LATEST_REPORT = $(lastword $(sort $(wildcard reports/audit-*.html)))

audit-open: ## Audyt + raport od razu w Chrome (macOS)
	-$(MAKE) audit
	@$(MAKE) open-report

open-report: ## Otwiera najnowszy raport z reports/ w Chrome (macOS)
	@test -n "$(LATEST_REPORT)" || { echo "Brak raportu w reports/ - uruchom make audit"; exit 1; }
	@echo "Otwieram $(LATEST_REPORT)"
	@open -a "Google Chrome" "$(LATEST_REPORT)" 2>/dev/null || open "$(LATEST_REPORT)"

clean: ## Usuwa cache narzędzi i artefakty lokalne
	rm -rf .pytest_cache .mypy_cache .ruff_cache htmlcov .coverage coverage.xml test-results
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
