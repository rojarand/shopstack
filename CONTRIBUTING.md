# Contributing to Shopstack

## Prerequisites

- Git.
- Root or `sudo` access on the host for the one-time Docker installation.

A host Python installation is **not** required and must not become a runtime or development requirement. All Shopstack commands, tests, linters and type checks run in the Docker-controlled environment.

Docker Engine and the Docker Compose v2 plugin are installed by Shopstack itself. The host-side launcher runs `scripts/install-docker.sh` automatically when Docker is missing or the daemon is not usable, so a clean host can be bootstrapped with:

```sh
./bin/shopstack install
```

The installer is idempotent and supports Debian/Ubuntu (apt), Fedora and the RHEL family (dnf). Unsupported distributions are reported with an actionable error. It also adds the invoking user to the `docker` group. Provide secrets through environment variables or a project `secrets.env` file; the launcher forwards host environment variables for declared secrets and known settings.

## Repository layout

- `src/shopstack/` - Python package and CLI.
- `src/shopstack/infrastructure/` - Docker Compose provider, planner and rendering.
- `src/shopstack/state/` - deployment state recording, drift and verification.
- `src/shopstack/application/` - application retrieval, artifact build and health checks.
- `src/shopstack/customisation/` - development workspace, change detection and capture.
- `src/shopstack/tls/` - ACME certificate lifecycle.
- `src/shopstack/backup/` - Restic backup and restore subsystem.
- `tests/` - pytest test suite.
- `Dockerfile` - pinned Python/uv runtime and development images.
- `compose.yaml` - Docker Compose services used for development and CI.
- `docker/` - helper scripts used inside the execution image.
- `pyproject.toml` and `uv.lock` - package metadata, tool configuration and locked dependencies.
- `*.md` - architecture, requirements, implementation plan, decisions and operational documentation.

## Supported Python and dependency policy

- Shopstack supports Python 3.13 only. The supported runtime is pinned to `python:3.13.5-slim-bookworm` in the `Dockerfile`.
- Python upgrades require updating the `Dockerfile`, `requires-python` in `pyproject.toml`, `uv.lock`, the test suite and this document in the same change.
- Dependencies are resolved with `uv` and recorded in the committed `uv.lock` file. Direct dependencies in `pyproject.toml` are pinned to exact versions.
- The Docker build uses `uv sync --frozen`, so an out-of-date lock file fails the build instead of silently changing dependencies.
- The `uv` version is pinned in the `Dockerfile` and enforced by `tool.uv.required-version`.
- Docker image versions are pinned to exact tags rather than floating tags. Resolved image digests are recorded as part of deployment locks and release records in later milestones.

## Development commands

Run the runtime CLI through the host launcher (installs Docker on first use and builds the image):

```sh
./bin/shopstack version
```

Build the images directly:

```sh
docker compose build
```

Run the runtime CLI directly:

```sh
docker compose run --rm shopstack version
```

Run tests:

```sh
docker compose run --rm dev pytest
```

Run lint, formatting and type checks:

```sh
docker compose run --rm dev ruff check .
docker compose run --rm dev ruff format --check .
docker compose run --rm dev mypy
```

Format code:

```sh
docker compose run --rm dev ruff format .
```

The `dev` service mounts the checkout at `/workspace`, keeps its virtual environment outside the mount at `/opt/venv`, and disables cache files in the checkout. Avoid committing `.venv`, Python bytecode or tool cache directories.

To update dependencies, edit the exact pins in `pyproject.toml`, then regenerate the lock file inside the pinned tool image:

```sh
docker compose run --rm --entrypoint uv dev lock
docker compose build
```

## Quality policy

- Every behaviour change requires tests under `tests/`.
- Tests run with `pytest` using the configuration in `pyproject.toml`.
- Formatting and linting use `ruff`; new code must pass `ruff check .` and `ruff format --check .`.
- Type checking uses `mypy` in strict mode over `src/` and `tests/`.
- Do not add host Python assumptions, host-installed dependencies or unpinned tooling.
- Keep desired configuration, secrets, generated state and runtime data separate from the beginning.
- Redact secrets from output, errors, logs and tests.
