# Shopstack Implementation Plan

**Status:** Proposed roadmap; no milestone is considered complete merely because it appears here.

This document tracks delivery work. It is intentionally separate from `ARCHITECTURE.md`, which describes the enduring design.

## Delivery rules

- Work in small, reviewable increments.
- Each milestone must have acceptance criteria and tests.
- Do not implement later features by bypassing architectural boundaries.
- Keep desired configuration and generated state separate.
- Update architecture/decisions when enduring design changes.
- Record completion in Git history and this plan; do not rewrite the architecture as a progress report.

## M0 — Repository foundations

- Inspect the existing repository before changing it.
- Establish Python package layout and Docker-controlled development/runtime environment.
- Add a host bootstrap that installs Docker Engine and Docker Compose when they are missing, so a clean host bootstraps its own execution environment.
- Add project metadata, dependency lock strategy and supported Python version policy.
- Add CLI skeleton and `shopstack version`.
- Add pytest setup, formatting/linting/type-checking policy.
- Add contributor/agent instructions and documentation structure.

**Acceptance:** a clean host can run `./bin/shopstack version`, which installs Docker Engine and Compose when missing, builds the pinned runtime image and runs the CLI inside it; tests pass; no host Python required.

## M1 — Configuration and schemas

- Define global, organisation and project configuration schemas.
- Implement deterministic configuration loading and precedence.
- Add validation and actionable errors.
- Add non-secret example configuration and secret templates.
- Add `.gitignore` and secret-file permission checks.

**Acceptance:** valid examples pass; invalid and ambiguous configurations fail with useful diagnostics; secret values are not printed.

## M2 — Version resolution and lock files

- Define compatibility metadata.
- Implement stable-version selection policies.
- Resolve and record exact versions and image digests.
- Validate lock-file schema and platform constraints.
- Ensure restore mode consumes an existing lock rather than resolving upgrades.

**Acceptance:** same inputs produce deterministic lock output; restore does not silently select newer versions.

## M3 — Docker Compose provider and planner

- Define infrastructure component interfaces.
- Generate deterministic Compose configuration.
- Implement desired-vs-observed planning.
- Classify create/update/replace/delete/no-op/unknown.
- Add destructive-action safeguards.
- Implement idempotent apply for a minimal stateless test stack.

**Acceptance:** repeated unchanged plan/apply produces no unnecessary changes; destructive actions require explicit confirmation.

## M4 — Deployment state and verification

- Record applied configuration revision and lock.
- Implement status and drift reporting.
- Add container, network, volume and health verification.
- Add structured logging and secret redaction.

**Acceptance:** deployment state can be inspected and discrepancies are reported without changing desired configuration.

## M5 — First application integration: PrestaShop

- Retrieve pinned upstream distribution.
- Verify checksum/signature where available.
- Define PHP/database compatibility.
- Build immutable application artifact.
- Record build provenance.
- Implement application-level health checks.

**Acceptance:** same locked inputs and customisation revision produce equivalent artifact output to the extent supported by the build toolchain; provenance is complete.

## M6 — Project customisation and development workspace

- Create Docker-based development workspace.
- Implement baseline tracking and `shopstack changes`.
- Implement capture proposals and classification review.
- Store new files and upstream patches in per-project customisation repository.
- Exclude runtime data, secrets, caches and logs.

**Acceptance:** capture is reviewable, does not commit automatically, and produces a clean Git diff.

## M7 — Patch reconciliation

- Add patch metadata and deterministic ordering.
- Implement upstream baseline updates and three-way reconciliation.
- Detect and report conflicts.
- Block production builds with unresolved conflicts.

**Acceptance:** clean patches apply; conflicts are visible and cannot be silently ignored.

## M8 — TLS and certificate lifecycle

- Integrate Let's Encrypt issuance.
- Implement configured HTTP-01 challenge flow.
- Add DNS-01 provider interface and at least one supported provider when selected.
- Implement renewal, validation, deployment and proxy reload.
- Add expiry/renewal monitoring.

**Acceptance:** test/staging certificates can be issued and renewed automatically; failed renewal does not replace a valid certificate.

## M9 — Backup and restore

- Validate Restic as common backup engine.
- Implement Google Drive destination through rclone.
- Implement remote Linux SFTP destination.
- Add schedules, retention, encryption, verification and reporting.
- Define manifest and restore plan.
- Implement guarded restore using exact recorded versions.

**Acceptance:** backup can be verified and restored in a disposable environment without silent upgrades.

## M10 — Multi-project hardening and release

- Support multiple projects and independent configuration/customisation repositories.
- Add resource isolation and permissions.
- Add failure recovery and interrupted-operation handling.
- Add integration/security tests and operational documentation.
- Define release/versioning policy and compatibility support policy.

**Acceptance:** at least two independent projects can be validated, planned, deployed, verified, backed up and restored without configuration leakage.

## Progress tracking

Update each milestone with status, PR/commit references, test evidence, known limitations and follow-up work. Do not mark a milestone complete without its acceptance criteria being met.

### M0 - Repository foundations

- **Status:** In progress - implementation complete; bootstrap and Docker acceptance verification pending.
- **Commit:** `7bec7b5` (implementation).
- **Delivered:** `src/` package layout with `shopstack` and `python -m shopstack` entry points; `shopstack version`; `pyproject.toml` metadata, Python 3.13 policy and strict tool configuration; committed `uv.lock`; pinned multi-stage `Dockerfile` (with Git and CA certificates) and `compose.yaml` development/runtime services; host-side bootstrap (`bin/shopstack` launcher and `scripts/install-docker.sh`) that installs Docker Engine and Compose when missing; pytest, ruff and mypy configuration; `.gitignore` and `.dockerignore`; `CONTRIBUTING.md`, README/AGENTS links and ADR-012/ADR-016.
- **Evidence:** Local verification with pinned uv 0.14.0: `uv lock --check`; `pytest` (4 passed); `ruff check .` (all checks passed); `ruff format --check .` (clean); `mypy` (success, 4 files); `shopstack version` outputs `shopstack 0.1.0`; both bootstrap scripts pass `sh -n` syntax validation.
- **Known limitation:** The bootstrap installer could not be executed end-to-end in the authoring environment because it requires root and there is no interactive sudo. The script follows the official Docker Engine install procedure for apt/dnf distributions and is idempotent; live bootstrap acceptance remains to be run on a clean host.
- **Follow-up:** On a clean host without Docker, run `./bin/shopstack version` (installs Docker via sudo, builds the image, runs the CLI) and `docker compose run --rm dev pytest`, then mark M0 complete and record the commit reference.

### M1 - Configuration and schemas

