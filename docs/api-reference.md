# SpoorTracker Backend API Reference

Deze documentatie beschrijft de **actieve backend API** van de huidige build.
Gebruik dit document als bron van waarheid voor frontendintegratie, endpoint discovery en realtime wiring.

## Actieve routers

De actieve routerset wordt centraal geregistreerd in `app/core/router_registry.py`.

Actief:
- `auth`
- `stations`
- `trains`
- `stats`
- `planner`
- `trips`
- `personal`
- `admin`
- `map`
- `realtime`
- `user`
- `dashboard`
- `compat`
- `reference`

Aanwezig maar niet geregistreerd:
- `analytics`: alternatieve analytics-endpoints, niet opgenomen in `ACTIVE_ROUTERS`.

## Algemene integratieregels

- HTTP-endpoints geven in veel gevallen een `meta/data/error`-structuur terug, vooral bij realtime- en nieuwere endpoints.
- Oudere endpoints kunnen nog domeinspecifieke payloads direct teruggeven. Breek deze niet frontend-side zonder per endpoint te kijken.
- Voor realtime discovery gebruik je **eerst** `GET /api/realtime/capabilities` als die endpoint aanwezig is in jouw build. Als die niet aanwezig is, gebruik dan onderstaande vaste paden.
- Voor live transport:
  1. probeer WebSocket
  2. fallback naar SSE
  3. gebruik HTTP snapshot als initiële of herstelbare basis

## Realtime integratie

### Snapshot
- `GET /api/realtime/map`

Gebruik dit voor:
- initial load
- recovery na disconnect
- fallback als live transport faalt

### Status
- `GET /api/realtime/status`
- `GET /api/realtime/observability`

Geeft runtime-informatie zoals:
- of realtime actief is
- interval
- aantal verbindingen
- laatste snapshot status

### Server-Sent Events
- `GET /api/realtime/events`

Mogelijke event-types:
- `snapshot`
- `heartbeat`
- `error`

### WebSocket
Ondersteunde paden:
- `WS /api/realtime/ws`
- `WS /ws/live-trains`
- `WS /api/ws/live-trains`

Berichten:
- `snapshot` — volledige snapshot payload
- `heartbeat` — keepalive zonder nieuwe snapshot

Frontend-aanpak:
- verbind eerst via WebSocket
- negeer heartbeats of gebruik ze als keepalive
- fallback naar SSE als WebSocket niet lukt
- gebruik `/api/realtime/map` voor eerste state of recovery

## Endpointcatalogus per domein

### Auth
- `POST /api/auth/login`
- `POST /api/auth/logout`
- `GET /api/auth/me`
- `POST /api/auth/change-password`
- `POST /webhook/mail`

Deployment: nginx proxyt `/webhook/` naar de backend; de interne mailpoller gebruikt `WEBHOOK_URL` of standaard `http://127.0.0.1:8501/webhook/mail`.

Belangrijk voor frontend:
- auth gebruikt server-side sessies/cookies
- `/api/auth/me` is de snelste manier om huidige authstatus te bepalen

### Stations / liveboard / kaart
- `GET /api/liveboard`
- `GET /api/stations`
- `GET /api/board/national`
- `GET /api/stations-list`
- `GET /api/station-info`
- `GET /api/station-page`
- `GET /api/station-search`
- `GET /api/vehicle/{service_id}`
- `GET /api/belgium-border`
- `GET /api/all-vehicles`
- `GET /api/map/live`
- `GET /api/map/train/{vehicle_id}`
- `GET /api/composition/{train_id}`

Gebruik:
- nationaal vertrekbord: `/api/board/national`
- station autocomplete/search: `/api/station-search`
- kaartfeed: `/api/map/live` of realtime snapshot
- detail van actieve rit: `/api/map/train/{vehicle_id}` of `/api/vehicle/{service_id}`

### Trains
- `GET /api/train-insights/{service_id}`
- `GET /api/train-page/{service_id}`
- `GET /api/delay-propagation`
- `GET /api/occupancy-stats`
- `GET /api/platform-intelligence`
- `GET /api/predict`
- `GET /api/explain-route`
- `GET /api/train-intelligence-deep`

Gebruik:
- train detail page: `/api/train-page/{service_id}`
- richer analytics/intelligence: `/api/train-intelligence-deep`

### Stats / analytics
- `GET /api/network-stats`
- `GET /api/daily-aggregates`
- `POST /api/daily-aggregates/rebuild`
- `GET /api/reliability`
- `GET /api/route-insights`
- `GET /api/dashboard`
- `GET /api/stats/daily`
- `GET /api/stats/routes`
- `GET /api/stats/platform-changes`
- `GET /api/stats/alerts`
- `GET /api/stats/occupancy`
- `GET /api/analytics`
- `POST /api/admin/compute-stats`
- `GET /api/couplings`
- `GET /api/disturbances`
- `GET /api/rapport/typed`
- `GET /api/rapport`
- `GET /api/reports/network`
- `GET /api/reports/station`
- `GET /api/reports/route`
- `GET /api/reports/personal`
- `GET /api/reports/delays`
- `GET /api/reports/train-types`

Gebruik:
- dashboarddata: `/api/dashboard`
- netwerk/overzicht: `/api/network-stats`
- analytics views: `/api/analytics`
- expliciete rapporttypes: `/api/reports/network`, `/api/reports/station`, `/api/reports/route`, `/api/reports/personal`, `/api/reports/delays`, `/api/reports/train-types`
- legacy rapportcompatibiliteit: `/api/rapport`
- storingen: `/api/disturbances`

### Planner
- `GET /api/route-prediction`
- `GET /api/planner/guide`
- `GET /api/connections`

