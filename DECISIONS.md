# Shopstack Architecture Decisions

This file records durable decisions and their rationale. Superseded decisions should remain visible with a status and replacement reference.

## ADR-001 — Project and framework name

**Status:** Accepted  
**Decision:** The project, repository, Python package and CLI are named `shopstack`.  
**Rationale:** The name is not tied to PrestaShop or PHP and can cover multiple shop/application integrations.

## ADR-002 — General-purpose framework

**Status:** Accepted  
**Decision:** Shopstack is an application-agnostic framework with application-specific integrations. PrestaShop is the initial integration; future candidates include WooCommerce and Magento.  
**Rationale:** Avoid coupling infrastructure lifecycle and configuration to one application.

## ADR-003 — Python implementation

**Status:** Accepted  
**Decision:** Implement the framework in Python.  
**Rationale:** Python provides a practical ecosystem for CLI tools, configuration schemas, orchestration and testing.

## ADR-004 — Docker-controlled Python runtime

**Status:** Accepted  
**Decision:** Run Shopstack inside a versioned Docker execution environment; do not require Python on the host.  
**Rationale:** Reproducible execution and consistent developer/CI/operator environments. The Python version is independent of application PHP versions.

## ADR-005 — Initial infrastructure backend

**Status:** Accepted  
**Decision:** Docker Compose is the only initial infrastructure backend.  
**Rationale:** Keep the first implementation focused while preserving a provider boundary for future backends.

## ADR-006 — Per-project customisation repositories

**Status:** Accepted  
**Decision:** Each shop/project has a separate customisation repository containing only deltas from upstream application source.  
**Rationale:** Isolate project-specific changes and avoid maintaining full upstream forks.

## ADR-007 — Customisation capture workflow

**Status:** Accepted  
**Decision:** Use hybrid capture: automatic change detection and classification suggestions, followed by manual review and approval. Never commit automatically.  
**Rationale:** Reduce repetitive work without allowing accidental or unreviewed source changes.

## ADR-008 — Backup destinations

**Status:** Accepted  
**Decision:** Initial backup destinations are Google Drive and a remote Linux disk/host accessed securely.  
**Rationale:** Provide an off-host cloud destination and an independently administered remote storage destination.

## ADR-009 - Backup engine candidate

**Status:** Accepted

**Decision:** Use Restic as the common backup engine, with rclone for Google Drive and SFTP for remote Linux storage. Both binaries are pinned in the runtime image.

**Rationale:** One repository/verification/encryption model across destinations; validated in M9.

## ADR-010 — Let's Encrypt lifecycle

**Status:** Accepted  
**Decision:** Shopstack manages Let's Encrypt issuance and automatic renewal, with safe deployment and reload of renewed certificates.  
**Rationale:** TLS should be a standard automated infrastructure capability rather than a manual per-server task.

## ADR-011 — Documentation separation

**Status:** Accepted  
**Decision:** Keep architecture, requirements, implementation plan, decisions and operations documentation in separate files.  
**Rationale:** Architecture and requirements describe the system; milestones record delivery history and should not become the architecture.

## ADR-012 - Python runtime and dependency lock policy

**Status:** Accepted

**Decision:** Pin the Shopstack execution image to Python 3.13.5 (`python:3.13.5-slim-bookworm`) and manage locked dependencies with `uv` (`uv.lock` committed; Docker and CI use `uv sync --frozen`). Direct dependencies and the `uv` tool version are pinned exactly.

**Rationale:** Reproducible execution does not depend on host Python or floating package resolution. Python upgrades are deliberate, reviewable changes across the image, metadata, lock file and tests.

## ADR-013 - Configuration format and precedence

**Status:** Accepted

**Decision:** Store non-secret desired configuration in TOML with explicit `schema_version` values. Resolve in the deterministic order of built-in defaults, global defaults, organisation defaults and project settings, with recursive mapping merge and replacement of lists/scalars. Keep secrets in a separate project `secrets.env` file with restrictive permissions, with environment variables named after declared secrets as an additional source (file values take precedence), and never include secret values in diagnostics or output.

**Rationale:** Standard-library TOML parsing avoids parser ambiguity, strict schemas catch unknown or mistyped fields, and a fixed layer order makes shared defaults predictable without allowing generated state or secrets to mix into desired configuration.

## ADR-014 - Compatibility catalog and deterministic locks

**Status:** Accepted

**Decision:** Ship version compatibility metadata as a validated TOML catalog packaged with Shopstack. Resolve stable versions deterministically, record exact versions and immutable image digests in sorted-key JSON lock files without timestamps, and make restore mode validate and consume an existing lock without invoking version selection. `latest-patch` preserves the existing lock's major.minor when a baseline lock is supplied and behaves as latest stable for new locks.

