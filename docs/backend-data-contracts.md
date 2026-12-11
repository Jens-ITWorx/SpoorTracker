# SpoorTracker backend data contracts

This document describes the current backend data quality/provenance model. It is intended as a maintainer map for frontend/API work.

## Data provenance contract

Critical endpoints should expose a `meta.provenance` object. It answers five questions for the frontend:

- `source`: where the data came from, for example `runtime_registry`, `irail_connections`, `personal_db`, `static_station_index`, `traindb` or a composed source.
- `freshness`: how current the data is: `live`, `recent`, `stale`, `snapshot`, `static`, `empty`, `unavailable`, `unknown`.
- `quality`: how complete the data is: `complete`, `partial`, `empty`, `unavailable`, `unknown`.
- `contract`: the stable API contract name, for example `map_live`, `planner_connections`, `station_page`, `train_page`, `user_trips`, `datahub_status`.
- `warnings` / `notes`: user-facing or maintainer-facing context about fallbacks, missing data, upstream problems or mixed sources.

The helper lives in `spoortracker-backend/app/provenance.py`.

## Endpoints with provenance coverage

| Endpoint | Contract | Main source | Notes |
|---|---|---|---|
| `/api/map/live` | `map_live` | realtime/map feed | Includes runtime/snapshot/stale source quality. |
| `/api/board/national` | `national_board` | TrainDB departure rows + map context | Dedicated departure-event board service; map feed is only live context/fallback. |
| `/api/rapport` | `rapport_legacy` | personal trips or TrainDB | Legacy compatibility endpoint; use explicit report endpoints for new frontend code. |
| `/api/rapport/typed` | `report_*` | explicit report source | Compatibility typed endpoint backed by the report engine. |
| `/api/reports/network` | `report_network` | TrainDB network history | Explicit network report with coverage/data-quality meta. |
| `/api/reports/station` | `report_station` | TrainDB station history | Explicit station report. |
| `/api/reports/route` | `report_route` | TrainDB route history + prediction | Explicit route report. |
| `/api/reports/personal` | `report_personal` | personal trip store | Explicit personal report. |
| `/api/reports/delays` | `report_delay` | TrainDB delay history | Explicit delay report. |
| `/api/reports/train-types` | `report_train_type` | TrainDB train-type history | Explicit train/type report. |
| `/api/disturbances` | `disturbances` | iRail or last successful poll | A confirmed empty result has quality `empty`. If the upstream fails, a previous poll is marked `stale` with its observation time. Without an observation, quality is `unavailable`. |
| `/api/connections` | `planner_connections` | iRail connections | Distinguishes no connections from upstream unavailable. |
| `/api/stations-list` | `stations_list` | iRail, cache or static fallback | Shows whether the station list is live, cached or static. |
| `/api/station-search` | `station_search` | static station index | Search quality is static/reference based. |
| `/api/station-info` | `station_info` | iRail + TrainDB + runtime | Mixed station detail payload. |
| `/api/station-page` | `station_page` | iRail + TrainDB + runtime | Main station detail page contract. |
| `/api/train-page/{service_id}` | `train_page` | iRail vehicle/composition + TrainDB | Includes availability and missing reasons. |
| `/api/user/trips` | `user_trips` | personal DB or guest fallback | Completeness counts are preserved in response meta. |
| `/api/user/favorites` | `user_favorites` | personal DB or guest fallback | Guest-safe empty provenance is explicit. |
| `/api/datahub/status` | `datahub_status` | composed datahub summary | Summarises backend, realtime, iRail, station index, TrainDB and GTFS. |
| `/api/realtime/observability` | `runtime_observability_v1` | runtime registry + snapshot store + poller | Data-quality metrics for live coverage, freshness, stale ratio and upstream source taxonomy. |

## Rules for new endpoints

1. Never return a mixed-source payload without `meta.provenance`.
2. When an upstream source fails, do not pretend that the result is simply empty. Use `upstream_status="unavailable"`, `quality="unavailable"` or a warning.
3. If data is static/cached/fallback, expose that as `freshness="static"` or `freshness="stale"`.
4. If the frontend must make a product decision based on trust, freshness or source, the backend should provide it in `meta.provenance` rather than forcing React components to infer it.
5. Tests for critical endpoints should assert the provenance `contract`, at minimum.

## Remaining backend beast-mode work

The following parts still need deeper architecture rounds:

- Report engine v2 follow-up: richer typed report tables, segment-level personal reports and printable report exports.
- Planner scoring engine with separate speed, reliability, transfer and comfort scores.
- Realtime observability v2: persisted trends for coverage/freshness and deeper poller error history.
- Real GTFS importer and schedule indexer.
- Full GTFS importer and schedule indexer.

## R24 report-calculations layer

The explicit report endpoints now include a `calculations` object and `recommendations` list when the source data allows it.  This is the analytics layer between raw chart rows and the frontend.

Common fields:

- `calculations.delay_buckets`: canonical punctuality buckets (`on_time`, `minor`, `moderate`, `major`, `unknown_delay`, `cancelled`, `unknown`) with user-facing labels.
- `calculations.route_rankings.problem_routes`: routes ranked by combined delay impact (`avg_delay_min * trips`).
- `calculations.route_rankings.stable_routes`: routes ranked by punctuality and low delay.
- `calculations.train_type_rankings`: distribution plus best/worst train types where enough data exists.
- `calculations.trend`: compact trend summary (`points`, `direction`, `delta`, `average`, `latest`) for reports with time series.
- `recommendations`: short backend-generated guidance derived from the report metrics. These are informational and should be shown as explainable hints, not as absolute operational truth.
- `meta.coverage_score`: machine-readable quality score (`score`, `label`, ratios, missing fields) derived from record count and chart coverage.