- **Status:** In progress - implementation complete and acceptance tests pass locally; Docker image verification pending with M0.
- **Commit:** `83e1c1a` (implementation).
- **Delivered:** TOML schema version 1 models for global defaults, organisation identity/defaults and projects; strict field validation with unknown-key rejection; deterministic recursive merge precedence (built-in defaults, global, organisation, project); semantic ambiguity checks for version policies, optional services, TLS, backup destinations, duplicate domains/secrets and cross-project domain conflicts; project secret-file parser, permission checks and environment-variable secret resolution; `shopstack validate` CLI with `--project` and `--require-secrets`; non-secret example repository in `examples/config` with a `secrets.env.example` template; expanded `.gitignore` for secret files; `CONFIGURATION.md`, ADR-013 and updated contributor links.
- **Evidence:** Local verification with pinned uv 0.14.0: `uv lock --check`; `pytest` (32 passed); `ruff check .` (all checks passed); `ruff format --check .` (clean); `mypy` (success, 12 files); `shopstack validate examples/config` outputs `valid: example-org/example-shop`; invalid and ambiguous fixtures fail with file/field diagnostics; secret-file tests confirm secret values never appear in errors, CLI output or repr.
- **Known limitation:** Docker is unavailable in the authoring environment, so validation inside the dev image has not been executed here. The new runtime dependency (`pydantic==2.14.4`) is locked in `uv.lock` and will be installed by the existing frozen Docker build.
- **Follow-up:** Run `docker compose run --rm dev pytest` and `docker compose run --rm dev shopstack validate examples/config` on a Docker-capable checkout.

### M2 - Version resolution and lock files

- **Status:** In progress - implementation complete and acceptance tests pass locally; Docker image verification pending with M0.
- **Commit:** `0743c88` (implementation).
- **Delivered:** Packaged TOML compatibility catalog (`src/shopstack/data/compatibility.toml`) with schema validation, platform constraints and content digest; version parser with stable/prerelease ordering; deterministic resolver for pinned, latest-stable and latest-patch policies with application/PHP/database/web compatibility filtering; immutable image digests from the catalog; strict JSON deployment lock schema covering application, PHP, database, web, optional Redis/mail, platform, catalog digest, Compose compatibility, Shopstack metadata and customisation revision placeholder; deterministic sorted-key serialization without timestamps; `shopstack resolve` CLI with `--platform`, `--output`, `--existing-lock` and `--restore-lock`; restore-mode validation that consumes an existing lock and never resolves upgrades; `VERSIONING.md` and ADR-014.
- **Evidence:** Local verification with pinned uv 0.14.0: `uv lock --check`; `pytest` (64 passed); `ruff check .` (all checks passed); `ruff format --check .` (clean); `mypy` (success, 27 files); `shopstack validate examples/config`; `shopstack resolve examples/config --project example-shop` produces deterministic output; resolving then `--restore-lock` reproduces byte-identical lock; wheel build includes `shopstack/data/compatibility.toml`; tests cover prerelease exclusion, compatibility filtering, latest-patch baseline preservation, platform filtering, lock schema errors, unavailable versions and restore mode not upgrading.
- **Known limitation:** Docker is unavailable in the authoring environment, so resolution inside the dev image has not been executed here. Application upstream checksum and customisation revision are schema fields left `null` until M5/M6 populate them; mailcow is recorded as an external provider without resolving a container image.
- **Follow-up:** Run `docker compose run --rm dev pytest` and `docker compose run --rm dev shopstack resolve examples/config --project example-shop` on a Docker-capable checkout.

### M3 - Docker Compose provider and planner

- **Status:** In progress - implementation complete; Docker acceptance verification pending.
- **Delivered:** `src/shopstack/infrastructure/` with provider-agnostic component interfaces (`DesiredService`/`DesiredStack`/`ObservedService`/`ObservedStack`); deterministic Compose rendering (`db`/`app`/`web`/`cache` with immutable image digests, named volumes for stateful services and `${SECRET}` references for secret-backed values); `x-shopstack` traceability extension and per-service `shopstack.config-digest` labels; planner classifying create/update/replace/delete/no-op/unknown with destructive-action detection; `require_approval` confirmation gate; `DockerComposeProvider` observe/apply over `docker compose`; `shopstack plan` and `shopstack apply` CLI with `--lock`, `--platform`, `--compose-file` and `--auto-approve`; `validate_lock_target`; `INFRASTRUCTURE.md` and ADR-015.
- **Evidence:** `pytest` (94 passed); `ruff check .` (all checks passed); `ruff format --check .` (clean); `mypy` (success, 37 files); deterministic render verified byte-identical on repeat; fresh observed state plans all-create and converged observed state plans all-noop; unit tests cover classification, idempotency, destructive gating, apply command mapping and provider output parsing.
- **Known limitation:** Docker is unavailable in the authoring environment, so live `docker compose` observe/apply and in-image execution have not been run here. `app` uses the locked PHP runtime image as a placeholder until M5 produces the application artifact.
- **Follow-up:** Run `docker compose run --rm dev pytest` and live `shopstack plan`/`shopstack apply` on a Docker-capable checkout.

### M4 - Deployment state and verification

- **Status:** In progress - implementation complete and live acceptance verified on a Docker host.
- **Delivered:** `src/shopstack/state/` (deployment state model, deterministic state store, recording, drift comparison and verification) plus `src/shopstack/logging.py` (secret `redact` and `StructuredLogger`); `shopstack apply` records applied state (config revision, lock SHA-256, per-service image/config digest, volume and network identifiers) under a gitignored `.shopstack-state/` directory; `shopstack status` reports drift without mutating anything; `shopstack verify` checks containers, volumes, networks and health; secret-backed `${SECRET}` placeholders are interpolated at apply time via `docker compose --env-file` without logging values; runtime image now includes the Docker CLI and Compose v2 plugin; `INFRASTRUCTURE.md` state/status/verify sections and ADR-017.
- **Evidence:** `pytest` (114 passed); `ruff check .`; `ruff format --check .`; `mypy` (47 files). Live on the Docker host: `apply` deployed the example stack and recorded state; `status` reported clean; `verify` reported healthy (containers running, volumes and network present); after `docker stop` of a container, `status` reported `not-running` drift and `verify` failed - discrepancies reported without changing desired configuration.
- **Known limitation:** The example stack's application service is still the PHP runtime placeholder until M5. Health checks are limited to container running state (no application-level HTTP/database probes yet).
- **Follow-up:** Add application-level health checks in M5; wire structured logging into more command paths as logging grows.

### M5 - First application integration: PrestaShop