**Rationale:** Separating compatibility metadata from configuration and generated locks keeps desired state reviewable while producing reproducible outputs. Deterministic lock serialization allows byte-level comparison, and restore-time validation rejects unavailable or incompatible recorded versions instead of silently upgrading.

## ADR-015 - Docker Compose provider and reconciliation planner

**Status:** Accepted; web service portion superseded by ADR-024

**Decision:** Represent infrastructure as provider-agnostic services (application, database, web, cache) rendered deterministically from a validated configuration and deployment lock into Docker Compose. Classify desired-vs-observed differences as create, update, replace, delete, no-op or unknown. Record a per-service configuration digest in container labels so repeated plans converge to no-op, and gate destructive actions (delete, replace) behind explicit confirmation.

**Rationale:** A pure planner over normalized desired/observed state keeps idempotency testable without Docker. Container labels provide a reliable observed-configuration signal, and explicit confirmation prevents accidental destructive changes.

## ADR-016 - Host bootstrap for Docker prerequisites

**Status:** Accepted

**Decision:** Shopstack ships a host-side POSIX shell bootstrap (`bin/shopstack` launcher and `scripts/install-docker.sh`) that detects a missing Docker Engine or Compose v2 plugin, installs them idempotently through the host package manager, builds the pinned runtime image, and then runs the CLI inside the container. The bootstrap does not require Python on the host.

**Rationale:** Docker is Shopstack's execution prerequisite and is installed by Shopstack itself rather than treated as a separately provisioned dependency. A shell bootstrap resolves the ordering constraint (the containerized CLI cannot install its own host daemon) while preserving the no-host-Python rule. Installation is idempotent and requires explicit root privileges.

## ADR-017 - Deployment state and drift detection

**Status:** Accepted

**Decision:** Record applied deployment state (project, platform, config revision, lock digest, per-service image/config digest and resource identifiers) as deterministic JSON in a state directory separate from desired configuration, together with the applied Compose file. `shopstack status` compares recorded state against live state and reports drift; `shopstack verify` checks container running state, volumes and networks, both without changing desired configuration.

**Rationale:** Recording what was applied makes discrepancies observable and auditable, and keeping generated state in a gitignored directory preserves the separation between desired configuration and generated state.

## ADR-018 - Application artifact build pipeline

**Status:** Accepted

**Decision:** Build the PrestaShop application as an immutable image by retrieving the pinned upstream archive, verifying its SHA-256, extracting it into a clean build context, layering it onto the locked PHP runtime image with a deterministic Dockerfile, and recording provenance (upstream URL/checksum, base image, artifact image/digest, customisation revision, tooling versions). The rendered application service uses the deterministic artifact image name, and health checks use an HTTP probe integrated into `shopstack verify`.

**Rationale:** Immutable artifacts make the deployed application runtime reproducible and auditable, matching the upstream archive to its verified checksum and the recorded lock.

## ADR-019 - Project customisation capture

**Status:** Accepted

**Decision:** Capture project customisations as deltas from a pinned upstream baseline. A development workspace holds the extracted baseline and a manifest of file digests; `shopstack changes` detects added/modified/deleted/renamed files; `shopstack capture` proposes classifications, excludes runtime/cache/upload/secret paths by default, and writes approved deltas (new files, unified patches, deletions) into a per-project customisation repository without committing.

**Rationale:** Deltas keep customisation repositories small and reviewable, and never auto-committing keeps every captured change explicit and auditable.

## ADR-020 - Patch reconciliation

**Status:** Accepted

**Decision:** Store each captured patch with metadata (source path, SHA-256 checksum, deterministic application order) and the upstream baseline version/checksum it was made against. Reconcile patches against a new baseline by applying them directly where the context still matches, falling back to a line-based three-way merge (base/ours/theirs); report conflicts explicitly and block builds on unresolved conflicts.

**Rationale:** Deterministic ordering and explicit conflict reporting ensure customisations are never silently dropped or silently accepted during upstream upgrades.

## ADR-021 - TLS certificate lifecycle

**Status:** Accepted

