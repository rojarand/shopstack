# TLS and Certificate Lifecycle

**Status:** Let's Encrypt ACME lifecycle (M8 baseline).

Shopstack manages TLS certificates through ACME (Let's Encrypt and compatible test servers). The configured `settings.tls` (provider, challenge type, email, DNS provider) drives the lifecycle; the project domains come from `domains`. Host nginx is the TLS-terminating reverse proxy; host certificate paths and synchronization mechanics are documented in [Host ingress](INFRASTRUCTURE.md#host-ingress). Applying a TLS-enabled project requires an issued certificate.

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

Every successful `tls issue` or `tls renew` stages the new certificate and key into the host-visible ingress state directory. The host launcher then synchronizes and reloads host nginx as documented in [Host ingress](INFRASTRUCTURE.md#host-ingress).

`shopstack tls renew --all` renews every TLS-enabled project in the repository that is within the renewal window. The host launcher installs and updates a daily host schedule automatically whenever any project in the deployment repository has TLS enabled, and stops and removes it when no remaining project needs it; no manual timer command is required.

The underlying installer (`scripts/install-tls-timer.sh`) installs a systemd timer when systemd is available and otherwise writes `/etc/cron.d/shopstack-tls-renew`; `scripts/remove-host-timer.sh` stops and removes it when no remaining project needs it. The timer runs as the deployment repository owner so created files keep the correct ownership. The launcher also re-runs the installer if the timer is missing, disabled, inactive or points at a different deployment repository.

## Local testing

Pebble is a local ACME test server that does not need a public domain or real DNS. Use the `tls issue` command from [Commands](#commands) with `--directory https://localhost:14000/dir --insecure` pointed at a running Pebble instance.