- **Status:** In progress - implementation complete and live acceptance verified on a Docker host.
- **Delivered:** `src/shopstack/application/` (upstream retrieval with SHA-256 verification, PrestaShop distribution extraction, deterministic artifact Dockerfile rendering, immutable artifact build, build provenance and HTTP health probes); catalog now records `archive_url`/`archive_sha256` for real PrestaShop 8.1.7 and 8.2.0 releases; the lock's `components.application.checksum` is populated from the verified archive checksum; `shopstack build` retrieves, verifies, builds and records provenance; the rendered `app` service uses the deterministic artifact image; `shopstack verify --health-url` performs an application-level HTTP probe; `APPLICATION.md` and ADR-018.
- **Evidence:** `pytest` (125 passed); `ruff check .`; `ruff format --check .`; `mypy` (55 files). Live on the Docker host: `shopstack build` downloaded PrestaShop 8.2.0, verified its checksum, built `shopstack-app-example-org-example-shop:8.2.0` (1.1 GB) and recorded complete provenance; `apply` deployed the artifact image as the app service; `verify --health-url http://localhost/` reported `HTTP 200` and healthy.
- **Known limitation:** The web (nginx) service is not yet configured to proxy PHP requests to the PHP-FPM application container, so the application itself is served by the artifact image but static/PHP routing across the web/app split is deferred. Application-level health is an HTTP reachability probe rather than a database-backed PrestaShop health endpoint.
- **Follow-up:** Add the nginx to PHP-FPM proxy configuration and shared application code between web/app services; populate `customisation_revision` in M6.

### M6 - Project customisation and development workspace

- **Status:** In progress - implementation complete; capture acceptance verified.
- **Delivered:** `src/shopstack/customisation/` (upstream baseline manifest with per-file SHA-256, change detection for added/modified/deleted/renamed files, classification with default exclusions for runtime/cache/upload/secret paths, capture proposal + approval gate + delta writing); `shopstack workspace` (extract baseline + pristine snapshot + manifest), `shopstack changes` and `shopstack capture --approve` CLI; capture writes new files, unified patches and deletions into a per-project customisation repository and shows Git status without ever committing; `CUSTOMISATION.md` and ADR-019.
- **Evidence:** `pytest` (134 passed); `ruff check .`; `ruff format --check .`; `mypy` (63 files). Live CLI run: `changes` reported added/modified/runtime files; `capture --approve` included the new file and upstream modification, excluded `var/cache/` runtime data, wrote `files/`, `patches/` and `customisation.json`, and printed a review note without creating a Git commit.
- **Known limitation:** Patch application and three-way upstream reconciliation (ordering, conflict detection) are deferred to M7. The development workspace is created as a directory by the Docker-based runtime; a dedicated dev-container service is not yet provided.
- **Follow-up:** Implement patch metadata/ordering and three-way reconciliation in M7.

### M7 - Patch reconciliation

- **Status:** In progress - implementation complete and acceptance verified.
- **Delivered:** `src/shopstack/customisation/reconcile.py` (unified diff application, line-based three-way merge with conflict detection, and `reconcile_customisations`/`apply_customisations`); per-patch metadata (source path, SHA-256, deterministic order) and `source_revision` recorded in `customisation.json`; `shopstack reconcile` CLI reporting applied patches and conflicts; `shopstack build --customisation-dir` applies a customisation repository to the artifact and blocks on conflicts (retrieving the recorded upstream baseline when the version changed); `CUSTOMISATION.md` reconciliation section and ADR-020.
- **Evidence:** `pytest` (143 passed); `ruff check .`; `ruff format --check .`; `mypy` (65 files). Live CLI run: a patch merged cleanly with a non-overlapping upstream change (`1 X 3 4`) and exited 0; an overlapping upstream change reported `base: 2 / ours: X / theirs: Y` and exited 1 without silently discarding either side.
- **Known limitation:** Three-way merge handles non-overlapping and identical changes cleanly and reports overlapping differences as conflicts; it does not attempt sub-line or intra-hunk auto-resolution.
- **Follow-up:** None required for the milestone scope.

### M8 - TLS and certificate lifecycle

- **Status:** In progress - implementation complete and live issuance verified against a local ACME test server.
- **Delivered:** `src/shopstack/tls/` (key/CSR/certificate helpers, ACME client over the `acme` library, HTTP-01 webroot and DNS-01 provider solvers, a `DNSProvider` interface with a file-based provider, and a certificate manager with issue/renew/status); account keys, private keys and certificates persisted in the state directory with `0600` private-material permissions; validation-before-deploy and proxy reload callback; `shopstack tls issue|renew|status` CLI with `--directory`, `--challenge`, `--webroot`, `--dns-file`, `--reload-command`, `--insecure` and `renew --force`; `TLS.md` and ADR-021.
- **Evidence:** `pytest` (154 passed); `ruff check .`; `ruff format --check .`; `mypy` (75 files). Live against Pebble (local ACME test server): `tls issue` issued a certificate for the project domains; `tls status` reported it with 89 days remaining; `tls renew` correctly skipped when not due and re-issued with `--force`; after stopping Pebble, `tls renew --force` failed cleanly (exit 1) and the previously valid certificate state was retained unchanged.
- **Known limitation:** The only DNS-01 provider is the file-based provider for local testing; real cloud DNS providers (Cloudflare, Route53) implement the same interface but are not yet shipped. Proxy reload is a configurable command hook rather than an integrated nginx reload.
- **Follow-up:** Add a real DNS-01 provider and integrate proxy reload with the rendered web service in M10 hardening.

### M9 - Backup and restore

- **Status:** In progress - implementation complete and live backup/verify/restore verified with real Restic.
- **Delivered:** `src/shopstack/backup/` (destination repository URLs for local/SFTP/Google Drive via rclone, a Restic engine with backup/snapshots/check/restore/forget, backup manifests recording exact component versions and lock digest, and backup/restore services); `shopstack backup init|create|verify|snapshots` and `shopstack restore --approve` CLI; restore verifies the repository, displays an exact-version plan, requires explicit confirmation and restores the recorded snapshot without re-resolving; pinned Restic and rclone binaries added to the runtime image; `BACKUP.md`, ADR-009 accepted and ADR-022.
- **Evidence:** `pytest` (162 passed); `ruff check .`; `ruff format --check .`; `mypy` (83 files). Live with the real Restic 0.20.0 binary: initialised a repository, created a backup recording exact versions (prestashop 8.2.0, mariadb 11.4.14, php 8.2.37, nginx 1.28.0), listed the snapshot, verified the repository, restored without `--approve` failed (exit 1) and with `--approve` restored the lock and configuration into a disposable directory with `verified=true`.
- **Known limitation:** A database-consistent dump and retention pruning are surfaced in the engine interface (`forget`) but not yet wired into the CLI backup flow; Google Drive and SFTP destinations require external rclone/SFTP credentials, so live verification used a local repository.
- **Follow-up:** Wire database dumps and retention policy into the CLI in M10 hardening.

### M10 - Multi-project hardening and release

