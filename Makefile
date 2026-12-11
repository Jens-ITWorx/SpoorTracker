# SpoorTracker — Makefile
# Gebruik: make help

.PHONY: help build up up-split down restart logs errors status \
        backend-compile backend-test frontend-check frontend-test e2e quality quality-full \
        clean deploy backup restore install install-dev api-routes build-dev build-min minify \
        release-audit smoke lint test test-local

APP_NAME   = spoortracker
COMPOSE    = docker compose
DATA_DIR   ?= ./data
BACKUP_DIR ?= ./backups
BACKUP_FILE ?=
FORCE_RESTORE ?= false
HOST       ?= localhost
PORT      ?= 1201
BASE_URL   = http://$(HOST):$(PORT)
# Direct backend URL is used by split-development diagnostics such as api-routes.
BACKEND_URL ?= http://$(HOST):8501

# ── Help ─────────────────────────────────────────────────────────
## Toon dit helpoverzicht
help:
	@echo ""
	@echo "SpoorTracker — beschikbare commando's:"
	@echo ""
	@grep -E "^##" Makefile | sed "s/## /  /"
	@echo ""

# ── Ontwikkeling / runtime ───────────────────────────────────────
## Build de geïntegreerde productie-image opnieuw
build:
	$(COMPOSE) build spoortracker

## Start de standaard geïntegreerde SpoorTracker-container
up:
	$(COMPOSE) up -d spoortracker
	@echo "✅ SpoorTracker: $(BASE_URL)"

## Start het expliciete split-profiel voor development/beheer
up-split:
	$(COMPOSE) --profile split up -d spoortracker-backend spoortracker-frontend
	@echo "✅ SpoorTracker frontend: $(BASE_URL)"
	@echo "✅ SpoorTracker backend:  $(BACKEND_URL)"

## Stop alle services
down:
	$(COMPOSE) --profile split down

## Herstart de standaard geïntegreerde container
restart:
	$(COMPOSE) restart spoortracker

## Toon live logs
logs:
	$(COMPOSE) logs -f --tail=100 spoortracker

## Toon alleen ERROR/CRITICAL logs; geen match is geen commandofout
errors:
	@$(COMPOSE) logs --tail=500 spoortracker | grep -Ei "error|exception|traceback|critical" || true

## Toon huidige container-status en health
status:
	@$(COMPOSE) ps
	@echo ""
	@curl -fsS $(BASE_URL)/health | python3 -m json.tool

# ── Kwaliteit ────────────────────────────────────────────────────
## Compileer alle backend Python-modules; elke syntaxfout faalt direct
backend-compile:
	python3 -m compileall -q spoortracker-backend/app

## Draai de volledige backend test-suite lokaal
backend-test:
	cd spoortracker-backend && python3 -m pytest -q app/tests

## Frontend lint + typecheck + production build
frontend-check:
	pnpm run lint
	pnpm run typecheck
	pnpm run build

## Frontend unit tests
frontend-test:
	pnpm test -- --run

## Browser/E2E gate
e2e:
	pnpm run test:e2e

## Snelle verplichte kwaliteitsgate zonder browserinstallatie
quality: backend-compile backend-test frontend-check frontend-test release-audit
	@echo "✅ Core quality gate geslaagd"

## Volledige geautomatiseerde applicatiegate inclusief Playwright
quality-full: quality e2e
	@echo "✅ Volledige applicatiegate geslaagd"

# Backwards-compatible alias; lint faalt nu werkelijk bij fouten.
lint: backend-compile
	pnpm run lint

# Backwards-compatible alias voor lokale backendtests.
test: backend-test

test-local: backend-test

# ── Database ─────────────────────────────────────────────────────
## Maak een consistente online backup van de persistente data
backup:
	@DATA_DIR="$(DATA_DIR)" BACKUP_DIR="$(BACKUP_DIR)" bash backup_data.sh

## Restore een gevalideerde backup via staging/swap. Stop SpoorTracker eerst.
restore:
	@test -n "$(BACKUP_FILE)" || (echo "BACKUP_FILE is verplicht, bv. make restore BACKUP_FILE=./backups/spoortracker_data_....tar.gz" >&2; exit 2)
	@BACKUP_FILE="$(BACKUP_FILE)" DATA_DIR="$(DATA_DIR)" FORCE_RESTORE="$(FORCE_RESTORE)" bash restore_data.sh

# ── Build pipeline ────────────────────────────────────────────────
## Frontend productiebuild via Vite/pnpm
build-dev:
	pnpm run build

## Alias voor oude scripts: Vite minificeert automatisch tijdens pnpm build
minify build-min: build-dev

## Draai de source/release audit
release-audit:
	python3 scripts/release_audit.py

## Smoke-test de belangrijkste endpoints via de geïntegreerde nginx/API-ingang
smoke:
	@set -e; for endpoint in /health /health/ready /api/auth/me /api/realtime/status '/api/map/live?limit=5' '/api/board/national?limit=5'; do \
	  echo "--- $$endpoint"; \
	  curl -fsS "$(BASE_URL)$$endpoint" | python3 -m json.tool >/dev/null; \
	done
	@echo "✅ Smoke endpoints bereikbaar"

## Deploy pas nadat de volledige lokale applicatiegate groen is; volg voor releases ook RELEASE_CHECKLIST.md
deploy: quality-full
	$(COMPOSE) build spoortracker
	$(COMPOSE) up -d spoortracker
	$(MAKE) smoke
	@echo "✅ Deploy klaar: $(BASE_URL)"

## Verwijder alle containers + volumes (LET OP: data gaat verloren)
clean:
	@read -p "⚠  Verwijdert containers + volumes. Doorgaan? [y/N] " ans; \
	[ "$$ans" = "y" ] && $(COMPOSE) --profile split down -v || echo "Geannuleerd."

## Installeer runtime Python dependencies lokaal
install:
	pip install -r spoortracker-backend/requirements.txt

## Installeer backend development/test dependencies lokaal
install-dev:
	pip install -r spoortracker-backend/requirements-dev.txt
	pnpm install --frozen-lockfile

## Toon alle API endpoints via de directe backend in split-development
api-routes:
	@curl -fsS $(BACKEND_URL)/openapi.json | python3 -c \
	  "import sys,json; d=json.load(sys.stdin); [print(f'{m.upper():6} {p}') for p,ms in sorted(d.get('paths',{}).items()) for m in ms]" \
	  | head -120
