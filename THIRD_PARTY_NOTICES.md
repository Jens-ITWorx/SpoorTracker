# Third-party notices

This file records the principal datasets and visual/runtime materials shipped or requested by SpoorTracker. It is not a replacement for the license text distributed with each dependency.

## Bundled datasets

### iRail station datasets

Files:

- `spoortracker-backend/app/stations.csv`
- `spoortracker-backend/app/facilities.csv`
- `spoortracker-backend/app/embarkment_statistics.csv`

Source: [iRail/stations](https://github.com/iRail/stations), tag
[`2.0.14`](https://github.com/iRail/stations/releases/tag/2.0.14), commit
[`c1967bff18088b45b6be369aba3faf96d4886f36`](https://github.com/iRail/stations/commit/c1967bff18088b45b6be369aba3faf96d4886f36).
The upstream project publishes these datasets under CC0/public-domain terms and
appreciates attribution. Exact content hashes and the remaining acquisition-time
limitation are documented in `docs/data-sources.md`.

### Natural Earth Belgium outline

File: `spoortracker-backend/app/belgium-border.json`.

Source: Natural Earth, Admin 0 Countries, 1:110m. Natural Earth declares its raster and vector map data public domain. Attribution is optional; this project records it for traceability.

## Runtime map data

The default development map uses OpenStreetMap data. OpenStreetMap data is licensed under the Open Data Commons Open Database License (ODbL). SpoorTracker displays the required `© OpenStreetMap contributors` link in the interactive map. Production operators must also comply with the selected tile provider's usage policy.

## Package dependencies

JavaScript and Python packages retain their own licenses. The lockfile and pinned requirement files are the authoritative version inventory. The dependency set primarily uses permissive MIT, Apache-2.0, BSD and ISC terms and also contains separately licensed components/data, including Mozilla Public License 2.0 and Creative Commons material. Preserve package license files when redistributing built artifacts and generate a fresh software bill of materials for each release.

## Project branding and visual references

The following files are treated as project branding rather than third-party open-source dependencies:

- `public/favicon.ico`
- `public/favicon.svg`
- `public/icon.svg`
- `public/icon-192.png`
- `public/icon-512.png`

The `ITWorxSignature` component carries the maintainer's own ITWorx.tech brand. The listed icons and brand marks are not covered by the source-code license; reuse them only with the owner's permission.

Raw design exports used during interface design are not part of this repository.
