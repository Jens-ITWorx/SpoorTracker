# SpoorTracker release checklist

Gebruik deze checklist voor elke release/full zip. De release is pas klaar als elke beschikbare stap groen is of expliciet als `ENVIRONMENT BLOCKED` is genoteerd.

## 1. Source hygiene

```bash
python scripts/release_audit.py
```

De audit controleert onder meer:

- geen `dist/`, tracked/niet-genegeerde `.env`, runtime logs, SQLite DB's,
  pycache of oude shadow-backends in de distributiebron;
- geen hardcoded LAN backendtarget in repo-defaults;
- geen duplicate FastAPI method/path routes;
- smoke op kritieke backend endpoints via FastAPI TestClient.

Maak een source/full zip uitsluitend vanuit een reviewed Git-commit met
`git archive`. Archiveer nooit de
werkspacemap rechtstreeks: een lokaal genegeerde `.env` mag voor runtime
aanwezig zijn, maar hoort nooit in een distributie-artifact.

## 2. Backend

```bash
pip install -r spoortracker-backend/requirements-dev.txt
pip check
cd spoortracker-backend
python -m compileall -q app
python -m pytest -q app/tests
cd ..
```

De backendtestset bevat ook regressiegates voor user-ownership, gehashte sessies, readiness, database-startupguards, mailimportownership en backup→restore.

## 3. Frontend

```bash
pnpm install --frozen-lockfile
pnpm run lint
pnpm run typecheck
pnpm run build
pnpm test -- --run
rm -rf dist
```

`dist/` en de geconfigureerde Vite-buildmap `.vite-build/` zijn buildoutput en
mogen niet in een source/full zip blijven staan. `cleanup_artifacts.py` en
`release_audit.py` verwijderen beide mappen.

## 4. E2E/browser-smoke

```bash
pnpm exec playwright install chromium
pnpm run test:e2e
```

De smoke-suite maakt één echte adminsessie aan voor afgeschermde routes en accepteert een loginredirect niet als route-succes. De Playwright-webserver bouwt eerst de production Vite-artifact en serveert die via `vite preview`, zodat CI geen source-tree watcher nodig heeft en de browser hetzelfde artifactpad test dat wordt gebouwd voor productie.

`tests/e2e/stitch-responsive-visual.pw.ts` controleert light/dark screenshots, zichtbare shellnavigatie en root-overflow op 1440×900, 1280×800, 1024×768, 768×1024 en 390×844.

De Playwright-config gebruikt standaard:

- backend: `127.0.0.1:18501`;
- frontend: `127.0.0.1:18080`;
- tijdelijke runtime data via `SPOORTRACK_DATA_DIR` buiten de repo;
- backend readiness via `/health/ready`.

Bij lokale poortconflicten kun je overschrijven:

```bash
E2E_BACKEND_PORT=28501 E2E_FRONTEND_PORT=28080 pnpm run test:e2e
```

## 5. Docker

Maak voor een lokale check een tijdelijk env-bestand op basis van `.env.example` met sterke testsecrets. De root `docker-compose.yml` bouwt de primaire service zelf uit `Dockerfile.unraid` en leest `.env`.

```bash
cp /absoluut/pad/naar/rc.env .env
export SPOORTRACK_IMAGE=spoortracker:rc
export SPOORTRACK_DATA_DIR_HOST=/absoluut/pad/naar/lege-testdatamap
docker compose config --quiet
docker compose build spoortracker
trivy image --scanners vuln --severity HIGH,CRITICAL --exit-code 1 "$SPOORTRACK_IMAGE"
docker compose up -d spoortracker
```

Bouw ook de twee images uit het split-profiel:

```bash
docker compose --profile split build spoortracker-backend spoortracker-frontend
```

Controleer dat alle drie de images een niet-lege, niet-root
`Config.User` hebben. De single-container en frontend blijven extern via
hostpoort `1201` bereikbaar, terwijl Nginx intern op poort `8080` luistert.
Een Linux bind-mount voor `/data` moet schrijfbaar zijn voor de geconfigureerde
`SPOORTRACK_RUNTIME_UID:SPOORTRACK_RUNTIME_GID` (standaard `10001:10001`).

Smoke daarna minimaal:

- `http://localhost:1201/health`
- `http://localhost:1201/health/ready`
- `http://localhost:1201/api/auth/me`
- `http://localhost:1201/api/realtime/status`
- `http://localhost:1201/api/map/live?limit=5`

`/health/live` is alleen liveness. `/health/ready` controleert onder meer de persistente datamap en TrainDB en is de container/startup-gate.

## 6. Supply-chain en publicatiebeveiliging

