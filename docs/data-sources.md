# Data sources and provenance

## iRail station reference data

SpoorTracker carries a local snapshot of three files whose names, columns and identifiers correspond to the public [iRail/stations](https://github.com/iRail/stations) dataset:

| File | SHA-256 of canonical LF-normalized repository bytes |
| --- | --- |
| `stations.csv` | `16d1cd5ce0639423a6fa0b4e8e67e91762bf7032df811f816c979f86e78735bc` |
| `facilities.csv` | `68e24429c9942415f755d08cbd44efe8b366d6b066245f2065bf46020a6729b4` |
| `embarkment_statistics.csv` | `f1b3e493ad9e45a0783a4dee1fad5d384d7702716db67e582e8dfeb25c0f79b3` |

Upstream license: CC0/public domain. All three files are byte-identical to
[iRail/stations tag `2.0.14`](https://github.com/iRail/stations/releases/tag/2.0.14),
commit [`c1967bff18088b45b6be369aba3faf96d4886f36`](https://github.com/iRail/stations/commit/c1967bff18088b45b6be369aba3faf96d4886f36).
The 2026-05-14 local import did not record its download timestamp or acquisition
channel, so those facts remain unknown; the exact upstream content revision is
nevertheless pinned and independently reproducible through the hashes above.

## Belgium outline

`spoortracker-backend/app/belgium-border.json` is a simplified Belgium outline extracted from Natural Earth Admin 0 Countries at 1:110m resolution. The source snapshot SHA-256 is embedded in the JSON. Natural Earth declares this data public domain.

The coarse outline is suitable for map framing and approximate geographical filtering, not cadastral, legal or safety-critical boundaries.

## Live and imported feeds

- iRail endpoints supply live departures, vehicle and disturbance information.
- A configured GTFS path or URL can supply timetable data.
- Optional Microsoft 365 configuration imports mailbox events for one explicitly selected user.

Live responses and downloaded feeds are runtime data. Do not commit caches, databases, raw messages or exports. Operators are responsible for the terms, retention requirements and privacy obligations of the sources they configure.

## Map tiles

With all three map variables blank, the app uses OpenStreetMap's standard tile service with visible OpenStreetMap attribution for local development and low-volume evaluation. It is not a production SLA. A custom provider must set `VITE_MAP_TILE_URL`, `VITE_MAP_ATTRIBUTION_TEXT` and `VITE_MAP_ATTRIBUTION_URL` together; incomplete or unsafe overrides fail the build. Choose a suitable provider for production traffic and follow both the data attribution requirements and the provider's tile policy.

Tile requests are made by the user's browser, so the configured provider can observe ordinary request metadata such as IP address, timestamp and user agent. Operators with stricter privacy requirements should use a reviewed provider or self-hosted tile service and document that choice in their privacy notice.
