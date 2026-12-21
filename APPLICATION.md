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
4. render a deterministic Dockerfile that layers the application onto the locked PHP runtime image;
5. build the immutable artifact image;
6. record build provenance.

The artifact image name is deterministic: `shopstack-app-<organisation>-<project>:<application-version>`. The rendered infrastructure uses this image for the application service, so the deployed application runtime is the built artifact rather than the raw PHP runtime.

```sh
docker compose run --rm dev shopstack build examples/config \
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

`shopstack verify --health-url <url>` probes an application HTTP endpoint and includes the result in the verification report. A 2xx or 3xx response is treated as healthy; connection failures or error statuses fail verification. The probe never prints response bodies or secret values.

```sh
docker compose run --rm dev shopstack verify examples/config \
  --project example-shop --health-url http://localhost/
```
