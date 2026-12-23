# Instructions for coding agents and contributors

## Before changing code

1. Read `README.md`, `DOCUMENTATION.md`, `ARCHITECTURE.md`, `SPECIFICATION.md`, `IMPLEMENTATION_PLAN.md`, `CONFIGURATION.md`, `VERSIONING.md`, `INFRASTRUCTURE.md`, `APPLICATION.md`, `CUSTOMISATION.md`, `TLS.md`, `BACKUP.md`, `OPERATIONS.md`, `RELEASE.md`, `CONTRIBUTING.md` and relevant entries in `DECISIONS.md`.
2. Inspect the existing repository before proposing or applying changes.
3. Identify the milestone and acceptance criteria being worked on.
4. Do not assume a feature exists because it is described in documentation.

## Core rules

- Git is the source of truth for non-secret desired configuration.
- Never commit actual secrets, credentials, private keys or production data.
- Keep secret names and templates in Git; keep values out.
- Do not add undocumented server-side configuration.
- Keep desired configuration, secrets, generated state, runtime data, logs and backup repositories separate.
- Pin versions and dependencies; avoid floating production image tags.
- Record resolved image digests and component versions.
- Preserve restore compatibility and never silently upgrade during restore.
- Make operations idempotent where practical.
- Generate and display plans before applying changes.
- Require explicit confirmation for destructive operations.
- Never auto-commit captured application customisations.
- Do not silently resolve patch conflicts by discarding either upstream or project changes.
- Redact secrets from logs, errors and test output.

## Runtime rules

- Shopstack is Python-based, but Python runs inside the pinned Docker execution environment.
- Do not introduce a requirement for host Python.
- Use the Docker Compose development commands documented in `CONTRIBUTING.md` for tests, linting and type checking.
- Keep the framework runtime's Python version separate from application PHP versions.
- Docker Compose is the only initial infrastructure backend.

## Code quality

- Add tests with behaviour changes.
- Prefer small modules with clear responsibilities.
- Validate all external configuration at boundaries.
- Keep generated output deterministic.
- Document public CLI behaviour and schema changes.
- Update architecture or decisions when an enduring design decision changes.
- Update `IMPLEMENTATION_PLAN.md` with evidence; do not use it as architecture documentation.

## Safe initial task

If the repository is empty or contains only a README, start with M0 foundations only. Do not implement deployment, backup, TLS or application assembly logic until the relevant milestone is approved and its interfaces are defined. Report inspected files, changes, commands run, test results and remaining questions.