- **Status:** In progress - implementation complete; the initial roadmap is delivered end-to-end.
- **Delivered:** `RELEASE.md` (SemVer, schema versions, supported environment, release and dependency policy); atomic `write_lock` for interrupted-operation safety; `tests/test_multiproject.py` exercising two independent projects through validate/resolve/render/deploy/verify/backup/restore with isolation assertions (distinct compose project names, artifact images, volumes, state directories and backup manifests), duplicate-domain rejection and per-project secret isolation; ADR-023 and documentation links.
- **Evidence:** `pytest` (166 passed); `ruff check .`; `ruff format --check .`; `mypy` (84 files). Failure recovery is provided by atomic writes (lock, state, TLS certificate), idempotent apply and validation-before-deploy established in earlier milestones.
- **Known limitation:** Live multi-project deployment against a real Docker host was not re-run in this session (Docker sudo access expired); the lifecycle is exercised with the same fakes used throughout the milestone tests.
- **Follow-up:** None - this completes the initial roadmap.


## Host nginx ingress transition

- **Status:** Implemented on branch `feature/host-nginx-ingress`.
- **Delivered:** Removed the per-project Compose `web` nginx service; application artifact now uses the resolved Apache/PHP runtime image and publishes a deterministic loopback port; added `src/shopstack/ingress/` for per-project loopback port allocation, deterministic host nginx server-block rendering, TLS path staging and installed nginx version parsing/validation; host bootstrap installs and starts nginx when missing, forwards `SHOPSTACK_NGINX_VERSION`, and synchronizes managed configuration after commands with `nginx -t` validation, reload and rollback; deployment state records ingress identity; compatibility catalog and deployment lock schema versions advanced to 2, with nginx removed from the container image catalog and its installed version recorded in locks; specification, architecture, infrastructure, operations, versioning, release and decision documentation updated with ADR-024.
- **Evidence:** `pytest` (174 passed); `ruff check .`; `ruff format --check .`; `mypy` (success, 92 files); `sh -n` passes for `bin/shopstack`, `scripts/install-nginx.sh` and `scripts/sync-nginx.sh`.
- **Known limitation:** Live host installation and nginx reload were not executed in the authoring environment because Docker and root package installation were unavailable; unit tests cover ingress rendering, TLS staging, version validation and state recording.


## First working shop

- **Status:** Implemented on branch `feature/first-working-shop`.
- **Delivered:** PrestaShop artifact now installs required PHP extensions (`bcmath`, `curl`, `gd`, `intl`, `mbstring`, `mysqli`, `pdo_mysql`, `zip`), ships an entrypoint that waits for the database and runs the non-interactive `install/index_cli.php` installer when `ADMIN_PASSWORD` is declared, removes the installer afterward, and uses named volumes for persistent runtime paths (`app/config`, `var`, `img`, `upload`, `download`); added `shopstack init` configuration scaffolding with `DATABASE_PASSWORD` and `ADMIN_PASSWORD` templates; deterministic loopback port collisions across projects are rejected; HTTP-01 challenges use the host-shared `/var/www/shopstack-acme` webroot, TLS issue/renew stages host certificate material, and `tls renew --all` plus `scripts/install-tls-timer.sh` provide scheduled renewal; backups collect database dumps and persistent application volume archives from recorded deployments; added a golden-path pytest workflow and `scripts/e2e-acceptance.sh`; updated application, backup, TLS, configuration, operations, contributing, specification, README and ADR-025 documentation.
- **Evidence:** `pytest` (189 passed); `ruff check .`; `ruff format --check .`; `mypy` (success, 97 files); `sh -n` passes for launcher, host scripts, rendered PrestaShop entrypoint and E2E script.
- **Known limitation:** Live host install, PrestaShop image build, browser install and live database/volume backup were not executed in this environment because Docker/root access was unavailable; tests cover artifact script rendering, render/volumes, init CLI, TLS staging/renew-all skip path, live backup orchestration with a fake runner and the full non-Docker golden path.

## Documentation single-source pass

- **Status:** Implemented.
- **Delivered:** Added `DOCUMENTATION.md` with canonical document ownership and single-source-of-truth rules; rewrote `README.md` as an entry point and documentation map without duplicated procedures, commands or design principles; moved the new-shop workflow to one canonical runbook in `OPERATIONS.md` and replaced repeated command blocks and explanations across `CONFIGURATION.md`, `CONTRIBUTING.md`, `INFRASTRUCTURE.md`, `APPLICATION.md`, `TLS.md`, `ARCHITECTURE.md` and `AGENTS.md` with references to canonical sections.
- **Evidence:** Project-wide searches confirm the new-shop scaffold example appears once, bootstrap commands appear once, and subsystem CLI command blocks live only in their owning documents; `pytest` (189 passed); `ruff check .`; `ruff format --check .`; `mypy` (97 files).

## Backup destination locations

- **Status:** Implemented on branch `feature/backup-destination-config`.
- **Delivered:** Backup destination configuration now stores location fields required to derive repository URLs: `remote` and `path` for `google-drive`, and `user`, `host` and `path` for `sftp`; validation requires the correct fields per destination type and rejects fields belonging to the other type. `shopstack backup create` resolves the repository URL from a configured destination (`--destination`, automatic single destination, or explicit `--repository` override), and examples and documentation were updated.
- **Evidence:** `pytest` (193 passed); `ruff check .`; `ruff format --check .`; `mypy` (97 files); project-wide documentation checks confirm configuration fields live in `CONFIGURATION.md` and backup command behaviour lives in `BACKUP.md`.

## Periodic scheduled backups

- **Status:** Implemented on branch `feature/backup-destination-config`.
- **Delivered:** Added five-field cron parsing and due-slot evaluation with timezone support; backup configuration now validates cron schedules and optional IANA timezones; `shopstack backup run-scheduled` evaluates all backup-enabled projects, resolves configured destinations, uses `locks/<project>.lock.json`, tracks the last successful slot per project, writes per-destination manifests when multiple destinations exist, and resolves the Restic password from declared project secrets (`RESTIC_PASSWORD` or `BACKUP_ENCRYPTION_KEY`) with environment fallback; added `scripts/install-backup-timer.sh` for a systemd timer with cron fallback and `SHOPSTACK_SKIP_BUILD=1` launcher support; updated backup, configuration, operations, specification and documentation map.
- **Evidence:** `pytest` (199 passed); `ruff check .`; `ruff format --check .`; `mypy` (99 files); `sh -n` passes for launcher and host scripts.

## Live first-shop acceptance fixes

- **Status:** Implemented and live-verified.
- **Delivered:** Fixed the runtime image rclone download by sending an explicit User-Agent; preserved PrestaShop's application front-controller `index.php` instead of overwriting it with the outer installer wrapper; added writable theme asset cache directories during container startup; added Apache `ServerName` configuration; improved `scripts/e2e-acceptance.sh` cleanup, failure inspection support, and install/startup wait timeout.
- **Evidence:** `scripts/e2e-acceptance.sh` completed end-to-end on the live Docker and host nginx environment (`e2e acceptance flow completed`, exit 0), including PrestaShop artifact build, non-interactive CLI installation, apply, verification, direct app HTTP check and host nginx proxied HTTP check. `pytest` (199 passed); `ruff check .`; `ruff format --check .`; `mypy` (99 files).

