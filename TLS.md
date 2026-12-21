# TLS and Certificate Lifecycle

**Status:** Let's Encrypt ACME lifecycle (M8 baseline).

Shopstack manages TLS certificates through ACME (Let's Encrypt and compatible test servers). The configured `settings.tls` (provider, challenge type, email, DNS provider) drives the lifecycle; the project domains come from `domains`.

## Challenge types

- **HTTP-01** - served from a webroot at `/.well-known/acme-challenge/<token>`.
- **DNS-01** - published as `_acme-challenge.<domain>` TXT records through a `DNSProvider` interface. The initial provider is a file-based provider (for local ACME test servers); real DNS providers implement the same interface.

## Commands

```sh
docker compose run --rm dev shopstack tls issue examples/config \
  --project example-shop

docker compose run --rm dev shopstack tls renew examples/config \
  --project example-shop

docker compose run --rm dev shopstack tls status examples/config \
  --project example-shop
```

Options:

- `--directory` - ACME directory URL (default Let's Encrypt production).
- `--challenge http-01|dns-01` - override the configured challenge.
- `--webroot PATH` - HTTP-01 webroot.
- `--dns-file PATH` - file DNS provider TXT record file.
- `--reload-command CMD` - command run after a certificate is deployed.
- `renew --force` - renew before the configured threshold.
- `--insecure` - skip ACME server TLS verification (local test servers only).

## Lifecycle and safety

- Account keys, private keys and issued certificates are stored in the project state directory (`.shopstack-state/<org>/<project>/tls/`) with `0600` permissions on private material.
- `renew` re-issues only when a certificate is within 30 days of expiry (or with `--force`).
- A renewed certificate is parsed and validated (domains match, not expired) before it is written; only then is the reload command executed.
- On any failure the previously valid certificate is retained.

## Local testing

Pebble is a local ACME test server that does not need a public domain or real DNS. Point `--directory` at a running Pebble instance and use `--insecure`:

```sh
docker compose run --rm dev shopstack tls issue examples/config \
  --project example-shop \
  --directory https://localhost:14000/dir --insecure \
  --webroot /tmp/webroot
```