**Decision:** Manage TLS through ACME (Let's Encrypt and compatible test servers) with pluggable HTTP-01 and DNS-01 challenge solvers behind interfaces. Persist account keys, private keys and issued certificates in the project state directory with restrictive permissions; validate a renewed certificate before deploying and reloading the proxy, and never replace a valid certificate on renewal failure.

**Rationale:** A pluggable challenge model supports both challenge types and local test servers, while validation-before-deploy and restrictive storage keep renewal safe and secrets protected.

## ADR-022 - Backup and restore subsystem

**Status:** Accepted

**Decision:** Back up a project's lock, state and configuration through Restic. Verify the repository before restore, require explicit confirmation for the destructive restore, and restore the exact recorded snapshot without re-resolving versions. The restore compatibility source is the deployment lock and configuration included inside the snapshot; this decision is superseded in part by ADR-026, which removes the separate backup manifest file.

**Rationale:** Verification and explicit confirmation keep the destructive restore safe; exact versions remain auditable through the archived deployment lock, configuration, state and build provenance.

## ADR-023 - Release and compatibility policy

**Status:** Accepted

**Decision:** Version Shopstack with Semantic Versioning, carry explicit `schema_version` values on configuration, lock and catalog files, pin the supported Python, Docker and platform environment, and record image digests and a committed dependency lock for reproducibility.

**Rationale:** Explicit schema versions and a pinned environment make compatibility guarantees auditable and keep restores reproducible across releases.


## ADR-024 - Host nginx shared ingress

**Status:** Accepted

**Decision:** Run one host-installed nginx instance as the shared ingress for all projects on a host, outside project Docker Compose stacks. The bootstrap installs and starts nginx when missing and reports its installed version to the CLI. Deployment locks record the installed host nginx version, and resolution, apply and restore fail on a mismatch. Each project's application container serves HTTP internally on port 80 and publishes only a deterministic loopback port; rendered host nginx configuration routes the project's domains to that port and terminates TLS when enabled. Shopstack owns only its managed nginx files, validates with `nginx -t`, and reloads nginx only after successful validation.

**Rationale:** Per-project nginx containers cannot share host ports `80` and `443` and duplicate TLS and routing concerns. A shared host reverse proxy matches multi-project hosting, keeps public ports in one place, lets the application artifact carry its own Apache/PHP runtime image, and preserves the no-host-Python rule through a small POSIX host helper. Recording and validating the installed host nginx version avoids silently changing the host package while keeping initial installation aligned with distro package management.

## ADR-025 - First working shop runtime and operations

**Status:** Accepted

**Decision:** Make the PrestaShop artifact a self-contained Apache/PHP runtime with required PHP extensions, an entrypoint that waits for the database and runs the non-interactive PrestaShop CLI installer when `ADMIN_PASSWORD` is declared, and named volumes for PrestaShop writable runtime data. Add `shopstack init` to scaffold organisation/project configuration, stage TLS certificates on issue/renew with a host-shared HTTP-01 webroot and a scheduled `tls renew --all` helper, reject deterministic loopback port collisions across projects, and extend backups to collect database dumps and persistent application volume archives from recorded live deployments.

**Rationale:** These pieces close the gap between configuration/infrastructure provisioning and a usable shop. Keeping code immutable while moving writable runtime paths into named volumes preserves reproducible deployments; non-interactive first install makes a new shop reachable without manual browser steps; and live data collection makes backups actually restorable for shop state.

## ADR-026 - No separate backup manifest

**Status:** Accepted

**Decision:** Do not write or require a separate per-snapshot backup manifest file. Restic snapshots contain the deployment lock, configuration, deployment state, build provenance and restored data. Restore verifies project identity and version compatibility from the deployment lock restored from the selected snapshot and refuses snapshots without a lock or with a mismatched lock.

**Rationale:** Selecting a snapshot is sufficient for restore. Deriving compatibility from the snapshot itself avoids stale or missing manifest files, per-destination manifest bookkeeping and coupling to Git or local state directories. Audit metadata remains available through the archived lock, configuration, state and provenance.

## ADR-027 - Persistent PrestaShop administration data

**Status:** Accepted

**Decision:** Mount `/var/www/html/modules`, `/var/www/html/override`, `/var/www/html/themes`, `/var/www/html/translations`, `/var/www/html/mails` and `/var/www/html/config/themes` as persistent application named volumes, include them in live backups and restore, and make them writable by `www-data` at container start. Link the PrestaShop admin backup, import and export directories and `/var/www/html/robots.txt` to persistent locations under `/var/www/html/var`. Built-in files from the immutable artifact populate new empty volumes; administrative module, override, theme, translation, email and configuration changes persist across container replacement and restore. When restoring a snapshot that predates a volume, reset that volume to the artifact image defaults instead of failing for a missing archive.

**Rationale:** PrestaShop administration supports uploading and installing modules from the browser, which requires write access to the modules directory. Persisting that directory avoids losing installed modules on container replacement or backup restore while older snapshots remain restorable.
