# Shopstack Requirements Specification

**Status:** Initial requirements baseline  
**Normative language:** “MUST” indicates a required behaviour; “SHOULD” indicates a strong recommendation; “MAY” indicates an optional capability.

## 1. Product requirements

- Shopstack MUST support multiple independent projects.
- Shopstack MUST be application-agnostic at framework level.
- The initial supported application integration MUST be PrestaShop.
- The architecture MUST permit future integrations such as WooCommerce, Magento and generic applications.
- Adding or changing a project SHOULD normally require only declarative Git configuration plus, when needed, a per-project customisation repository change.

## 2. Source control and configuration

- All non-secret configuration, schemas, templates, Dockerfiles, Compose definitions, compatibility data, deployment/backup policies, examples, documentation and tests MUST be version-controlled.
- Actual secret values MUST NOT be committed.
- Project scaffolding MUST create or update a deployment `.gitignore` covering secret files, generated state and restore scratch directories before secret files can be created, preserving unrelated existing ignore rules.
- Project scaffolding MUST create a deployment `README.md` with basic project identity, safety rules and common command guidance when no README exists, preserving an existing README.
- Configuration MUST be schema-validated.
- Configuration precedence MUST be deterministic and documented.
- Project configuration MUST support optional and configurable services.
- Generated state MUST NOT silently overwrite desired configuration.

## 3. Execution environment

- Shopstack MUST be implemented in Python.
- The Python runtime and Python dependencies MUST be controlled by a versioned Docker execution image.
- A host Python installation MUST NOT be required.
- Shopstack MUST provide a host-side bootstrap that installs Docker Engine, the Docker Compose v2 plugin and the host nginx reverse proxy when they are missing, without requiring a host Python installation.
- The Python runtime version and dependency lock MUST be reproducible.
- The initial infrastructure backend MUST be Docker Compose.

## 4. Reproducibility and version management

- New deployments MAY resolve the latest compatible stable versions according to declared policy.
- Every deployment MUST record exact resolved versions and image digests where available.
- A deployment lock MUST include Shopstack revision, application version, PHP, database, installed host web server version, Compose compatibility, container image references/digests, OS/architecture and customisation revision.
- Restore MUST use the versions recorded in the deployment lock restored from the selected backup snapshot.
- Restore MUST NOT silently upgrade components.
- Upstream application archives MUST be checksum-verified; signature verification SHOULD be used where available.

## 5. Host ingress

- Nginx MUST run as a host-installed shared reverse proxy and MUST NOT be rendered as a project Docker Compose service.
- One host nginx instance MUST route project domains to each project's application container over a deterministic loopback port.
- The application container MUST serve HTTP internally on that port; host nginx terminates public connections and proxies requests to it.
- Shopstack MUST manage only its own nginx configuration files, validate the complete configuration with `nginx -t`, reload nginx only after successful validation, and restore the previous managed configuration on failure.
- The host bootstrap MUST install and start nginx when it is missing, using supported host package managers idempotently.
- A deployment lock MUST record the installed host nginx version. Resolution, apply, restore and validation MUST fail when the recorded version differs from the installed host version rather than silently upgrading or downgrading.
- Multiple projects MUST coexist on one host through distinct server names and distinct loopback upstream ports; conflicting deterministic ports MUST be rejected during configuration validation.
- HTTP-01 challenges MUST use the host-shared webroot served by host nginx, and certificate renewal MUST be schedulable across all TLS-enabled projects.
- An application container MUST persist PrestaShop runtime data in named volumes, separate from immutable application code.

## 5.1 Application runtime and initial setup

- The PrestaShop artifact image MUST include the PHP extensions required by the application.
- When an administrator password secret is declared, the application entrypoint MUST perform the initial PrestaShop CLI installation non-interactively and remove the installer directory afterward.
- Application runtime data MUST be stored in persistent volumes so container replacement does not lose configuration, uploads, images, modules, overrides, themes, translations, email templates or caches.
- Modules, overrides, themes, translations, email templates and other content installed or updated through application administration MUST be stored in persistent volumes or persistent state and included in live backups.
- Administrative database backups, imports, exports and generated root metadata such as robots files MUST persist across container replacement.
- The framework MUST provide deterministic configuration scaffolding for a new project without overwriting existing files.

## 6. Deployment workflow

The framework MUST provide distinct operations for:
1. configuration validation;
2. version resolution;
3. plan generation;
4. plan display/review;
5. plan application;
6. verification;
7. deployment-state recording.

- An optional interactive menu MAY wrap the CLI; it MUST delegate to the same command implementations, show the equivalent command and preserve confirmation safeguards.
- Plans MUST distinguish no-op and required changes.
- Unchanged configuration MUST NOT cause unnecessary recreation of stateful services.
- Destructive operations MUST require explicit safeguards and confirmation.
- Unknown or ambiguous state MUST be reported rather than silently treated as safe.

## 7. Application customisations

