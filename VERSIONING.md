# Versioning and Deployment Locks

**Status:** Lock and compatibility catalog schema version 2 (host nginx ingress transition).

Shopstack resolves desired configuration into an exact deployment lock. The lock records immutable component versions and container image digests so the same deployment can be reproduced and restored later without silently upgrading components.

## Compatibility catalog

Compatibility metadata lives in [`src/shopstack/data/compatibility.toml`](src/shopstack/data/compatibility.toml) and is packaged with Shopstack.

It records:

- supported target platforms (`linux/amd64`, `linux/arm64`);
- Docker Compose compatibility;
- available application releases (`prestashop`) with supported PHP minors, database engines/minors and web servers;
- available container image releases for `php`, `mariadb`, `mysql`, `postgresql` and `redis`, including exact image repository, tag, digest and supported platforms. Nginx is host-installed and its version is recorded from the host rather than selected from container image catalog entries.

Catalog validation rejects duplicate release versions, duplicate platforms, undeclared platforms, missing compatibility references and unknown fields. The catalog content SHA-256 digest is recorded in every lock so the metadata used for resolution is traceable.

## Version policies

- `pinned`: use the exact configured `version`. The version must exist in the catalog, support the target platform and satisfy application compatibility.
- `latest-stable`: choose the highest stable compatible release. Prerelease versions such as `-rc1` are excluded.
- `latest-patch`: when an existing lock is supplied, stay within the same major.minor as the existing lock and choose the highest stable patch release in that minor. For a new deployment with no existing lock, it resolves the latest stable compatible release deterministically.

Resolution rules:

- The configured PHP minor selects the highest stable PHP patch in that minor.
- The application candidate must support the configured PHP minor, database engine and web server. PrestaShop compatibility metadata is checked before selecting the database version.
- The database version must be a stable release allowed by the selected application's supported database minors.
- Redis versions resolve to the highest stable release available for the target platform.
- The configured web server is validated as supported; its exact version is the installed host nginx version reported by the host launcher, not a catalog image release.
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
- exact PHP and database versions with immutable image repository/tag/digest references;
- exact installed host nginx version (no container image reference);
- optional Redis version/image and configured external mail provider/host.

The deployment lock schema version is `2` and the compatibility catalog schema version is `2`. Resolution reads the installed host nginx version reported by the host launcher and records it in `components.web.version`. Apply and restore reject a lock when the installed host nginx version differs from the recorded version. The application Apache/PHP runtime image is resolved and pinned with an immutable digest as before.

Store generated locks separately from desired configuration, for example at `locks/<project-id>.lock.json` in the deployment repository. The lock must be retained or committed according to the deployment repository policy.

The application checksum is populated from the catalog's verified upstream archive checksum during resolution. The customisation revision remains `null` until M6 records the per-project customisation repository revision.

## CLI usage

Resolve and inspect a lock:

```sh
./bin/shopstack resolve examples/config --project example-shop
```

Resolve for a target platform and write a lock file:

```sh
./bin/shopstack resolve examples/config \
  --project example-shop \
  --platform linux/amd64 \
  --output locks/example-shop.lock.json
```

Update a lock with `latest-patch` policies, preserving the existing minor versions:

```sh
./bin/shopstack resolve examples/config \
  --project example-shop \
  --existing-lock locks/example-shop.lock.json \
  --output locks/example-shop.lock.json
```

Validate an existing lock for restore mode without resolving upgrades:

```sh
./bin/shopstack resolve examples/config \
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
- every recorded container image version exists in the catalog;
- every recorded container image supports the target platform and matches the recorded digest;
- the recorded web server is supported and, when the installed host nginx version is supplied, matches the installed version;
- the recorded application version is compatible with the recorded PHP, database and web server components.

If a recorded version is unavailable, its digest does not match, or the target platform is incompatible, restore validation stops with an error. It never substitutes a newer version.
