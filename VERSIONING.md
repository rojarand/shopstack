# Versioning and Deployment Locks

**Status:** Lock and compatibility catalog schema version 1 (M2 baseline).

Shopstack resolves desired configuration into an exact deployment lock. The lock records immutable component versions and container image digests so the same deployment can be reproduced and restored later without silently upgrading components.

## Compatibility catalog

Compatibility metadata lives in [`src/shopstack/data/compatibility.toml`](src/shopstack/data/compatibility.toml) and is packaged with Shopstack.

It records:

- supported target platforms (`linux/amd64`, `linux/arm64`);
- Docker Compose compatibility;
- available application releases (`prestashop`) with supported PHP minors, database engines/minors and web servers;
- available container image releases for `php`, `mariadb`, `mysql`, `postgresql`, `nginx` and `redis`, including exact image repository, tag, digest and supported platforms.

Catalog validation rejects duplicate release versions, duplicate platforms, undeclared platforms, missing compatibility references and unknown fields. The catalog content SHA-256 digest is recorded in every lock so the metadata used for resolution is traceable.

## Version policies

- `pinned`: use the exact configured `version`. The version must exist in the catalog, support the target platform and satisfy application compatibility.
- `latest-stable`: choose the highest stable compatible release. Prerelease versions such as `-rc1` are excluded.
- `latest-patch`: when an existing lock is supplied, stay within the same major.minor as the existing lock and choose the highest stable patch release in that minor. For a new deployment with no existing lock, it resolves the latest stable compatible release deterministically.

Resolution rules:

- The configured PHP minor selects the highest stable PHP patch in that minor.
- The application candidate must support the configured PHP minor, database engine and web server. PrestaShop compatibility metadata is checked before selecting the database version.
- The database version must be a stable release allowed by the selected application's supported database minors.
- Web server and Redis versions resolve to the highest stable release available for the target platform.
- Platform constraints filter image releases. A pinned version unavailable for the target platform fails instead of falling back.
- Enabled mail configuration is recorded as an external provider/host without resolving a container image.

If no compatible release exists, resolution fails with an actionable diagnostic rather than selecting an incompatible or prerelease version.

## Lock file

A deployment lock is deterministic JSON with sorted keys and no timestamps. The same configuration, catalog, platform, Shopstack version/revision and existing-lock baseline produce byte-identical output.

The schema records:

- `schema_version` and `configuration_schema_version`;
- `shopstack.version` and `shopstack.revision` (revision from `SHOPSTACK_REVISION` or local Git, otherwise `unknown`);
- `project.organisation_id`, `project.project_id` and optional `customisation_revision`;
- target `platform`;
- compatibility catalog schema version, content digest and Docker Compose compatibility;
- exact application type/version and optional checksum;
- exact PHP, database and web server versions with immutable image repository/tag/digest references;
- optional Redis version/image and configured external mail provider/host.

Store generated locks separately from desired configuration, for example at `locks/<project-id>.lock.json` in the deployment repository. The lock must be retained or committed according to the deployment repository policy.

The application checksum is populated from the catalog's verified upstream archive checksum during resolution. The customisation revision remains `null` until M6 records the per-project customisation repository revision.

## CLI usage

Resolve and inspect a lock:

```sh
docker compose run --rm dev shopstack resolve examples/config --project example-shop
```

Resolve for a target platform and write a lock file:

```sh
docker compose run --rm dev shopstack resolve examples/config \
  --project example-shop \
  --platform linux/amd64 \
  --output locks/example-shop.lock.json
```

Update a lock with `latest-patch` policies, preserving the existing minor versions:

```sh
docker compose run --rm dev shopstack resolve examples/config \
  --project example-shop \
  --existing-lock locks/example-shop.lock.json \
  --output locks/example-shop.lock.json
```

Validate an existing lock for restore mode without resolving upgrades:

```sh
docker compose run --rm dev shopstack resolve examples/config \
  --project example-shop \
  --restore-lock locks/example-shop.lock.json \
  --platform linux/amd64
```

## Restore mode

Restore mode consumes an existing lock and never runs version selection. It validates:

- lock JSON and schema version;
- project identity against the selected configuration when supplied;
- target platform matches the lock and is supported by the catalog;
- compatibility catalog schema compatibility;
- every recorded version exists in the catalog;
- every recorded image supports the target platform and matches the recorded digest;
- the recorded application version is compatible with the recorded PHP, database and web server components.

If a recorded version is unavailable, its digest does not match, or the target platform is incompatible, restore validation stops with an error. It never substitutes a newer version.
