# Changelog

All notable user-facing changes are recorded here.

## Unreleased

### Added

- Repository security policy, contribution guide, data-source inventory and third-party notices.
- Visible OpenStreetMap attribution and a configurable map-tile URL.
- Provenance metadata for the bundled Natural Earth Belgium outline.

### Changed

- The dashboard distinguishes unavailable observations from measured zeroes, and recent journeys and disruptions open directly in their detail views.
- Station selection works with a keyboard on both the board and the planner. Saved journeys retain the date and travel mode of the selected result.
- Guests can sign in from a protected link and return to their destination. Station and train searches recover independently when a source is unavailable.

- Deployment examples no longer contain a private Git path, LAN address or operator-specific identifier.
- The login visual uses source-controlled CSS artwork instead of a photo with unverified provenance.
- Dependency and CI pins are tightened for reproducibility and security.
- Pinned `node:22-alpine` and `python:3.12-slim` base images refreshed. A Trivy scan of a test build found 0 critical vulnerabilities, against 10 in the previous image.
- The single-container service is labelled with its OCI source revision.
- Docker Compose builds the production image itself from `Dockerfile.unraid` and reads `.env`; deployment no longer depends on an external delivery controller.

### Removed

- Tracked editor and local tool state.
- Internal engineering logs, audit reports and planning documents.
- Stale root-level handoff files and documentation screenshots with incomplete provenance/attribution.

## Historical releases

The repository has no published tags or releases. Earlier `Rxx` implementation notes describe internal milestones, not public releases or semantic versions.