Gebruik:
- routeplanning: `/api/connections`
- begeleid advies / UI helper: `/api/planner/guide`
- prediction: `/api/route-prediction`

Contractnotitie:
- `/api/connections` gebruikt `planner_connections` provenance en geeft per verbinding `score.version = planner_score_v1` terug.
- `score.components` bevat `speed`, `reliability`, `transfer`, `comfort` en `live`.
- `reliability_score` blijft compatibel en spiegelt `score.overall`; nieuwe UI gebruikt bij voorkeur `score` en `score.explanation`.

### Trips / historiek
- `POST /api/backfill`
- `GET /api/history`
- `GET /api/history/stats`
- `GET /api/history/export`
- `GET /api/history/export/xlsx`
- `GET /api/trip-stops/{trip_id}`
- `GET /api/history/map`
- `GET /api/trips`
- `GET /api/history/routes/db`
- `GET /api/stats`
- `GET /api/daybook`
- `GET /api/history/daybook`
- `GET /api/trips/alerts`
- `GET /api/trips/export/json`
- `GET /api/trips/{trip_id}`
- `POST /api/trips`
- `DELETE /api/trips/{trip_id}`
- `POST /api/trips/refresh-delays`
- `GET /api/trips/{trip_id}/alternatives`
- `GET /api/export/csv`

Gebruik:
- historiekpagina: `/api/history`
- trip detail: `/api/trips/{trip_id}`
- trip stops: `/api/trip-stops/{trip_id}`
- exports: `/api/history/export`, `/api/history/export/xlsx`, `/api/trips/export/json`, `/api/export/csv`

### Personal / user-facing
- `GET /api/alerts/smart`
- `GET /api/my-line` (authenticated)
- `POST /api/my-line` (authenticated; bounded object payload)
- `GET /api/profile` (authenticated)
- `GET /api/user/profile`
- `GET /api/user/profile/summary`
- `GET /api/favorites`
- `POST /api/favorites`
- `DELETE /api/favorites/{route}`
- `GET /api/routines`
- `POST /api/routines`
- `DELETE /api/routines/{routine_id}`
- `PATCH /api/routines/{routine_id}`
- `POST /api/routines/apply`
- `POST /api/ai-analyse`
- `GET /api/planner/recent`
- `POST /api/planner/recent`
- `GET /api/user/favorites`
- `GET /api/user/routines`
- `GET /api/user/recent`
- `GET /api/user/trips`
- `GET /api/user/stats`
- `GET /api/user/trips/export/json`
- `GET /api/user/trips/export/csv`
- `GET /api/user/recent-searches`

Gebruik:
- persoonlijke ritten: `/api/user/trips`
- persoonlijke stats: `/api/user/stats`
- favorieten/routines: `/api/user/favorites`, `/api/user/routines`
- recente planner searches: `/api/user/recent-searches`

### Admin / system
- `GET /api/admin/users`
- `POST /api/admin/users`
- `PATCH /api/admin/users/{user_id}`
- `DELETE /api/admin/users/{user_id}`
- `POST /api/admin/users/{user_id}/reset-password`
- `GET /api/admin/sessions`
- `POST /api/admin/sessions/cleanup`
- `GET /api/admin/login-log`
- `GET /health`
- `GET /api/health/metrics` — admin only
- `GET /api/system/status` — public safe summary; full internals only for admin session / insecure local-dev mode
- `GET /api/cache/stats`
- `POST /api/cache/invalidate`
- `GET /api/logs`
- `GET /api/logs/download`
- `GET /api/logs/stats`
- `POST /api/admin/maintenance`
- `GET /api/gtfs/status`
- `POST /api/gtfs/refresh`
- `GET /api/gtfs/schedule/{train_number}`
- `GET /api/gtfs/station-coords`
- `GET /api/debug/db-status`
- `GET /api/realtime/admin-status`
- `GET /api/debug/poller`

## Frontend handoff: aanbevolen gebruik

### Initial page load
- kaart: `GET /api/realtime/map`
- nationaal bord: `GET /api/board/national`
- authstatus: `GET /api/auth/me`
- persoonlijke pagina: `/api/user/*`

### Live transport
- eerst WebSocket
- fallback naar SSE
- gebruik snapshot voor recovery

### Discovery
- actieve bron van waarheid voor routers: `app/core/router_registry.py`
- realtime transportpaden: zie sectie **Realtime integratie**

## Opmerking over compatibiliteit

Deze documentatie beschrijft de **actieve** backend surface. Bestanden of routers die aanwezig maar niet geregistreerd zijn, zijn bewust niet de primaire frontend entrypoints.

- `POST /api/user/trips` accepteert plannersegmenten (`segments`), planner-score (`planner_score`/`score`) en zoekcontext (`planner_context`) zodat opgeslagen plannerresultaten later met timeline en score kunnen worden getoond.

### GTFS import foundation (R29)

- `GET /api/gtfs/status` — admin-only GTFS status. Reports `mode`, `counts`, `service_calendar`, `quality`, `capabilities`, and whether required tables are available.
- `POST /api/gtfs/refresh` — admin-only refresh/import. Imports from `GTFS_FEED_PATH` or `GTFS_FEED_URL` when configured; otherwise returns `status=skipped` with a clear reason.
- `GET /api/gtfs/schedule/{train_number}` — public local GTFS schedule lookup. Returns 404 when no local imported GTFS schedule exists.
- `GET /api/gtfs/station-coords` — public station coordinate lookup from imported GTFS stops.

Route calculation from GTFS remains disabled in this build; the live routeplanner still uses iRail as the primary planner source.
