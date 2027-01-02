# Shopstack Architecture

**Status:** Initial architecture baseline  
**Scope:** Framework architecture and intended behaviour, not implementation progress.

## 1. Purpose and scope

Shopstack is a general-purpose declarative infrastructure and application deployment framework. Its first application integration is expected to be PrestaShop, but the framework must not be coupled to PrestaShop-specific assumptions.

The framework manages projects (for example, shops or organisations) using version-controlled configuration. A project may enable or disable optional services and select an application integration, infrastructure components, domains, mail integration, backup destinations and deployment policies.

The initial infrastructure backend is Docker Compose. The architecture should permit additional backends later without requiring application integrations to be rewritten.

## 2. Architectural principles

- **Declarative desired state:** configuration describes what should exist.
- **Git as source of truth:** all non-secret configuration and templates are version-controlled.
- **Reconciliation:** compare desired state with actual state and apply only required changes.
- **Reproducibility:** resolve and record exact compatible versions and image digests.
- **Immutability:** application releases are built as immutable artifacts; production code is not an editable working directory.
- **Separation of concerns:** framework, application integration, infrastructure provider, project configuration, secrets, generated state and runtime data remain distinct.
- **Safe operations:** validate, plan, review, apply and verify are separate steps.
- **Least privilege:** runtime services and credentials receive only the access they need.
- **Explicit extensibility:** optional components are enabled through configuration and schemas, not undocumented server-side edits.

## 3. Repository and project model

The intended repository model has three layers:

1. **Shopstack framework repository** (`shopstack`): Python framework, schemas, compatibility data, templates, provider implementations, tests and documentation.
2. **Organisation/deployment repository:** organisation-wide defaults and one or more project configurations, deployment policies and references to application customisation repositories.
3. **Per-project customisation repository:** only project-specific deltas from the upstream application, such as modules, themes, overrides, configuration overlays and maintained patches.

The upstream application distribution is an external pinned dependency. Shopstack must not maintain a full fork or copy of upstream application source for each shop. A customisation repository stores only deliberate changes.

A project configuration should normally be sufficient to add or modify a shop. Shared defaults may be inherited, with clearly documented precedence.

## 4. Runtime and execution model

### 4.1 Docker-controlled Python runtime

Shopstack is implemented in Python, but Python is not a host prerequisite. The supported execution environment is a Docker image containing:

- a pinned Python runtime;
- locked Python dependencies;
- the Shopstack package and CLI;
- required utilities such as Git and Docker Compose integration tooling.