These calculations are intentionally conservative. If data is too sparse, the backend returns `quality=empty/partial` and explanatory recommendations instead of inventing precision.

## Planner scoring contract (R25)

Planner connection payloads include a backend-generated `score` object with contract version `planner_score_v1`.
The score is intentionally explainable and conservative: it combines speed, historical reliability, transfer safety, comfort, and live context instead of using a single opaque reliability number.

Each connection may include:

```json
{
  "score": {
    "version": "planner_score_v1",
    "overall": 82,
    "score_label": "Aanbevolen",
    "tone": "good",
    "primary_reason": "Directe verbinding zonder overstap",
    "components": {
      "speed": 91,
      "reliability": 78,
      "transfer": 100,
      "comfort": 90,
      "live": 74
    },
    "factors": {
      "duration_min": 36,
      "changes": 0,
      "max_live_delay_min": 2,
      "min_transfer_buffer_min": null,
      "runtime_matched": true
    },
    "explanation": {
      "strengths": ["Directe verbinding zonder overstap"],
      "warnings": [],
      "tradeoffs": ["Actuele vertraging: +2 min"]
    }
  }
}
```

Compatibility fields remain available:

- `reliability_score` mirrors `score.overall` for older frontend code.
- `explanation.summary` remains present.
- `meta.scoring_version` and top-level `scoring.version` expose the active scoring model.

New planner UI should prefer `score.components` and `score.explanation` over inventing route scoring in React.


## Realtime observability contract (R26)

`/api/realtime/status`, `/api/realtime/health` and `/api/realtime/observability` now expose `runtime_observability_v1`. This contract explains the quality of live train data instead of only saying whether the backend is online.

Important fields:

- `summary.quality_score`: 0-100 score based on active trains, position coverage, route coverage, freshness, stale ratio and source health.
- `summary.quality_label`: `sterk`, `bruikbaar`, `beperkt`, `bronprobleem`, `zwak` or `opwarmend`.
- `coverage.position`: how many runtime trains have usable map coordinates.
- `coverage.route_context`: how many trains have route context such as destination, next stop, trip id or stop count.
- `freshness.registry_max_freshness_s`: age of the stalest registry item.
- `source_freshness`: poller/iRail source state with `last_error_kind` taxonomy such as `dns_error`, `timeout`, `rate_limited`, `http_server_error`, `parse_error`, `db_write_error` or `network_error`.
- `warnings`: deterministic warning list the frontend/admin UI can show without guessing.

Frontend/admin UI should use this contract to explain states like “kaart gebruikt oudere gegevens”, “veel treinen missen positie”, or “livebron meldt DNS/time-outproblemen” without incorrectly presenting the whole backend as offline.

## Saved UserTrip segments contract (R28)

Planner results saved through `POST /api/user/trips` may now include a full route segment timeline and planner score context. This turns a saved planner result into a real personal trip artifact instead of only a route summary.

Canonical persisted fields:

- `segments_json`: JSON list of planner segments. Each segment may contain `from`, `to`, `departure_time`, `arrival_time`, `train_id`, `train_number`, `train_type`, `platform`, `delay_minutes`, `wait_min`, `connection_risk`, `transfer_score`, and `runtime_matched`.
- `score_json`: planner scorecard, normally `planner_score_v1`.
- `planner_context_json`: search context such as travel mode, date, time, sort mode and filters.

Presented user-trip payloads expose these as:

- `segments`: normalized segment timeline for frontend trip drawers.
- `segment_count`: number of stored segments.
- `planner_score` / `score`: normalized scorecard.
- `planner_context`: saved planner/search context.
- `availability.segments` and `availability.planner_score`: explicit booleans for UI decisions.

Rules:

1. A planner-saved trip should preserve segment timeline, score, and search context when supplied by the frontend.
2. Missing segment data should be reported via `missing_reasons.segments` rather than silently rendering an empty timeline.
3. Existing manual/legacy trips remain valid and can be partial/minimal without segment data.

## R29 — GTFS import foundation

GTFS is no longer only a placeholder when a source is configured. `GTFSFeed.download_and_import()` can ingest a local GTFS directory, a local GTFS zip (`GTFS_FEED_PATH`) or a configured GTFS URL (`GTFS_FEED_URL`). Imported data is stored in `gtfs.db` with compact standard tables for `stops`, `routes`, `trips`, `stop_times`, `calendar`, `calendar_dates` and `feed_info`.

Important contract points:

- `/api/gtfs/status` reports `mode=active` only when required tables are present and populated.
- `/api/gtfs/status` exposes `service_calendar`, `counts`, `quality`, `capabilities` and import metadata.
- `/api/gtfs/schedule/{train_number}` uses the imported GTFS tables and remains `404` when no local GTFS schedule is available.
- `/api/gtfs/refresh` returns an immediate `skipped` result if no source is configured; when a source is configured it may start a background import.
- GTFS route calculation remains intentionally disabled until a dedicated static routing engine is added.