- The upstream application MUST remain an external pinned dependency.
- Per-project customisation repositories MUST contain deltas, not a full copy/fork of upstream application source.
- The development workspace MUST be Docker-based.
- Change detection MUST identify added, modified, deleted and renamed files.
- Capture MUST use automatic detection/classification suggestions followed by manual approval.
- Capture MUST NOT commit changes automatically.
- Runtime data, cache, logs, uploads and secrets MUST be excluded from source capture by default.
- Upstream-file modifications SHOULD be represented as ordered patches with baseline metadata.
- Patch conflicts MUST block production builds until explicitly resolved.
- Production application code SHOULD be immutable and drift-detected.

## 8. TLS

- Shopstack MUST support automated Let's Encrypt certificate issuance.
- Shopstack MUST renew certificates automatically before expiration.
- Renewed certificates MUST be deployed safely to the host nginx reverse proxy.
- Reload MUST occur only after successful renewal and validation.
- Renewal failures and approaching expiry MUST be observable.
- Multiple domains and subdomains MUST be supported.
- HTTP-01 MUST be supported; DNS-01 SHOULD be supported where a configured DNS provider integration exists.

## 9. Backups

Initial backup destinations MUST include:
- Google Drive;
- a remote Linux host/disk over secure transport (initially SFTP/SSH).

- Backup scheduling and retention MUST be configurable per project.
- Database backups MUST be consistent.
- Required application persistent data and restoration metadata MUST be included.
- Backups MUST include the deployment lock, configuration and deployment state needed to restore exact component versions without writing a separate manifest file.
- Backups containing secrets or sensitive data MUST be encrypted.
- Backup verification MUST be supported.
- Live deployment backups MUST include a consistent database dump and persistent application data when a deployment is recorded.
- Scheduled backups MUST run non-interactively from configuration, use each project's declared schedule, timezone and destinations, and avoid duplicate execution for the same schedule slot.
- Backup failure MUST be reported.
- A single common backup engine SHOULD support both initial destinations. Restic is the proposed initial candidate, pending validation.
- Every backup snapshot MUST include the deployment lock and configuration needed to identify the project, exact component versions and collected datasets required for restoration.
- Project secret files MUST NOT be included in ordinary backup snapshots; the secret material required for recovery MUST be preserved separately in secure encrypted storage.
- Documentation MUST define a recovery kit containing everything required to restore a project: the backup repository and credentials, encryption material, project secrets, desired configuration and deployment lock, customisation source, and either the immutable application artifact or reproducible build inputs.

## 10. Restoration

- Restore MUST verify the selected backup and its restored deployment lock before modifying infrastructure.
- Restore MUST generate and display a plan.
- Destructive restore actions MUST require explicit confirmation.
- Restore MUST use recorded component versions.
- Restore MUST verify infrastructure and application health.
- Restore MUST record provenance.
- Restore MUST stop if required versions are unavailable or the target platform is incompatible.
- Restore MUST distinguish non-destructive extraction of backup files to a target folder from destructive recovery of a running deployment.
- Restore MUST verify that all required restoration artifacts are present before modifying a running deployment, including the database dump, application volume archives and deployment lock.
- Restore MUST validate that the deployment lock recorded in the selected snapshot is compatible with the running deployment and MUST refuse incompatible snapshots rather than silently upgrading or downgrading components.
- Live recovery MUST stop the application service before replacing persistent application data, restore the database and persistent application volumes, restart the application service and verify application health afterward.
- Restoration of persistent application data MUST preserve application identity, including the secured PrestaShop admin directory name.
- Live recovery MUST require explicit destructive confirmation and MUST report where restored files were saved.
- Documentation MUST include an operator procedure for saving the recovery kit outside the production host and for testing restoration before relying on it.

## 11. Secrets and security

- Secret names, schemas and examples MUST be version-controlled; secret values MUST NOT.
- Initial secret sources MUST include project-specific files and environment variables.
- Secret files MUST be gitignored and protected by restrictive permissions.
- Shopstack scaffolding MUST install safe default ignore rules for secret files automatically rather than relying on the operator to create them.
- External secret providers MAY be added later.
- Secrets MUST be redacted from logs and excluded from ordinary metadata and deployment state.
- Credentials used for Google Drive, remote Linux backup, DNS APIs and databases MUST be treated as secrets.
- Remote backup transport MUST be authenticated and encrypted.

## 12. Operational quality

- Commands MUST provide actionable diagnostics.
- Logs MUST be structured where practical and MUST redact secret values.
- Health verification MUST include relevant container/service checks and application-specific checks.
- The framework MUST detect and report configuration drift where observable.
- Automated tests MUST cover validation, resolution, planning, idempotency, security-sensitive behaviour, backup/restore and customisation workflows.

## 13. Initial exclusions

Unless separately approved, the first implementation does not require:
- Kubernetes or other orchestration backends;
- automatic application feature development;
- a full upstream application fork per project;
- automatic commits of captured customisations;
- automatic conflict resolution that discards either side;
- a built-in mail server (external Mailcow integration may be configured);
- a web-based management UI.
