# Contributing

Thanks for your interest in SpoorTracker. Issues and pull requests are welcome; please read this guide first.

## Before changing code

1. Fork the repository or branch from the current `main` and keep each change focused.
2. Read `docs/backend-data-contracts.md` and the relevant architecture or design documentation.
3. Keep runtime data, credentials, local paths, private hostnames and generated tool state out of Git.
4. Add or update tests with every behavioral change. Do not weaken authentication or data contracts merely to make an outdated test pass.
5. Use synthetic users, journeys, locations, e-mail addresses and reports in tests and examples.

## Quality gate

Run the full release candidate gate in `RELEASE_CHECKLIST.md`. At minimum, changes must pass backend compilation/tests, frontend lint/typecheck/unit tests/build, browser tests, the release audit and proportionate dependency/security scans.

## Change design

- Preserve one canonical app shell and semantic design tokens.
- Keep API contracts backward compatible unless a migration is documented.
- Use explicit environment variables for deployment-specific values.
- Document new datasets, images, fonts and other third-party material in `THIRD_PARTY_NOTICES.md`.
- Never commit an `.env`, runtime database, export, log or screenshot containing personal data.
- Keep live, stale and error states distinguishable; never present cached data as current.
- Add negative tests for authentication, authorization, webhook verification, path handling and data isolation where relevant.
- Review screenshots for names, accounts, precise journeys and infrastructure details before committing them.

## Reviews and releases

Pull requests should explain user impact, security/privacy impact, verification evidence and any operational follow-up. A maintainer completes `RELEASE_CHECKLIST.md` before merge or release.

## Licensing

Contributions are accepted under the project license described in `docs/LICENSING.md`. Do not copy external code or assets into this repository without verifiable compatible terms and attribution.
