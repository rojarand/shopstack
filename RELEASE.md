# Release and Compatibility Policy

**Status:** Initial release policy (M10 baseline).

## Versioning

Shopstack follows Semantic Versioning (`MAJOR.MINOR.PATCH`). The current version is `0.1.0`, indicating pre-1.0 development; the first stable release will be `1.0.0`.

- `MAJOR` increments for incompatible changes to configuration, lock or public interfaces.
- `MINOR` increments for backward-compatible feature additions.
- `PATCH` increments for backward-compatible fixes.

## Schema compatibility

Configuration and lock files carry explicit `schema_version` values. A version increment implies a migration path must exist or be documented before the change is released. The current versions are:

- configuration schema version `1`;
- deployment lock schema version `2` (host nginx version instead of an nginx container image);
- compatibility catalog schema version `2` (nginx removed from container image catalog);
- backup manifest schema version `1`.

## Supported environment

- Python: `3.13` (pinned to `python:3.13.5-slim-bookworm` in the runtime image).
- Docker: Docker Engine with the Compose v2 plugin (Compose compatibility `>=2.20.0`).
- Host ingress: host-installed nginx, installed by the bootstrap when missing; the installed version is recorded in deployment locks and validated before apply and restore.
- Platforms: `linux/amd64` and `linux/arm64`.

## Release process

1. Update `version` in `pyproject.toml` and `src/shopstack/__init__.py` consistently.
2. Regenerate `uv.lock` when dependencies change.
3. Tag the release `v<version>` and build the pinned runtime image with that tag.
4. Record the resolved runtime image digest with the release.

## Dependency policy

- Direct Python dependencies are pinned to exact versions in `pyproject.toml`; transitive dependencies are locked in the committed `uv.lock`.
- Docker base images and tools (Python, uv, Docker CLI, Compose, Restic, rclone) are pinned to exact tags or versions.
- Component image digests are recorded in deployment locks and backups for reproducibility.

## Compatibility support

- The compatibility catalog (`src/shopstack/data/compatibility.toml`) records the supported application releases, PHP/database/web compatibility and pinned container image digests. Host nginx is not a catalog container image component; its installed version is recorded in deployment locks.
- A release must state which application integrations and platforms it supports. Changes to the catalog are reviewed independently of framework changes.
