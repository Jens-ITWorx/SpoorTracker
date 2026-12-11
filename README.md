# SpoorTracker

Self-hosted dashboard voor het Belgische treinverkeer. SpoorTracker combineert een live netwerkkaart, routeplanning, vertrekborden, storingen, persoonlijke ritten en rapportage in één React/FastAPI-applicatie die je in één container draait.

> SpoorTracker is geen officiële NMBS/SNCB-applicatie. Externe feeds kunnen vertraagd of onbeschikbaar zijn; controleer kritieke reisinformatie altijd bij de vervoerder.

[Snel starten met Docker](#snel-starten-met-docker) · [Voorbeelden](#bekijk-de-interface) · [Databronnen](docs/data-sources.md)

![SpoorTracker-vertrekbord met voorbeeldritten, perrons en een vertraging](docs/screenshots/vertrekbord.webp)

## Bekijk de interface

Open het **vertrekbord** om per station te zien welke treinen vertrekken, op welk perron en met welke gemelde vertraging. Klik op een rit voor de details.

Gebruik de **routeplanner** om verbindingen te vergelijken. De resultaten tonen reistijd, overstappen en de dienstregelingsinformatie die op dat moment beschikbaar is.

![SpoorTracker-routeplanner met een voorbeeldverbinding tussen Leuven en Gent-Sint-Pieters](docs/screenshots/routeplanner.webp)

De screenshots tonen fictieve ritgegevens. Bronnen voor de echte dienstregeling, stations en kaart staan in de [databronnen](docs/data-sources.md).

## Mogelijkheden

- **Live kaart** – actuele treinposities, vertragingen en bronstatus op een interactieve Leaflet-kaart.
- **Routeplanner** – verbindingen met overstappen, perrons, tussenstops en betrouwbaarheidsscore.
- **Vertrekborden** – een nationaal bord en borden per station.
- **Storingen** – geografisch overzicht van actuele verstoringen.
- **Persoonlijke ritten** – ritten, favorieten, historiek en exporteerbare rapporten na aanmelden.
- **Beheer** – gebruikers, databronnen, GTFS-import, sessies en auditinformatie.
- **Optioneel** – mailimport via Microsoft 365 en rapportconcepten via een eigen Ollama-endpoint.

De interface is beschikbaar in het Nederlands, Frans en Engels, met een licht en donker thema.

## Architectuur

```text
browser
  └─ React + TypeScript + Vite (SPA)
       └─ Nginx (reverse proxy, statische bestanden)
            └─ FastAPI
                 ├─ iRail- en GTFS-integraties
                 ├─ SQLite-opslag (runtime, ritten, profielen)
                 └─ optioneel: Microsoft 365-mailimport, Ollama
```

De productie-image (`Dockerfile.unraid`) bundelt frontend, Nginx en backend in één container die als niet-rootgebruiker draait. Een split-profiel met aparte frontend- en backendcontainers blijft beschikbaar voor ontwikkeling en diagnose.

## Snel starten met Docker

Vereisten: Docker met Compose en een vrije hostpoort `1201`.

```bash
git clone https://github.com/Jens-ITWorx/SpoorTracker.git spoortracker
cd spoortracker
cp .env.example .env
```

Vul in `.env` minimaal `ADMIN_PASSWORD`, `WEBHOOK_SECRET` en `AI_ANALYSIS_SECRET` in met sterke, unieke waarden. Laat `ALLOW_INSECURE_NO_AUTH=false` staan buiten lokale tests.

```bash
docker compose up -d --build
curl http://localhost:1201/health/ready
```

Open daarna <http://localhost:1201>. Updaten doe je met `git pull` gevolgd door `docker compose up -d --build`. Gegevens worden bewaard in `./data`; kies een andere map met `SPOORTRACK_DATA_DIR_HOST`.

De container draait als gebruiker `spoortracker` (UID/GID `10001:10001`). Op Linux moet de datamap schrijfbaar zijn voor die identiteit:

```bash
sudo chown -R 10001:10001 ./data
```

Wil je een andere UID/GID, stel dan `SPOORTRACK_RUNTIME_UID` en `SPOORTRACK_RUNTIME_GID` in vóór de build. Nginx luistert binnen de container op poort `8080`; de host publiceert `1201`.

Voor Unraid zijn er een template en een redeployscript: zie [docs/unraid-single-container.md](docs/unraid-single-container.md).

## Lokaal ontwikkelen

Vereisten: Node.js 22.13+, pnpm 11.5.2+ en Python 3.12+.

**Backend**

```bash
cd spoortracker-backend
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m uvicorn app.main:app --reload --port 8501
```

**Frontend** (tweede terminal, in de projectroot)

```bash
pnpm install --frozen-lockfile
pnpm dev
```

Vite proxyt API-verkeer naar `http://127.0.0.1:8501`; pas dit aan met `VITE_PROXY_TARGET`. `make help` toont alle beschikbare Makefile-taken.

## Configuratie

[.env.example](.env.example) is de volledige, gedocumenteerde lijst. De belangrijkste groepen:

| Groep | Variabelen |
|---|---|
| Authenticatie | `ADMIN_USERNAME`, `ADMIN_PASSWORD`, `SECURE_COOKIES` |
| Webhooks en AI | `WEBHOOK_SECRET`, `AI_ANALYSIS_SECRET`, `AI_PROVIDER`, `OLLAMA_BASE_URL`, `OLLAMA_MODEL` |
| Runtime | `SPOORTRACK_DATA_DIR`, `POLL_INTERVAL`, `ENABLE_RATE_LIMIT` |
| Browsergrenzen | `CORS_ORIGINS`, `VITE_API_BASE`, `VITE_WS_URL` |
| Microsoft 365-mailimport | `TENANT_ID`, `CLIENT_ID`, `CLIENT_SECRET`, `USER_EMAIL`, `MAIL_IMPORT_USER_ID` |
| GTFS | `GTFS_FEED_PATH`, `GTFS_FEED_URL` |
| Kaarttegels | `VITE_MAP_TILE_URL`, `VITE_MAP_ATTRIBUTION_TEXT`, `VITE_MAP_ATTRIBUTION_URL` |

De standaard OpenStreetMap-tegels zijn bedoeld voor ontwikkeling en beperkte evaluatie. Kies voor productie een passende tileprovider, volg diens gebruiksvoorwaarden en houd de attributie zichtbaar. Zie [docs/data-sources.md](docs/data-sources.md).

## Tests en kwaliteitscontrole

```bash
# Frontend
pnpm run typecheck
pnpm run lint
pnpm exec vitest run
pnpm run build
pnpm run test:e2e        # Playwright; start zelf een tijdelijke backend

# Backend
cd spoortracker-backend
python -m compileall -q app
python -m pytest -q app/tests

# Repository
python scripts/release_audit.py
```

CI draait dezelfde stappen op elke pull request. De volledige releaseprocedure, inclusief dependency-, secret- en containerscans, staat in [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md).

## Projectstructuur

```text
.
├── src/                    React-frontend (pagina's, componenten, API-client)
├── tests/e2e/              Playwright-browsertests
├── public/                 Statische assets, service worker en manifest
├── spoortracker-backend/
│   ├── app/                FastAPI-applicatie
│   │   ├── routers/        HTTP-endpoints
│   │   ├── services/       Domeinlogica (planner, stats, stations, ...)
│   │   ├── repositories/   SQL-queries
│   │   ├── integrations/   iRail-, HTTP- en AI-clients
│   │   ├── jobs/           Achtergrondtaken (polling, GTFS, onderhoud)
│   │   └── tests/          Pytest-suite
│   └── data/               Lokale runtime-data (niet in Git)
├── scripts/                Release-, backup- en deploymenthulpmiddelen
├── unraid/                 Unraid-template
└── docs/                   Technische documentatie
```

## Documentatie

| Document | Inhoud |
|---|---|
| [docs/api-reference.md](docs/api-reference.md) | Endpoints, routers en integratieregels |
| [docs/backend-data-contracts.md](docs/backend-data-contracts.md) | Invarianten voor live-tellingen, vertragingen en rapportage |
| [docs/design-system.md](docs/design-system.md) | Semantische tokens, componenten en app-shell |
| [docs/data-sources.md](docs/data-sources.md) | Externe databronnen en attributie |
| [docs/unraid-single-container.md](docs/unraid-single-container.md) | Installatie op Unraid |
| [docs/PRIVACY_BOUNDARY.md](docs/PRIVACY_BOUNDARY.md) | Welke gegevens wel en niet in de repository horen |
| [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md) | Releaseprocedure |
| [CHANGELOG.md](CHANGELOG.md) | Wijzigingslog |

## Data, privacy en beveiliging

Runtime-databases, exports, logs en `.env`-bestanden horen niet in Git en worden door `.gitignore` uitgesloten. Ingesloten referentiedata en hun licenties staan in [docs/data-sources.md](docs/data-sources.md) en [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

Meld kwetsbaarheden niet via een openbaar issue maar volgens [SECURITY.md](SECURITY.md).

## Licentie en bijdragen

De eigen broncode is beschikbaar onder de [MIT-licentie](LICENSE). Zie [CONTRIBUTING.md](CONTRIBUTING.md) voor hoe je bijdraagt. Iconen en merktekens vallen niet onder de broncodelicentie; zie [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