Shopstack ships a host-side POSIX shell bootstrap that prepares host prerequisites and runs the pinned runtime image without requiring Python on the host. The operational bootstrap procedure is documented in [Bootstrap](OPERATIONS.md#1-bootstrap); its prerequisites and installer behaviour are not repeated here. Shopstack may communicate with the Docker daemon through the supported Docker interface. The execution image and dependencies must be versioned and reproducible.

Development, CI and production administration should use the same declared runtime definition. The Python version used by Shopstack is independent of the PHP version used by a deployed application.

### 4.2 CLI

The command-line interface is named `shopstack`. It should expose explicit lifecycle operations such as:

- `shopstack validate`
- `shopstack resolve`
- `shopstack plan`
- `shopstack apply`
- `shopstack verify`
- `shopstack status`
- `shopstack backup`
- `shopstack restore`
- `shopstack changes`
- `shopstack capture`

Exact argument syntax is an implementation detail to be finalised in the CLI specification. Commands must identify the target project/environment unambiguously.

## 5. Configuration model

Configuration is declarative, schema-validated and version-controlled. It should support:

- global framework defaults;
- organisation-level defaults;
- project-specific settings;
- environment/deployment-specific overrides where explicitly permitted.

A documented precedence order must be deterministic. A proposed order is: framework defaults → organisation configuration → project configuration → explicit deployment override. Secrets are resolved separately and must not be merged into ordinary configuration output.

Configuration schemas must define required fields, types, defaults, allowed values, cross-field constraints and compatibility requirements.

Typical project variables include:

- project identifier and domains;
- application type and application version policy;
- PHP/runtime requirements where applicable;
- database selection and version policy;
- host nginx reverse proxy settings and project domains;
- optional Redis/cache services;
- mail integration (including optional external Mailcow integration);
- SSL certificate strategy;
- backup destinations, schedules and retention;
- resource limits and deployment policies.

Optional services must be disabled unless enabled by configuration or a documented default.

## 6. Version resolution and deployment lock

New deployments may resolve the latest compatible stable versions according to explicit policies. Resolution must produce a lock file that records at least:

- Shopstack release and Git revision;
- target OS and architecture;
- application integration and exact upstream application version/checksum;
- PHP version;
- database version;
- installed host web server version and other component versions;
- Docker image references and immutable digests where available;
- Docker Compose compatibility/version;
- customisation repository revision;
- relevant infrastructure/template/schema versions.

The lock file is generated deployment state, not a substitute for desired configuration. It must be committed or otherwise retained according to the deployment repository's declared policy, so the exact deployed inputs are auditable.

Restoration uses the versions and digests recorded in the deployment lock restored from the selected backup snapshot and deployment state. It must not silently resolve newer versions.

## 7. Application integrations and build pipeline

Application integrations encapsulate application-specific behaviour. The initial integration is PrestaShop. Future integrations may include WooCommerce, Magento and generic PHP applications.

For an application such as PrestaShop, the build pipeline should:

1. retrieve the exact upstream release selected by the lock file;
2. verify its checksum/signature where available;
3. create a clean, reproducible build workspace;
4. apply project customisations in a deterministic order;
5. run patch applicability checks and configured validation/tests;
6. produce an immutable application artifact or image;
7. record provenance: upstream version/checksum, customisation revision, patch set and build tooling versions.

The framework should not copy and maintain the entire upstream application as project-specific source. Project repositories contain deltas only.

## 8. Customisation capture and upstream reconciliation

### 8.1 Development workspace

Provide a Docker-based development workspace with a known upstream baseline and a writable working copy. The baseline must be identifiable by exact version and checksum.

### 8.2 Detect and capture

`shopstack changes` detects added, modified, deleted and renamed files relative to the baseline. `shopstack capture` uses a hybrid workflow:

- automatically detect changes;
- suggest classifications;
- show proposed files, patches and configuration changes;
- require user review and approval;
- write approved deltas into the project's customisation repository;
- show a Git diff and require the user to commit through normal Git workflow.

Capture must never commit automatically.

Classification should distinguish at least:
- new modules/themes/extensions or project-owned files;
- modifications to upstream files, represented as patches where practical;
- declarative configuration changes;
- runtime data, cache, logs, uploads and generated files;
- secrets and credentials.

Runtime data, caches, logs, uploads and secrets must not be accidentally captured as source customisations. Ambiguous changes must be presented for manual classification.

### 8.3 Patch metadata and reconciliation

Patches should record their upstream baseline, source revision, checksum and application order. On upstream version changes, Shopstack performs a controlled three-way reconciliation where possible.

Unresolved patch conflicts block production artifact creation. The system must not silently discard custom changes or silently accept upstream changes. Conflict resolution is explicit, reviewable and recorded.

Production application code should be immutable. Drift detection reports unexpected changes. Capturing production edits is an explicit, exceptional workflow requiring review; it is never an automatic commit path.

## 9. Infrastructure provider

Docker Compose is the initial infrastructure provider. It renders and manages Compose definitions from version-controlled templates and validated project configuration.

Infrastructure components may include:

- application runtime;
- database;
- a host-installed nginx shared reverse proxy managed outside project Compose stacks;
- Redis/cache;
- scheduled jobs/workers;
- mail integration;
- certificate management;
- monitoring/health checks.

Host nginx owns the public HTTP and HTTPS ports and routes each project's configured domains to that project's application container over a deterministic loopback port. Nginx is managed on the host rather than as a project Compose service, and the application container serves HTTP internally. Ingress provider mechanics are documented in [Host ingress](INFRASTRUCTURE.md#host-ingress).

The provider must use persistent volumes for data that must survive container replacement. It must not recreate stateful services unnecessarily when configuration is unchanged. Generated Compose files and deployment plans should be deterministic and traceable to their source configuration.

## 10. TLS and certificate management

Shopstack manages TLS certificates through Let's Encrypt for configured domains.

Requirements:
- automated certificate issuance;
- support for HTTP-01 and, where configured, DNS-01 challenges;
- automatic renewal before expiry;
- persistent certificate/account state with restrictive permissions;
- safe delivery of renewed certificates to the host nginx reverse proxy;
- proxy reload/restart only when a certificate has successfully changed and validation passes;
- expiry and renewal-failure monitoring;
- support for multiple domains and subdomains;
- no routine manual renewal.

Certificate management is a reusable infrastructure capability, not embedded solely in the PrestaShop integration. DNS provider credentials, where needed, are secrets.

## 11. Backup subsystem

Backup is a first-class subsystem, separate from application deployment. Initial destinations:

1. Google Drive, accessed through a supported integration such as rclone.
2. A remote Linux host/disk, accessed securely through SFTP/SSH.

The design should use a common backup engine and destination abstraction. Restic is the proposed initial engine, subject to a compatibility and operational validation spike. It supports repository-based encrypted backups and can work with SFTP and rclone-backed storage.

A backup set may include:
- database-consistent dumps or database-native consistent snapshots;
- application persistent files and uploads;
- project configuration required for restoration;
- deployment lock and deployment state;
- application artifact references or reproducible build inputs;
- explicitly selected service data.

It must exclude transient caches and logs unless a policy explicitly requires them. Secrets must never appear in plaintext in backup metadata or logs. Backups containing secrets or sensitive data must be encrypted.

Backup policy is configurable per project and destination:
- schedule;
- retention/pruning;
- repository location;
- encryption key reference;
- bandwidth/resource limits;
- verification frequency;
- alerting on failure.

Each backup snapshot contains the deployment lock, configuration, deployment state and build provenance that record project identity, exact component versions/digests, included datasets and restoration requirements. Shopstack does not write a separate backup manifest file; restore reads compatibility metadata directly from the selected snapshot. Backup contents must not contain secret values.

## 12. Restore and disaster recovery

Restore is a distinct, guarded operation. It must:

1. identify and verify the selected backup;
2. read the exact deployment lock and configuration included in the snapshot;
3. validate target platform compatibility and required secrets/credentials;
4. produce a restore plan;
5. clearly show destructive effects and target resources;
6. require explicit confirmation;
7. restore data and deploy compatible recorded versions;
8. verify application, database and infrastructure health;
9. record restoration provenance and resulting state.

A restore must not silently upgrade the application, PHP, database or infrastructure components. If the recorded version is unavailable or incompatible with the target platform, restoration must stop and report the limitation.

## 13. Secrets management

Actual secrets are never committed to Git. Git contains only secret names, schemas, templates and examples.

Initial support:
- project-specific secret files;
- environment variables;
- future external secret providers.

Secret files are excluded through `.gitignore` and protected by restrictive filesystem permissions. Secrets must not appear in logs, plans, generated documentation, ordinary metadata or deployment state. Where a secret must be backed up, it is included only within an encrypted backup workflow.

Secret references should be explicit and typed. The framework should fail early when required secrets are missing, without printing their values.

## 14. State and filesystem separation

Keep these categories separate:

- **Desired configuration:** Git-controlled repository content.
- **Secrets:** protected external files/environment/provider.
- **Generated deployment state:** resolved lock, last applied revision, resource identifiers and observed state.
- **Runtime data:** database files, uploads and persistent application data.
- **Logs:** operational logs with secret redaction.
- **Backup repositories:** separate storage locations and credentials.

Generated state must never silently overwrite desired configuration. It should be possible to reconstruct deployment state from repository revision, configuration, secrets and verified backups where appropriate.

A proposed host layout (to be validated against packaging and operating-system conventions):

- `/etc/shopstack/` — host-level non-secret configuration only where necessary;
- `/var/lib/shopstack/` — generated state and metadata;
- `/var/log/shopstack/` — logs;
- `/var/backups/shopstack/` — local staging/cache only, not the sole backup copy.

Per-project directories and permissions must be documented. Runtime application/database data belongs in managed volumes or explicitly configured storage, not mixed into framework state.

## 15. Reconciliation, planning and idempotency

The normal lifecycle is:

1. validate configuration;
2. resolve compatible versions (or use an existing lock);
3. generate a deployment plan;
4. display planned changes and risks;
5. apply the approved plan;
6. verify resulting infrastructure and application health;
7. record deployment state.

The planner compares desired and observed state and classifies actions (create, update, replace, delete, no-op, unknown/drift). Repeated application of unchanged configuration must not unnecessarily recreate containers, volumes, databases or application files.

Plans should identify destructive operations and require explicit confirmation. Unknown state or insufficient information should fail safely rather than assume that deletion or replacement is acceptable.

## 16. Observability and diagnostics

Provide structured, useful logs and command output for validation, resolution, planning, application, verification, backup and restoration. Logs must redact secrets and avoid dumping full environment variables or credential-bearing command lines.

Health verification should cover container status, service health checks, database connectivity, web endpoint availability, TLS validity and application-specific checks where supported.

Drift and certificate/backup failures should be surfaced clearly with actionable diagnostics.

## 17. Security

- least-privilege container and host permissions;
- no secret values in Git or logs;
- encrypted sensitive backups;
- secure transport to remote backup destinations;
- pinned dependencies and image digests;
- checksum verification for upstream application archives;
- safe handling of untrusted project configuration and patches;
- explicit destructive-operation confirmation;
- documented access and credential rotation procedures.

## 18. Extensibility boundaries

Keep these interfaces separate:
- application integration interface;
- infrastructure provider interface;
- version resolver/compatibility catalogue;
- secret provider interface;
- backup engine and destination interface;
- certificate management interface.

Docker Compose is the only initial infrastructure backend. The interfaces should avoid hard-coding Compose-specific concepts into application integrations, while not building speculative abstractions without a concrete use case.

## 19. Testing strategy

Tests should cover:
- schema validation and configuration precedence;
- version compatibility and lock generation;
- deterministic rendering;
- planner diff and idempotency;
- safe destructive-operation gates;
- application artifact provenance;
- customisation capture classification;
- patch application and conflict handling;
- snapshot deployment lock and restore compatibility;
- secret redaction;
- certificate renewal/deployment behaviour;
- integration tests using disposable Docker Compose environments.

## 20. Architecture evolution

This document describes intended system behaviour, not milestone completion. Changes to enduring structure or interfaces must update this document and, where relevant, add an entry to `DECISIONS.md`. Historical implementation progress belongs in `IMPLEMENTATION_PLAN.md` and Git history.
