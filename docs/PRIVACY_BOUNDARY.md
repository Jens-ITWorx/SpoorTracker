# Privacy and Publication Boundary

## Public-safe source material

- application source, schemas and generic deployment templates;
- synthetic transport fixtures and examples;
- curated product screenshots that contain no account, journey or infrastructure data;
- documentation of public feed contracts and privacy controls.

## Private/runtime material

- user accounts, session data, favourites, personal journeys and reports;
- imported e-mail content, e-mail addresses and webhook payloads;
- precise individual location history or identifiers correlated with travel;
- administrator/operator inventories, audit events and production analytics;
- credentials, production databases, backups and deployment infrastructure;
- raw editor screenshots and local AI/IDE state.

## Data minimization

Tests and demos should use synthetic Belgian stations, train identifiers and times where practical. Public feed samples must be bounded and their license/retention terms recorded. A feature that adds a new personal-data field must document purpose, access control, retention, deletion/export behaviour and logging impact.

Availability to a local development tool is never permission to publish the data.
