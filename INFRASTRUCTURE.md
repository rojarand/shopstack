# Infrastructure Provider and Planning

**Status:** Docker Compose provider and planner (M3 baseline).

Shopstack renders a validated configuration and deployment lock into deterministic Docker Compose definitions, compares desired state against observed state, classifies the required changes, and applies them with explicit confirmation for destructive actions.

## Component model

Infrastructure is represented as provider-agnostic services. The initial Docker Compose provider renders these services:

| Service | Kind        | Image (from lock)          | State |
|---------|-------------|----------------------------|-------|
| `db`    | database    | locked database image      | stateful named volume |
| `app`   | application | immutable application image | stateful runtime-data volumes, publishes `127.0.0.1:<port>:80` |
| `cache` | cache       | locked Redis image         | stateful named volume, only when Redis is enabled |

Stateful services mount named volumes so data survives container replacement; the application runtime-data paths are listed in [Runtime configuration and data](APPLICATION.md#runtime-configuration-and-data). The application container serves HTTP internally on port 80 and is bound to a deterministic loopback port per project. The `app` service uses the immutable application artifact built from the locked Apache/PHP runtime image.

## Host ingress

Nginx is not part of project Compose stacks. One host-installed nginx instance is the shared ingress for every project on the host:

- it owns public ports `80` and `443`;
- it routes each project's configured domains to `http://127.0.0.1:<port>` using a deterministic per-project loopback port;
- it terminates TLS when the project enables TLS, using certificates staged under `/etc/nginx/shopstack-tls`;
- it serves HTTP-01 challenges from the host-shared webroot documented in [TLS challenge types](TLS.md#challenge-types).

Shopstack renders one managed server block per project into the host-visible state directory:

```text
<state-dir>/host-nginx/
  conf.d/<organisation>-<project>.conf
  tls/<organisation>-<project>.crt
  tls/<organisation>-<project>.key
```

After a successful CLI command, the host launcher synchronizes that directory into `/etc/nginx/conf.d/shopstack-*.conf` and `/etc/nginx/shopstack-tls/`, validates the complete nginx configuration with `nginx -t`, and reloads nginx only when validation succeeds. On failure it restores the previous managed files and exits non-zero. The recorded deployment state includes the ingress server, installed version, domains, loopback port, config path and config digest.

## Deterministic rendering

`render_stack(config, lock)` produces a normalized `DesiredStack`. `compose_document` and `compose_yaml` turn it into deterministic YAML: services are sorted, keys use a fixed order, and identical inputs produce byte-identical output.

Generated Compose files are traceable to their source through:

- an `x-shopstack` extension recording project identity, target platform, catalog SHA-256, configuration schema version and Shopstack version;
- per-service labels `shopstack.project`, `shopstack.component` and `shopstack.config-digest`.

The per-service `config-digest` is a SHA-256 of the mutable configuration (command, environment, ports, volumes, dependencies, networks), excluding the image reference and labels. Secret-backed values are rendered as `${SECRET_NAME}` references, so the digest is deterministic and never contains secret values.

## Planning and action classification

`plan_stack(desired, observed)` classifies each service as one of:

- `create` - desired but not observed;
- `delete` - observed but not desired;
- `replace` - observed image differs from the desired immutable image;
- `update` - same image but configuration digest differs;
- `noop` - image and configuration match;
- `unknown` - observed configuration cannot be determined (for example, a service was created outside Shopstack).

A change of image is classified as `replace`; an observed image without a digest is accepted when its repository/tag matches the desired image. `unknown` is reported rather than silently treated as safe, and `apply` refuses to proceed on `unknown`.

## Destructive-action safeguards

`delete` and `replace` are destructive. `require_approval` blocks `apply` when a plan is destructive unless:

- `--auto-approve` is passed, or
- an interactive prompt is confirmed when standard input is a terminal.

Unchanged configuration produces an all-`noop` plan, so repeated plan/apply runs do not recreate services.

## CLI usage

Resolve a lock as documented in [Versioning CLI usage](VERSIONING.md#cli-usage), then plan and apply:

```sh
./bin/shopstack plan examples/config \
  --project example-shop --lock locks/example-shop.lock.json

./bin/shopstack apply examples/config \
  --project example-shop --lock locks/example-shop.lock.json
```

Options:

- `--platform` - target platform (default `linux/amd64`).
- `--compose-file PATH` - also write the generated Compose file for review.
- `apply --auto-approve` - confirm destructive actions non-interactively after review.

Plan and apply observe live state through the Docker daemon; without a reachable Docker daemon they fail safely with an actionable error rather than assuming an empty environment.

## Deployment state

After a successful apply, Shopstack records the applied deployment state in a state directory (default `<root>/.shopstack-state`, gitignored), separate from desired configuration:

```text
<state-dir>/<organisation>/<project>/
  state.json     # recorded deployment state
  compose.yaml   # the Compose file that was applied
```

`state.json` records the project identity, platform, Shopstack version, configuration Git revision, lock SHA-256, applied timestamp, per-service image and configuration digest, host ingress configuration identity, and the resolved resource identifiers (Docker volumes and networks). The recorded Compose file lets later commands observe exactly the resources Shopstack manages. State is written atomically and never overwrites desired configuration.

## Status and drift

`shopstack status` reads the recorded state and compares it against live state:

```sh
./bin/shopstack status examples/config --project example-shop
```

Discrepancies are reported as drift: `missing`, `unmanaged`, `image-changed`, `config-changed`, `not-running` or `unknown`. Drift is reported without changing anything; a clean deployment reports `status: clean` (exit 0) and any drift reports `status: drifted` (exit 1).

## Live inspection

`shopstack inspect` reports configured, recorded and currently observed details for one project:

```sh
./bin/shopstack inspect examples/config --project example-shop
```

It shows configured domains, TLS/backup status, locked component versions, configuration/lock/secret/state paths, recorded deployment state and ingress, and live service state. The secrets file status reports existence and permissions without reading or printing secret values, and inspection does not require secret files to be valid. Use `--fields-only` to show only the live PrestaShop inspection fields described in [Live PrestaShop fields](APPLICATION.md#live-prestashop-fields).

Live data is observed on every call and is never persisted or cached. Inspection reads the recorded Compose file, observes containers, and runs a read-only probe in the running `app` container. The admin URL is derived from the admin directory discovered in the live application filesystem. If there is no recorded deployment, the compose file is missing, the app container is not running or the probe fails, the output reports live inspection as unavailable with the reason and does not guess an admin URL. If the discovered admin directory is still PrestaShop's default `admin`, inspection reports the admin URL as unavailable because PrestaShop blocks back-office login until the directory is renamed, and instructs the operator to rebuild and apply the artifact. The entrypoint persists the generated secure admin directory name in `/var/www/html/var/.shopstack-admin-dir` on the persistent `var` volume so deployment replacement and restore keep the same admin URL; `shopstack inspect` still discovers the live directory rather than trusting that file blindly. The command is read-only and exits 0 when it successfully reports the inspection state.

## Verification

`shopstack verify` checks container running state, configuration match, named volumes and networks:

```sh
./bin/shopstack verify examples/config --project example-shop
```

Use `--health-url URL` to include an application-level HTTP probe; its semantics are documented in [Application health checks](APPLICATION.md#application-health-checks). `verify` reports each service, volume and network, ending in `verification: healthy` (exit 0) or `verification: failed` (exit 1). Verification is read-only and never mutates the deployment.

## Destroying a deployment

`shopstack destroy ROOT --project ID` removes one project's managed deployment resources. It first prints a destroy plan listing the Compose project, volumes, artifact image, host ingress staged files, deployment state, project configuration and lock. The operation requires explicit confirmation: either pass `--approve` after reviewing the plan or type the project id interactively.

Cleanup removes:

- the project's Compose stack, associated containers, named volumes and network;
- the project artifact image when it can be removed;
- the project's staged host nginx config and TLS files, with a pending marker so the host launcher removes the managed `/etc/nginx/conf.d` route and reloads nginx when the command or menu exits;
- the host backup or TLS timer when no remaining project in the deployment repository needs it, if that timer belongs to the deployment repository;
- the project deployment state directory;
- `projects/<project-id>` including its secrets file and lock file `locks/<project-id>.lock.json`;
- `organisation.toml` when no project directories remain.

The interactive menu exposes the same operation as `Clean up a shop deployment`, requiring the project id to be typed before running `destroy --approve`.

Cleanup is deliberately permissive so a deployment can still be removed when something is missing or broken. It does not read or validate project secrets, does not require valid project configuration, and resolves the project identity from `projects/<id>`, `organisation.toml`, the deployment lock and recorded deployment state in that order of availability. Missing lock or state files are skipped, a missing Compose file falls back to removing associated containers by Compose project label, the volumes recorded in state and the artifact image, and absent volumes or images are ignored. Secrets are never passed to `docker compose down` during cleanup.

## Secrets at apply time

The generated Compose file references secrets as `${SECRET_NAME}` placeholders and never contains secret values. At apply time, when a project `secrets.env` file exists, Shopstack passes it to `docker compose --env-file` so the placeholders are interpolated without placing secret values in the command line or logs.

## Structured logging and redaction

`shopstack.logging` provides `redact()` and a `StructuredLogger` (JSON lines) as defensive primitives. Shopstack never places secret values into output, errors or logs; redaction masks any value that slips through.
