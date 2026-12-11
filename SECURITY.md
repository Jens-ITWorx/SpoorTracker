# Security policy

## Supported code

Security fixes target the current `main` branch. Older commits, local exports and unmerged branches are not supported release lines.

## Reporting a vulnerability

Do not disclose a suspected vulnerability in a public issue, discussion, screenshot or log bundle. Use the private security-advisory feature of the repository host, or contact the maintainer privately, and include:

- the affected component and revision;
- reproduction steps with secrets and personal data removed;
- the expected impact and required preconditions;
- a minimal proof of concept, if it can be shared safely.

Never include account credentials, session cookies, webhook secrets, mail/OIDC tokens, personal trip histories, precise location records, operator data or exploit-sensitive evidence in a public report.

The owner should acknowledge a report, establish a confidential remediation channel and coordinate disclosure after a fix is available.

## Security boundary

In scope:

- authentication, authorization, sessions and ownership checks;
- FastAPI routes, data stores, imports, exports and report generation;
- browser/API trust boundaries, CORS, cookies and webhooks;
- container images, deployment scripts and CI/CD configuration;
- handling of credentials, personal trip data, logs and generated artifacts.
- imported e-mail content, retention/deletion behavior and privacy boundaries for new personal-data fields.

Third-party availability, upstream feed correctness and vulnerabilities in services operated outside this repository are not directly controlled here. Integration code and unsafe assumptions at those boundaries remain in scope.

## Maintainer expectations

- Keep secrets in environment variables or a secret store, never in Git.
- Preserve the live-count, delay-unit and report-calculation contracts in `docs/backend-data-contracts.md`.
- Require authenticated ownership checks for private records and administrator checks for operational data.
- Preserve secure-cookie, CORS, webhook authentication, rate-limit and fail-closed secret behavior.
- Run the complete gate in `RELEASE_CHECKLIST.md`, including dependency, secret and container scans.
- Treat leaked credentials as compromised: revoke or rotate first, then assess history remediation.
- Remove or anonymize runtime databases, exports, logs and screenshots before sharing them.
