# Application Integrations

**Status:** PrestaShop build pipeline (M5 baseline).

## Upstream distribution and compatibility

Each application release in the compatibility catalog records:

- supported PHP minors, database engines/minors and web servers;
- a pinned upstream distribution (`archive_url` and `archive_sha256`).

Resolution selects a compatible stable release and copies the verified archive checksum into the deployment lock's `components.application.checksum`.

## Artifact build

`shopstack build` performs the build pipeline:

1. retrieve the pinned upstream archive;
2. verify its SHA-256 checksum;
3. extract it into a clean build context (PrestaShop publishes a wrapper zip with a nested application archive, which is flattened);
4. render a deterministic Dockerfile that layers the application onto the locked PHP runtime image and installs the PHP extensions PrestaShop requires (`mysqli`, `pdo_mysql`, `gd`, `intl`, `mbstring`, `zip`, `curl`, `bcmath`);
5. add the container entrypoint that waits for the database, runs PrestaShop's non-interactive `install/index_cli.php` when `PS_ADMIN_PASSWORD` is supplied, and removes the installer directory after successful installation;
6. build the immutable artifact image;
7. record build provenance.

Build progress is reported to standard error as a percentage with the current
stage: an in-place progress bar on interactive terminals, or plain progress
lines when output is redirected or running in CI. Download progress uses the
upstream `Content-Length` when available, and Docker BuildKit steps advance the
build percentage as each instruction completes. Final artifact, digest and
provenance output remains on standard output, so existing scripts are
unaffected.

The artifact image name is deterministic: `shopstack-app-<organisation>-<project>:<application-version>`. The rendered infrastructure uses this image for the application service, so the deployed application runtime is the built artifact rather than the raw PHP runtime.

## Runtime configuration and data

The application service receives its database connection, domain, shop name and TLS mode as environment variables. When the project declares `ADMIN_PASSWORD`, the entrypoint runs the PrestaShop CLI installer non-interactively and creates the initial administrator account. Without `ADMIN_PASSWORD`, the web installer remains available for a manual first install. On every start of an installed shop, the entrypoint synchronizes PrestaShop's persisted SSL configuration (`PS_SSL_ENABLED` and `PS_SSL_ENABLED_EVERYWHERE`) with the desired `PS_ENABLE_SSL` setting, clears the regenerable PrestaShop production cache when the setting changes, and restores writable runtime directory ownership for `www-data`. This keeps TLS enable/disable applies and container replacements consistent with the persisted application volumes.

Writable PrestaShop runtime data is mounted on named volumes so replacing the application container does not lose state:

- `/var/www/html/app/config` - generated `parameters.php` and Symfony parameters;
- `/var/www/html/var` - cache, logs and installation marker;
- `/var/www/html/img` - product and category images;
- `/var/www/html/upload` - uploaded customer files;
- `/var/www/html/download` - downloadable product files.

Application code remains in the immutable artifact image. Theme asset cache directories under each theme's `assets/cache` and the regenerable theme metadata directory `/var/www/html/config/themes` are created and made writable for `www-data` at container start and are treated as regenerable runtime cache. Customisation changes belong in the customisation repository and are applied at build time, not by editing files inside a running container.

```sh
./bin/shopstack build examples/config \
  --project example-shop --lock locks/example-shop.lock.json
```

## Provenance

Build provenance records:

- application type and version;
- upstream URL and verified checksum;
- base image;
- artifact image name and digest;
- customisation revision (`null` until M6);
- Shopstack version and build time.

Provenance is stored as `provenance.json` alongside deployment state, so the exact build inputs and output are auditable.

## Application health checks

Application-level health checks use the `verify --health-url URL` option documented in [Verification](INFRASTRUCTURE.md#verification). The probe requests the configured HTTP endpoint and includes the result in the verification report. A 2xx or 3xx response is treated as healthy; connection failures or error statuses fail verification. The probe never prints response bodies or secret values.
