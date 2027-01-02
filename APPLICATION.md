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
4. render a deterministic Dockerfile that layers the application onto the locked PHP runtime image and installs the PHP extensions PrestaShop requires (`mysqli`, `pdo_mysql`, `gd` with JPEG, PNG, FreeType and WebP support, `intl`, `mbstring`, `zip`, `curl`, `bcmath`);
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

The application service receives its database connection, domain, shop name and TLS mode as environment variables. At container start, if the application image still contains PrestaShop's default `/admin` directory, the entrypoint renames it before Apache starts to a random `admin<random>` directory name generated with PHP's cryptographic random source the first time it is needed. The generated name is stored in `/var/www/html/var/.shopstack-admin-dir` on the persistent application volume, so container replacements, rebuilds and restores preserve the admin URL. The entrypoint validates a stored or discovered name before using it, treats an already-renamed directory as idempotent, detects an existing non-default admin directory when upgrading from older deployments, and fails clearly when the stored directory is missing. This avoids PrestaShop's back-office login block that requires `/admin` to be renamed and keeps the live admin directory discoverable by `shopstack inspect`. When the project declares `ADMIN_PASSWORD`, the entrypoint runs the PrestaShop CLI installer non-interactively and creates the initial administrator account. Without `ADMIN_PASSWORD`, the web installer remains available for a manual first install. On every start of an installed shop, the entrypoint synchronizes PrestaShop's persisted SSL configuration (`PS_SSL_ENABLED` and `PS_SSL_ENABLED_EVERYWHERE`) with the desired `PS_ENABLE_SSL` setting, clears the regenerable PrestaShop production cache when the setting changes, and restores writable runtime directory ownership for `www-data`. This keeps TLS enable/disable applies and container replacements consistent with the persisted application volumes.

Writable PrestaShop runtime data is mounted on named volumes so replacing the application container does not lose state:

- `/var/www/html/app/config` - generated `parameters.php` and Symfony parameters;
- `/var/www/html/var` - cache, logs and installation marker;
- `/var/www/html/img` - product and category images;
- `/var/www/html/upload` - uploaded customer files;
- `/var/www/html/download` - downloadable product files;
- `/var/www/html/modules` - modules installed or updated through PrestaShop administration;
- `/var/www/html/override` - controller, class and module overrides installed by modules;
- `/var/www/html/themes` - themes uploaded or imported through PrestaShop administration and theme language files;
- `/var/www/html/translations` - language packs and translation files written through PrestaShop administration;
- `/var/www/html/mails` - email templates generated or edited through PrestaShop administration;
- `/var/www/html/config/themes` - saved theme configuration required by the theme manager.

Built-in application code remains in the immutable artifact image. Administrative changes to modules, overrides, themes, translations, email templates and theme configuration are stored in persistent named volumes and included in live backups, so they survive container replacement and restore. The entrypoint makes the top-level `config` directory writable for PrestaShop requirements while keeping configuration code files unchanged, links the admin backup, import, export and autoupgrade backup directories to persistent subdirectories under `/var/www/html/var`, and links `/var/www/html/robots.txt` and `config/settings_custom.inc.php` to persistent storage so PrestaShop database backups, CSV imports, SQL exports, custom configuration and generated robots files survive container replacement. Maintained project customisations should still be captured in the customisation repository and applied at build time rather than edited directly in a running container.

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

## Live PrestaShop fields

`shopstack inspect` and the interactive menu inspect a running PrestaShop deployment through a read-only probe inside the `app` container. The probe reports live installation state, whether the installer directory is present, the discovered admin directory, the first administrator email, shop domain and SSL configuration, database prefix, PrestaShop version, active theme, employee counts and enabled module count. It never returns password hashes, tokens or secret values, and it uses fixed read-only queries and environment-provided database connection settings.

The probe does not create or read an installation metadata marker or rely on the persisted admin directory name as display truth. It discovers the actual admin directory from the live filesystem, while the entrypoint uses the persisted name only to keep the directory name stable across container and restore lifecycles. Observed fields are fetched on every inspection and are not stored in deployment state. The admin URL is shown only when PrestaShop is installed, an admin directory is discovered live, and the directory is not PrestaShop's blocked default `admin` name; otherwise the inspection reports why it is unavailable and, for the default name, instructs the operator to rebuild and apply the artifact.

## Application health checks

Application-level health checks use the `verify --health-url URL` option documented in [Verification](INFRASTRUCTURE.md#verification). The probe requests the configured HTTP endpoint and includes the result in the verification report. A 2xx or 3xx response is treated as healthy; connection failures or error statuses fail verification. The probe never prints response bodies or secret values.