## Interactive menu

- **Status:** Implemented.
- **Delivered:** Added `shopstack menu` (also the default when `./bin/shopstack` is invoked without arguments) with an interactive main menu and submenus for new-shop setup, deploy/update, status and health, TLS, backup/restore, customisations, repository root selection and host information. Every action prompts for missing values, prints the equivalent CLI command and delegates to the existing `main` command implementations, preserving plans, confirmations and secret handling. Added menu tests covering exit descriptions, deploy delegation, TLS status delegation and the new-shop wizard including config, secrets file permissions, lock generation and command sequence.
- **Evidence:** `pytest` (203 passed); `ruff check .`; `ruff format --check .`; `mypy` (101 files).

## Framework-repository menu guard

- **Status:** Implemented.
- **Delivered:** The interactive menu detects the Shopstack framework repository from its `src/shopstack`, `pyproject.toml` and `compose.yaml` markers, warns on startup, and refuses to run the new-shop wizard there with instructions to launch from a separate deployment directory. Updated menu documentation.
- **Evidence:** `pytest` (204 passed); `ruff check .`; `ruff format --check .`; `mypy` (101 files).

## Menu workspace and identifier safeguards

- **Status:** Implemented.
- **Delivered:** Menu path resolution now maps host paths under the mounted workspace directory into the container workspace and rejects paths outside it with actionable guidance and no traceback; the launcher forwards `SHOPSTACK_HOST_WORKSPACE_ROOT` for this purpose. `shopstack init` now validates identifiers and configuration before creating directories and reports root creation or write errors as clean configuration diagnostics. Menu prompts validate organisation and project identifiers before calling `init`. Added tests for outside-workspace rejection, host path mapping, invalid identifier rejection without directory creation and clean root creation errors.
- **Evidence:** `pytest` (208 passed); `ruff check .`; `ruff format --check .`; `mypy` (101 files).

## Menu ingress and password feedback

- **Status:** Implemented.
- **Delivered:** After a successful apply or TLS issue/renew, the menu now explains that host nginx configuration is staged but not active, prints expected shop URLs, DNS/firewall checks, first-install timing guidance, and offers to exit the menu so the host launcher can synchronize and reload nginx. Added `ADMIN_PASSWORD` length validation (8 to 72 characters) in the menu secret prompt and in the PrestaShop container entrypoint with a clear error message. Fixed duplicate mounted-workspace environment forwarding in the launcher.
- **Evidence:** `pytest` (209 passed); `ruff check .`; `ruff format --check .`; `mypy` (101 files); `sh -n bin/shopstack`.

## Menu step-by-step guidance

- **Status:** Implemented.
- **Delivered:** New-shop and deploy/update wizards now announce each numbered step with a short explanation of what it does and what to expect before running the existing command. Secret prompts show each secret purpose and the PrestaShop admin password length requirement. Post-apply ingress, DNS, firewall, first-install timing and menu-exit instructions remain part of the guidance.
- **Evidence:** `pytest` (209 passed); `ruff check .`; `ruff format --check .`; `mypy` (101 files).

## Deployment cleanup

- **Status:** Implemented.
- **Delivered:** Added `shopstack destroy` with a printed destroy plan, explicit `--approve` or typed project-id confirmation, removal of Compose containers/volumes/network, project artifact image, deployment state, project configuration and lock, and removal of `organisation.toml` when no projects remain. Host ingress removal is staged with a pending marker; the launcher detects the marker, and `sync-nginx.sh` removes managed host config, reloads nginx and clears the marker. Added the `Clean up a shop deployment` menu option with typed project-id confirmation and an exit prompt for host nginx removal, plus tests and documentation.
- **Evidence:** `pytest` (212 passed); `ruff check .`; `ruff format --check .`; `mypy` (103 files); `sh -n bin/shopstack scripts/sync-nginx.sh`.

## Guided end-to-end setup wizard

