# TLS and Certificate Lifecycle

**Status:** Let's Encrypt ACME lifecycle (M8 baseline).

Shopstack manages TLS certificates through ACME (Let's Encrypt and compatible test servers). The configured `settings.tls` (provider, challenge type, email, DNS provider) drives the lifecycle; the project domains come from `domains`. Host nginx is the TLS-terminating reverse proxy: when TLS is enabled, the managed server block redirects HTTP to HTTPS and references host certificate paths under `/etc/nginx/shopstack-tls/`. Applying a TLS-enabled project requires an issued certificate, and the host launcher stages and validates it with the rest of the nginx configuration before reloading.

## Challenge types

- **HTTP-01** - served from a host-shared webroot at `/var/www/shopstack-acme/.well-known/acme-challenge/<token>`. The host launcher mounts this directory into the runtime CLI and host nginx serves it, so issuance and renewal write tokens directly into the served location.
- **DNS-01** - published as `_acme-challenge.<domain>` TXT records through a `DNSProvider` interface. The initial provider is a file-based provider (for local ACME test servers); real DNS providers implement the same interface.

## Commands

```sh
./bin/shopstack tls issue examples/config \
  --project example-shop

./bin/shopstack tls renew examples/config \
  --project example-shop

./bin/shopstack tls status examples/config \
  --project example-shop
```

Options:

- `--directory` - ACME directory URL (default Let's Encrypt production).
- `--challenge http-01|dns-01` - override the configured challenge.
- `--webroot PATH` - HTTP-01 webroot (default `/var/www/shopstack-acme`).
- `--dns-file PATH` - file DNS provider TXT record file.
- `--reload-command CMD` - command run after a certificate is deployed.
- `renew --force` - renew before the configured threshold.
- `--insecure` - skip ACME server TLS verification (local test servers only).

## Lifecycle and safety

- Account keys, private keys and issued certificates are stored in the project state directory (`.shopstack-state/<org>/<project>/tls/`) with `0600` permissions on private material.
- `renew` re-issues only when a certificate is within 30 days of expiry (or with `--force`).
- A renewed certificate is parsed and validated (domains match, not expired) before it is written; only then is the reload command executed.
- On any failure the previously valid certificate is retained.

## Renewal schedule and host reload

Every successful `tls issue` or `tls renew` stages the new certificate and key into the host-visible ingress state directory. The host launcher then synchronizes the certificate to `/etc/nginx/shopstack-tls/`, runs `nginx -t`, and reloads host nginx only when validation passes.

`shopstack tls renew --all` renews every TLS-enabled project in the repository that is within the renewal window. Install a daily host schedule with:

```sh
sudo scripts/install-tls-timer.sh /path/to/deployment-repo
```

The script installs a systemd timer when systemd is available and otherwise writes `/etc/cron.d/shopstack-tls-renew`. The timer runs as the deployment repository owner so created files keep the correct ownership.

## Local testing

Pebble is a local ACME test server that does not need a public domain or real DNS. Point `--directory` at a running Pebble instance and use `--insecure`:

```sh
./bin/shopstack tls issue examples/config \
  --project example-shop \
  --directory https://localhost:14000/dir --insecure \
  --webroot /var/www/shopstack-acme
```
