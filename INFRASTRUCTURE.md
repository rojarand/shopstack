# Infrastructure Provider and Planning

**Status:** Docker Compose provider and planner (M3 baseline).

Shopstack renders a validated configuration and deployment lock into deterministic Docker Compose definitions, compares desired state against observed state, classifies the required changes, and applies them with explicit confirmation for destructive actions.

## Component model

Infrastructure is represented as provider-agnostic services. The initial Docker Compose provider renders these services:

| Service | Kind        | Image (from lock)          | State |
|---------|-------------|----------------------------|-------|
| `db`    | database    | locked database image      | stateful named volume |
| `app`   | application | locked PHP runtime image   | stateless |
| `web`   | web         | locked web server image    | stateless, publishes `80:80` |
| `cache` | cache       | locked Redis image         | stateful named volume, only when Redis is enabled |

Stateful services (database, cache) mount named volumes so data survives container replacement. The `app` service uses the locked PHP runtime image as a placeholder until M5 produces the immutable application artifact.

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

Resolve a lock first, then plan and apply:

```sh
docker compose run --rm dev shopstack resolve examples/config \
  --project example-shop --platform linux/amd64 \
  --output locks/example-shop.lock.json

docker compose run --rm dev shopstack plan examples/config \
  --project example-shop --lock locks/example-shop.lock.json

docker compose run --rm dev shopstack apply examples/config \
  --project example-shop --lock locks/example-shop.lock.json
```

Options:

- `--platform` - target platform (default `linux/amd64`).
- `--compose-file PATH` - also write the generated Compose file for review.
- `apply --auto-approve` - confirm destructive actions non-interactively after review.

Plan and apply observe live state through the Docker daemon; without a reachable Docker daemon they fail safely with an actionable error rather than assuming an empty environment.