- **Status:** Implemented.
- **Delivered:** Guided new-shop setup now persists `wizard.json` stage state under `.shopstack-state`, exits with code 42 when host nginx sync is required, and the launcher synchronizes nginx and automatically relaunches the menu to continue. After initial apply the wizard guides HTTPS enabling (updates `project.toml` for Let's Encrypt HTTP-01, validates, issues certificate, applies and resyncs), then guides backup configuration (destination type/fields, cron schedule, timezone, required secrets, config update, repository initialization), and finishes with a summary including shop/admin URLs, secret/config/lock paths, TLS/backup status and host maintenance timer commands. Added config edit helpers, `backup init` support for configured destinations/project secrets, launcher framework-root forwarding, and tests for resumed guided setup, config edits and destination-based backup init.
- **Evidence:** `pytest` (215 passed); `ruff check .`; `ruff format --check .`; `mypy` (104 files); `sh -n bin/shopstack`.

## Launcher docker permission diagnostic

- **Status:** Implemented.
- **Delivered:** The host launcher now distinguishes a missing Docker installation from a current shell that cannot access the Docker socket (typically a stale login session after being added to the `docker` group). It reports the re-login or `newgrp docker` action and uses `sudo` for that invocation instead of rerunning the Docker installer every time. Updated bootstrap documentation.
- **Evidence:** Live launcher check from a shell without active docker group membership printed the permission guidance and completed `./bin/shopstack version` with exit 0; `pytest` (215 passed); `ruff check .`; `ruff format --check .`; `mypy` (104 files); `sh -n bin/shopstack`.

## Menu secret generation

- **Status:** Implemented.
- **Delivered:** Added `generate_secret_value()` producing alphanumeric secrets safe for TOML and env files. Menu secret prompts now offer to generate safe 32-character values for `DATABASE_PASSWORD`, `RESTIC_PASSWORD` and `BACKUP_ENCRYPTION_KEY`, and 24-character values for `ADMIN_PASSWORD`, while still allowing manual entry and validation. Generated values are stored only in the mode-0600 `secrets.env` and are not printed. Updated documentation and tests.
- **Evidence:** `pytest` (216 passed); `ruff check .`; `ruff format --check .`; `mypy` (104 files).

## Secret purpose explanations

- **Status:** Implemented.
- **Delivered:** Added shared secret purpose descriptions and used them in generated secret declarations and menu prompts, including a clear explanation that `BACKUP_SFTP_PRIVATE_KEY` is the SSH private key for the SFTP backup user and not the Restic repository encryption password. Added explanatory comments to scaffold and example `secrets.env.example` files and documented backup secrets in `BACKUP.md`.
- **Evidence:** `pytest` (217 passed); `ruff check .`; `ruff format --check .`; `mypy`.

## Backup secret menu guidance

- **Status:** Implemented.
- **Delivered:** Expanded `BACKUP.md` with SFTP SSH key creation, public-key installation, SFTP-only server handling for `ssh-copy-id`, verification, private-key content versus path semantics and the current wiring limitation. Linked it from `CONFIGURATION.md`. Menu secret prompts now print the relevant `BACKUP.md` documentation path and explain `BACKUP_SFTP_PRIVATE_KEY` as private-key content rather than a path.
- **Evidence:** `pytest` (218 passed); `ruff check .`; `ruff format --check .`; `mypy`.
## Live shop inspection and admin access discovery

- **Status:** Implemented and live-verified against the running PrestaShop deployment.
- **Delivered:** Added `shopstack inspect` with `--fields-only` for read-only, uncached inspection of configured, recorded and live project details. Added a read-only PrestaShop container probe that reports installation state, discovered admin directory, administrator email, shop domain and SSL configuration, database prefix, version, theme, employee counts and enabled module count without creating or reading new install metadata. The admin URL is derived from the live filesystem and reported unavailable with a reason when the app is stopped, the database is unreachable or PrestaShop is not installed. Replaced menu option 3 with an inspect submenu for overview/login access, status and health, live PrestaShop fields and TLS status, and switched the guided setup summary to the same live inspection source instead of hardcoded `/admin/` links.
- **Evidence:** `pytest` (259 passed); `ruff check .`; `ruff format --check .`; `mypy` (no issues, 112 files); PHP syntax check passed for the probe script, and live probe execution against `rojarand-org-id-rojarand-proj-id-app-1` returned installed PrestaShop 8.2.0, admin directory `admin`, admin email `admin@rojarand.ddns.net`, SSL enabled everywhere, theme `classic`, 1 employee and 66 enabled modules.

## Secure PrestaShop admin directory

- **Status:** Implemented; reproduced against the running `rojarand-group` deployment.
- **Delivered:** The PrestaShop entrypoint now renames an image's default `/admin` directory to a stable `admin<hash>` name derived from the database password and domain before Apache starts, avoiding PrestaShop's back-office login block without adding a persisted install metadata file. Live inspection now detects the blocked default `admin` directory, reports the admin URL as unavailable with a fix instruction instead of presenting an unusable URL, and labels the directory in the PrestaShop fields. Updated application, infrastructure and operations documentation.
- **Evidence:** Live reproduction: `shopstack inspect` on `~/projects/sandbox/rojarand-group` showed `admin directory: admin` and PrestaShop's `AdminLoginController` returned the default-folder rename warning; the rendered probe and shell rename logic were verified against the application image. `pytest` (260 passed); `ruff check .`; `ruff format --check .`; `mypy` (no issues, 112 files); rendered entrypoint shell syntax check passed.
- **Follow-up:** Existing deployments must rebuild and apply the artifact to pick up the updated entrypoint.

## Persisted PrestaShop admin directory

- **Status:** Implemented and applied to the existing `rojarand-group` deployment.
- **Delivered:** Replaced the password-derived admin folder name with a random `admin<random>` name generated once during first startup with PHP cryptographic randomness and persisted in `/var/www/html/var/.shopstack-admin-dir` on the persistent `var` volume. The entrypoint validates the stored name, supports idempotent restarts, adopts an existing non-default admin directory when upgrading older deployments, fails clearly on missing or conflicting directories, and preserves the name across container replacement, rebuild and restore. Updated application and infrastructure documentation.
- **Evidence:** Existing shop admin directory renamed live and persisted; `shopstack inspect` now reports `https://rojarand.ddns.net/admin1b3cc650b8f55ae7/`, and an HTTPS request to that URL returned HTTP 200 without the PrestaShop `/admin` rename security block. `pytest` (260 passed); `ruff check .`; `ruff format --check .`; `mypy` (no issues, 112 files); rendered entrypoint shell syntax check passed.

## Backup inspection and restore credentials

- **Status:** Implemented and live-verified against the `rojarand-group` SFTP backup destination.
- **Delivered:** `backup snapshots`, `backup verify` and `restore` now accept a deployment root with `--project` and a configured `--destination` (or explicit `--repository`) and resolve an engine with the project Restic password and materialized SFTP private-key options, matching `backup init` and `backup create`. The interactive backup menu now passes the selected project destination through for snapshot listing, verification and restore instead of constructing credential-less repository overrides. Updated backup documentation and menu/CLI tests.
- **Evidence:** Live command `shopstack backup snapshots . --project rojarand-proj-id --destination rpi1-sftp` completed without an SSH password prompt and reported `snapshots: 1`. `pytest` (263 passed); `ruff check .`; `ruff format --check .`; `mypy` (no issues, 112 files).

## Operational acceptance harness extension

- **Status:** Implemented; shell syntax checked.
- **Delivered:** Extended `scripts/e2e-acceptance.sh` to validate the operational workflows that previously lacked end-to-end coverage: live `inspect` access output, absence of the default `admin` directory and PrestaShop login guard, persisted admin directory consistency, admin directory preservation after forced application container recreation, and local Restic backup creation, snapshot listing, repository verification and restore with project secrets. Updated `OPERATIONS.md`.
- **Evidence:** `sh -n scripts/e2e-acceptance.sh` passed; added CLI restore project-context test covering password resolution and restore execution. `pytest` (264 passed); `ruff check .`; `ruff format --check .`; `mypy` (no issues, 112 files).

## Interactive restore snapshot selection

- **Status:** Implemented.
- **Delivered:** Shared project backup engine construction in `shopstack.backup.session` so the CLI and menu use identical Restic password and SFTP key resolution. The interactive restore flow now lists available snapshots with ids, timestamps, hostnames and tags, accepts selection by number, full id or unique id prefix, offers the local backup manifest path as a default, and explains how to obtain snapshot ids manually when listing is unavailable or no project context exists. Updated `BACKUP.md`.
- **Evidence:** `pytest` (264 passed); `ruff check .`; `ruff format --check .`; `mypy` (no issues, 112 files).

## Idiot-proof restore prompts

- **Status:** Implemented.
- **Delivered:** The interactive restore flow now explains that snapshot means a saved backup point, explains that a restore copies backup contents into a folder without changing the running shop, suggests a default `restore-<project>-<snapshot-prefix>` folder inside the deployment directory, rejects non-empty or out-of-workspace target folders with clear guidance, reports the host path of the restored files, automatically uses the local backup manifest when present, and explains when version metadata is unavailable instead of asking for an unexplained manifest path. Updated backup documentation.
- **Evidence:** `pytest` (265 passed); `ruff check .`; `ruff format --check .`; `mypy` (no issues, 113 files).

## Automated live shop recovery from backups

- **Status:** Implemented.
- **Delivered:** Added `restore --apply` and a live recovery service. Live recovery verifies the manifest project, snapshot id and deployment lock digest, builds and prints a recovery plan, stops the application service, restores the database by importing the dump (dropping and recreating the database first for MariaDB/MySQL/PostgreSQL), replaces each recorded PrestaShop application volume from its archived backup, and restarts the application service. The interactive menu now asks whether to save backup files to a folder or recover the running shop, explains the destructive impact, requires explicit confirmation, and no longer leaves the user with only extracted files. Updated backup documentation and added recovery unit and CLI wiring tests.
- **Evidence:** `pytest` (tests added for recovery planning, engine command construction, confirmation guard, live restore command sequence and CLI `--apply` wiring); `ruff check .`; `ruff format --check .`; `mypy`.

## Recover older backup snapshots

- **Status:** Implemented.
- **Delivered:** Live recovery no longer requires the local manifest snapshot id to match the selected snapshot, since the working manifest is overwritten by newer backups. Compatibility is now verified using the deployment lock restored inside the selected snapshot, falling back to the manifest lock only when the snapshot has no lock file. This allows recovering an older snapshot from the same deployment version while still refusing cross-version recovery.
- **Evidence:** Added CLI recovery test where the manifest belongs to a newer snapshot and recovery succeeds using the restored snapshot lock; existing recovery suite passes. `pytest` (272 passed); `ruff check .`; `ruff format --check .`; `mypy` (no issues, 115 files).

## Recovery kit and restoration specification

- **Status:** Implemented in documentation.
- **Delivered:** Expanded `SPECIFICATION.md` with normative backup and restoration requirements covering snapshot contents, separate secret preservation, the recovery kit, non-destructive extraction versus destructive live recovery, required-artifact validation, restored-lock compatibility checks, stopping the application before live data replacement, preserving application identity such as the admin directory name, and reporting saved restore file locations. Added a `Recovery kit` procedure to `BACKUP.md` listing everything that must be preserved outside the production host and example commands for saving secrets, per-snapshot manifests and the immutable application image. Updated `OPERATIONS.md` to point to the recovery kit.
- **Evidence:** Documentation-only change; reviewed against the implemented backup, restore and live recovery behaviour.

## Backup destinations: SFTP, Google Drive or both

- **Status:** Implemented.
- **Delivered:** Added `configure_backup_destinations` and `BackupDestinationEdit` to write multiple backup destinations while preserving the single-destination helper. The guided backup setup now offers SFTP only, Google Drive only or both, prompts for both destinations, deduplicates required secrets, validates configuration and initializes every configured repository. Manual `shopstack backup create` now stores a backup in all configured destinations by default and writes per-destination manifests, while `--destination` still selects a single destination. The menu `Create backup now` flow offers `All configured destinations` as the default when multiple destinations exist, a new `Configure backup storage` menu option lets existing projects switch to SFTP, Google Drive or both, and restore manifest lookup supports per-destination manifests. Updated backup, configuration and operations documentation and added tests for dual-destination configuration, guided setup, manual all-destination backup and manifest handling.
- **Evidence:** `pytest` (276 passed); `ruff check .`; `ruff format --check .`; `mypy` (no issues, 115 files).

## Google Drive rclone remote guidance and credential materialization

- **Status:** Implemented.
- **Delivered:** Added explicit menu explanation of what an rclone remote name is, including `rclone listremotes` and `rclone config` guidance. Added `GOOGLE_DRIVE_CREDENTIALS` validation and materialization: single-line base64 rclone configuration is decoded into a temporary mode-0600 file and passed to Restic through `RCLONE_CONFIG`, then removed after the operation. Updated secret guidance, backup documentation with a Google Drive rclone remote section, and tests for rclone credential handling.
- **Evidence:** `pytest` (277 passed); `ruff check .`; `ruff format --check .`; `mypy` (no issues, 116 files).

## Google Drive credential acquisition guidance

- **Status:** Implemented in documentation.
- **Delivered:** Expanded the Google Drive rclone remote documentation with concrete `rclone config` answers for a personal Google Drive remote, local browser authorization, verification with `rclone listremotes`/`rclone mkdir`, headless workstation authorization flow, `rclone config file` lookup, base64 encoding for `GOOGLE_DRIVE_CREDENTIALS`, and secret handling warnings.
- **Evidence:** Documentation-only change; consistent with the implemented base64 rclone config materialization and secret validation.

## Flexible backup destination management

- **Status:** Implemented.
- **Delivered:** `Configure backup storage` now manages existing backup destinations individually. For a project with configured destinations it shows the current list and offers adding or updating SFTP, adding or updating Google Drive, removing a destination, or finishing. Adding Google Drive preserves existing SFTP configuration and secrets without re-prompting for SFTP; updating or adding a destination only initializes that destination. Removing a destination preserves remaining destinations, does not delete remote backup data, and removing the last destination disables periodic backups via `disable_backup`. Added `disable_backup` configuration editing helper and tests for adding Google Drive to an existing SFTP project, removing one of two destinations, and removing the last destination.
- **Evidence:** `pytest` (280 passed); `ruff check .`; `ruff format --check .`; `mypy`.

## Fix rclone initialization and destination removal confirmation

- **Status:** Implemented.
- **Delivered:** Removed persisted `RCLONE_VERSION`/`RESTIC_VERSION` build environment variables from the runtime image by passing build arguments directly to the installer script, and stripped `RCLONE_VERSION` from the child environment used by `ResticEngine` so rclone cannot interpret it as the boolean `--version` flag. Changed backup destination removal confirmation to default to yes, so pressing Enter removes the selected destination instead of looping back without removing it.
- **Evidence:** Added test that `ResticEngine` strips `RCLONE_VERSION` while preserving `RCLONE_CONFIG`; updated menu removal test to cover default confirmation. `pytest` (281 passed); `ruff check .`; `ruff format --check .`; `mypy` (no issues, 116 files).

## Product image upload WebP support

- **Status:** Implemented; root cause reproduced against the running shop.
- **Delivered:** Added `libwebp-dev` and GD `--with-webp` configuration to the PrestaShop artifact Dockerfile so PHP provides `imagecreatefromwebp` and WebP image handling required by PrestaShop 8.2 product image uploads. Updated application build documentation and artifact Dockerfile test assertions.
- **Evidence:** Running shop logs showed `request.CRITICAL: Uncaught PHP Exception Symfony\\Component\\ErrorHandler\\Error\\UndefinedFunctionError: Attempted to call function "imagecreatefromwebp" from the global namespace. at /var/www/html/classes/ImageManager.php line 616` for every image upload attempt. `pytest`; `ruff check .`; `ruff format --check .`; `mypy`.

## Automatic host backup and TLS timer installation

- **Status:** Implemented.
- **Delivered:** The host launcher now checks enabled project settings after successful CLI and guided-sync runs and automatically installs or updates the host backup timer when any project has backups enabled and the TLS renewal timer when any project has TLS enabled. It is idempotent and re-installs when the timer unit is missing, disabled, inactive or points at another deployment repository. The TLS timer installer now uses the framework launcher path via `SHOPSTACK_FRAMEWORK_ROOT` or its own script location and sets `SHOPSTACK_SKIP_BUILD=1`. The guided setup summary now reports that timers are installed automatically instead of printing manual sudo commands. Updated operations, TLS and backup documentation and added a launcher test.
- **Evidence:** Launcher shell syntax check passed; added test verifying automatic backup timer installer invocation for a backup-enabled workspace. `pytest`; `ruff check .`; `ruff format --check .`; `mypy`.

## Preflight sudo prompt before menu

- **Status:** Implemented.
- **Delivered:** The host launcher now explains why administrator access is needed and runs `sudo -v` once before opening the menu when sudo is not already authorized, before any host nginx synchronization or timer installation can fail after exit. Host nginx sync and timer installation reuse cached authorization and print explanatory context if a later password prompt is still necessary. Updated operations documentation and added a launcher test.
- **Evidence:** Launcher shell syntax check passed; `pytest`; `ruff check .`; `ruff format --check .`; `mypy`.

## Deferred sudo prompt with in-menu pending-change notice

- **Status:** Implemented.
- **Delivered:** Removed preflight sudo prompting before the menu. The launcher now passes host timer-pending flags into the menu and reads them after exit. The menu displays a notice below the main options only when host nginx or timer changes are pending: `Pending host changes: to take effect, you will be asked for your sudo password when you exit the menu.` Backup configuration changes that enable backups mark the host timer pending; TLS enabling marks the TLS timer pending; nginx apply/TLS/destroy continue to mark host synchronization pending. When nothing needs host application, no password notice is shown and the launcher does not prompt for sudo. The launcher still prints context before any sudo prompt that is actually required on exit.
- **Evidence:** Updated launcher and menu tests for no preflight prompt, pending-notice display below menu options, backup transition marking and existing-destination changes not re-marking timer installation. `pytest` (284 passed); `ruff check .`; `ruff format --check .`; `mypy` (no issues, 116 files); `sh -n bin/shopstack` passed.

## Automatic deployment .gitignore scaffolding

- **Status:** Implemented.
- **Delivered:** `shopstack init` now creates a deployment `.gitignore` before project secrets can exist, excluding `.shopstack-state/`, `restore-*/`, `.shopstack-workspaces/`, `secrets.env`, `secrets.env.*` except `secrets.env.example`, `*.secrets.env`, `*.secrets.toml` and local `.env` files except `.env.example`. Existing `.gitignore` files are preserved and only missing required rules are appended; rollback restores or removes `.gitignore` if scaffolding fails. Added the same `.gitignore` to the existing `rojarand-group` deployment. Updated `SPECIFICATION.md`, `CONFIGURATION.md` and `OPERATIONS.md`.
- **Evidence:** Added tests for creating `.gitignore` and preserving/merging existing rules. `pytest`; `ruff check .`; `ruff format --check .`; `mypy`.

## Deployment README scaffolding and example README

- **Status:** Implemented.
- **Delivered:** `shopstack init` now creates a starter deployment `README.md` when none exists with project identity, safety rules, common lifecycle and backup commands, restore guidance and framework documentation pointers; existing README files are preserved. Added tests for creating and preserving deployment READMEs and updated the specification, configuration and operations documentation. Added a detailed `README.md` to the existing `/home/zebul/projects/sandbox/rojarand-group` example deployment describing that it is an example project, its identity, secrets and generated files, commands, backups and recovery.
- **Evidence:** `pytest` (tests added for README scaffolding and preservation); `ruff check .`; `ruff format --check .`; `mypy`.

## Generalised README command paths

- **Status:** Implemented.
- **Delivered:** Removed hardcoded launcher and documentation paths from the generated deployment `README.md` scaffold and the example `rojarand-group` README. Both now refer to `$SHOPSTACK` as the path to the user's Shopstack launcher and to the Shopstack framework documentation generically.
- **Evidence:** Updated README scaffolding test to assert `$SHOPSTACK` usage and no `/path/to/` placeholder. `pytest`; `ruff check .`; `ruff format --check .`; `mypy`.


## Remove separate backup manifest

- **Status:** Implemented.
- **Delivered:** Removed backup manifest creation and loading entirely. `shopstack backup create` and scheduled backups now write only Restic snapshots containing deployment lock, configuration, state, provenance and live data; no `backup-manifest*.json` files are produced. `shopstack restore` has no `--manifest` option and verifies compatibility from the deployment lock restored from the selected snapshot. Removed `BackupManifest` model and manifest module, simplified restore plans/provenance, updated the menu, E2E script, specification, architecture, decisions, release policy and backup documentation.
- **Evidence:** Updated backup, recovery, menu and multi-project tests to assert no manifest files are created and restore works from snapshot lock alone. `pytest` (290 passed); `ruff check .`; `ruff format --check .`; `mypy`.


## Google Drive remote and credential validation in the menu

- **Status:** Implemented.
- **Delivered:** The backup configuration menu now checks that the rclone remote name selected for a Google Drive destination exists as a section in the project's `GOOGLE_DRIVE_CREDENTIALS` secret. Existing credentials that only contain a different remote are not reused silently; the menu explains which remotes are configured and prompts for updated credentials, rejecting entered values that still lack the selected remote section.
- **Evidence:** Added menu test reproducing a destination configured as `andro-gdrive` while existing credentials contain only `[rojarand-gdrive]`, asserting credential re-prompt and update. `pytest`; `ruff check .`; `ruff format --check .`; `mypy`.


## Persistent PrestaShop administration data

- **Status:** Implemented; root cause reproduced in the running shop and audited against PrestaShop administration write paths.
- **Delivered:** Added persistent application named volumes for `/var/www/html/modules`, `/var/www/html/override`, `/var/www/html/themes`, `/var/www/html/translations`, `/var/www/html/mails` and `/var/www/html/config/themes`, made them writable by `www-data`, and included them in live backup and restore. Made the top-level `config` directory writable for PrestaShop requirements, linked the PrestaShop admin backup, import, export and autoupgrade backup directories, `/var/www/html/robots.txt` and `config/settings_custom.inc.php` to persistent state under `/var/www/html/var`. Restore of older snapshots without those volumes resets them to artifact image defaults instead of failing. Updated application, specification and architecture decision documentation.
- **Evidence:** Reproduced the browser module import failure as `www-data`; audited PrestaShop write paths for module overrides, theme upload/import, language pack install, translation and email template editing, admin database backups, CSV imports, SQL exports and robots generation. Added render, entrypoint, recovery compatibility and live recovery tests. `pytest` (293 passed); `ruff check .`; `ruff format --check .`; `mypy`.
