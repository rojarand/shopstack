# Shopstack

Shopstack is a declarative, reproducible infrastructure and application deployment framework. It is intended to support multiple independently configured projects, initially focusing on e-commerce applications such as PrestaShop, with room for WooCommerce, Magento and other application types.

## Getting started

Shopstack bootstraps its own execution environment. The host-side launcher installs Docker Engine, the Docker Compose v2 plugin and the host nginx reverse proxy when they are missing, ensures the Docker daemon is usable, builds the pinned runtime image, and runs the CLI inside it.

Provide any required secrets as environment variables (or in a project `secrets.env` file) and run the installer once:

```sh
DATABASE_PASSWORD=... ./bin/shopstack install
```

After that, run commands with:

```sh
./bin/shopstack version
```

No host Python installation is required. Installing Docker or starting the daemon requires root, so the launcher may prompt for `sudo` once; it adds the current user to the `docker` group so later runs need no elevated access. Host environment variables for declared project secrets and known settings (`SHOPSTACK_REVISION`, `RESTIC_PASSWORD`, `RCLONE_CONFIG`, DNS credentials) are forwarded into the runtime container.

## Creating a shop

Create a deployment configuration repository for a new shop and prepare its secrets:

```sh
mkdir my-shop && cd my-shop
/absolute/path/to/shopstack/bin/shopstack init . \
  --organisation example-org --organisation-name "Example Organisation" \
  --project my-shop --name "My Shop" --domain shop.example.com
cp projects/my-shop/secrets.env.example projects/my-shop/secrets.env
chmod 600 projects/my-shop/secrets.env
# fill DATABASE_PASSWORD and ADMIN_PASSWORD
/path/to/shopstack/bin/shopstack validate . --require-secrets
/path/to/shopstack/bin/shopstack resolve . --project my-shop \
  --output locks/my-shop.lock.json
/path/to/shopstack/bin/shopstack build . --project my-shop \
  --lock locks/my-shop.lock.json
/path/to/shopstack/bin/shopstack apply . --project my-shop \
  --lock locks/my-shop.lock.json --auto-approve
```

The host launcher works from any deployment repository working directory, installs host nginx and synchronizes the generated ingress configuration after a successful command. See [Operations](OPERATIONS.md) for the full runbook, TLS and backups.

## Documentation

- [Architecture](ARCHITECTURE.md) — enduring system structure and runtime behaviour.
- [Requirements specification](SPECIFICATION.md) — functional and non-functional requirements.
- [Implementation plan](IMPLEMENTATION_PLAN.md) — phased delivery roadmap.
- [Configuration guide](CONFIGURATION.md) - schemas, precedence, examples and secret-file rules.
- [Versioning and locks](VERSIONING.md) - compatibility metadata, version policies, lock schema and restore mode.
- [Infrastructure and planning](INFRASTRUCTURE.md) - Compose rendering, desired-vs-observed planning, state, status and verification.
- [Application integrations](APPLICATION.md) - PrestaShop retrieval, artifact build, provenance and health checks.
- [Customisations](CUSTOMISATION.md) - development workspace, change detection and capture.
- [TLS](TLS.md) - Let's Encrypt issuance, renewal and certificate lifecycle.
- [Backup and restore](BACKUP.md) - Restic backups, manifests and guarded restore.
- [Release policy](RELEASE.md) - versioning, schema compatibility and supported environment.
- [Architecture decisions](DECISIONS.md) — decisions and rationale.
- [Operations guide](OPERATIONS.md) — deployment, backup, restoration and maintenance.
- [Contributing guide](CONTRIBUTING.md) - Docker-only development workflow, supported Python policy and quality gates.
- [Agent instructions](AGENTS.md) — rules for contributors and coding agents.

## Design principles

1. Git is the source of truth for non-secret desired configuration.
2. Desired configuration, secrets, generated state and runtime data are separate.
3. Deployments are declarative, planned, reviewable and idempotent.
4. Production deployments use pinned, recorded component versions and immutable image references wherever possible.
5. Restores reproduce the versions recorded in the backup/deployment manifest; they do not silently upgrade.
6. Destructive actions require explicit safeguards and confirmation.
7. Application integrations and infrastructure providers are modular.
8. The Shopstack runtime itself is executed in a Docker-controlled Python environment; the host does not need Python installed.
9. Shopstack bootstraps its own execution prerequisites: Docker Engine, Docker Compose and host nginx are installed by Shopstack when missing.
10. Host nginx is a shared reverse proxy outside project Docker Compose stacks. It owns public HTTP/HTTPS ports and routes each project's domains to a deterministic loopback port.

## Status

This documentation describes the intended architecture. Implementation progress belongs in `IMPLEMENTATION_PLAN.md` and release history.