Voer secret-, dependency- en filesystemscans uit met actuele databases:

```bash
gitleaks dir . --redact --no-banner
gitleaks git . --redact --no-banner
pnpm audit --audit-level=high
python -m pip_audit -r requirements.txt --progress-spinner off
python -m pip_audit -r spoortracker-backend/requirements.txt --progress-spinner off
trivy fs --scanners vuln,secret,misconfig --severity HIGH,CRITICAL --exit-code 1 .
trivy fs --format cyclonedx --output sbom.cdx.json .
```

De gate vereist nul bevestigde secrets en nul bereikbare high/critical kwetsbaarheden. Scannerzichtbare lagere bevindingen krijgen een gedocumenteerde reachability-analyse, eigenaar en vervaldatum; een major upgrade wordt niet stilzwijgend geforceerd. `sbom.cdx.json` is een release-artifact en blijft buiten Git.

Controleer vóór iedere publicatie bovendien `SECURITY.md`, `THIRD_PARTY_NOTICES.md`, assetrechten en de geschiedenis-/privacy-analyse. De afwezigheid van een gekozen projectlicentie is een harde eigenaar-stopgate.

## 7. Backup en restore-proof

Maak vóór risicovolle data- of schemaupgrades een consistente backup:

```bash
make backup DATA_DIR=/pad/naar/data BACKUP_DIR=/pad/naar/backups
```

Een restore weigert standaard een niet-lege doelmap. Stop SpoorTracker eerst. Test of voer daarna gecontroleerd uit:

```bash
make restore \
  BACKUP_FILE=/pad/naar/backups/spoortracker_data_YYYYMMDD_HHMMSS.tar.gz \
  DATA_DIR=/pad/naar/data \
  FORCE_RESTORE=true
```

`backup_data.sh` weigert symlinks en een backupdoel binnen de datamap. `restore_data.sh` valideert archivepaden, weigert links/apparaten/FIFO's en dubbele paden, begrenst aantallen en uitgepakte bytes, draait `PRAGMA integrity_check` op elke SQLite-database en gebruikt een staging/swap. Bij een geforceerde restore blijft de vorige datamap als `.pre_restore_<timestamp>` (of een collisionvrije variant met numeriek achtervoegsel) beschikbaar voor rollback.

## 8. Handmatige browsercontrole

Controleer minimaal:

- Dashboard
- Live kaart + laag/filterpaneel
- Stations + detailpaneel
- Nationaal vertrekbord
- Routeplanner: vertrek en aankomstmodus
- GTFS/Datahub als administrator
- Personal/Trips + ritdetaildrawer
- Reports na aanmelden
- Admin/Settings
- mobiel ±390px en desktop 1366x768

Let op horizontale overflow, dubbele headers, console errors, lege staten en onduidelijke bronproblemen.

## Mailimport ownership

Microsoft 365-mailimport schrijft uitsluitend naar de canonieke user-scoped persoonlijke ritten. In een multi-userinstallatie configureer je `MAIL_IMPORT_USER_ID`. Zonder die variabele moet `USER_EMAIL` exact overeenkomen met het e-mailadres van één actief SpoorTracker-account; alleen in een echte single-userinstallatie is de enige actieve gebruiker een geldige fallback. Ambiguïteit schakelt de poller fail-closed uit.

## Package-manager hygiene

- Deze repo is pnpm-only. Gebruik `pnpm install --frozen-lockfile`.
- Python runtime- en testdependencies zijn top-level gepind; CI voert `pip check` uit.
- `package-lock.json` hoort niet in de source tree.
- `pnpm-workspace.yaml` moet project-specifiek blijven en geen generieke Dyad allowBuilds bevatten.

## Artifact cleanup

Voor of na lokale validatie kun je generated output opruimen met:

```bash
python scripts/cleanup_artifacts.py
python scripts/release_audit.py
```

`release_audit.py` voert deze cleanup ook zelf uit, zodat de audit na pytest/compileall nog standalone bruikbaar blijft.

## Release governance

De Gitea branch-CI valideert frontend, backend en browser-E2E. De PR-workflow
bouwt en scant daarnaast `Dockerfile.unraid`. Controleer vóór release de
applicatiegate en de overige supply-chain-, container-runtime-, licentie- en
assetgates hierboven. Deploy daarna met `docker compose up -d --build` of op
Unraid met `scripts/unraid_redeploy.sh`, en verifieer de actieve revisie via
`/health/ready`.

Branch protection op `main` blijft daarnaast een repository-instelling en hoort enabled te zijn zodra de Gitea-beheerlaag dit afdwingbaar maakt.

