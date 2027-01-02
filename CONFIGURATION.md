# Shopstack Configuration

**Status:** Configuration schema version 1 (M1 baseline).

Shopstack configuration describes non-secret desired state in version-controlled TOML files. Secret values are kept outside Git in protected project secret files.

## Repository layout

A deployment/configuration repository uses this layout:

```text
<root>/
  global.toml
  organisation.toml
  projects/
    <project-id>/
      project.toml
      secrets.env        # local only, never committed
```

- `global.toml` is optional. It provides framework-wide defaults.
- `organisation.toml` is required and defines the organisation identity and defaults.
- `projects/<project-id>/project.toml` is required for each project.
- The project directory name must equal the project `id`.
- `secrets.env` is the local project secret file and is not committed.

A complete non-secret example is available in [`examples/config`](examples/config). The corresponding secret template is [`examples/config/projects/example-shop/secrets.env.example`](examples/config/projects/example-shop/secrets.env.example).

Use `shopstack init` to create a compliant organisation/project skeleton, `secrets.env.example` template, deployment `.gitignore` and starter `README.md`; the scaffold command is documented only in the [New shop runbook](OPERATIONS.md#2-new-shop-runbook). Generated projects declare `DATABASE_PASSWORD` and `ADMIN_PASSWORD`. `ADMIN_PASSWORD` enables non-interactive PrestaShop CLI installation when the application container starts.

## Precedence

Configuration is merged deterministically in this order, with later layers overriding earlier ones:

1. Built-in framework defaults.
2. `global.toml` `[defaults]`.
3. `organisation.toml` `[defaults]`.
4. `project.toml` `[settings]`.

Mappings are merged recursively; lists and scalar values are replaced as a whole. Explicit deployment/environment overrides are not part of schema version 1 and will be added when the deployment lifecycle defines the target environment.

## Schema version 1

Every configuration file must declare `schema_version = 1`. Unknown keys are rejected. Types and allowed values are validated strictly.

### Global file

```toml
schema_version = 1

[defaults.deployment]
keep_releases = 5
```

### Organisation file

```toml
schema_version = 1
id = "example-org"
name = "Example Organisation"

[defaults.deployment]
keep_releases = 10
```

`id` must use lowercase letters, digits and single hyphens, with no leading or trailing hyphen.

### Project file

```toml
schema_version = 1
id = "example-shop"
name = "Example Shop"
organisation = "example-org"
domains = ["shop.example.com", "www.example.com"]

[[secrets]]
name = "DATABASE_PASSWORD"
purpose = "Password for the application database user"

[settings.application]
type = "prestashop"
version_policy = "pinned"
version = "8.2.0"
```

Project fields:

- `id`: must match the project directory name.
- `name`: non-empty display name.
- `organisation`: must match the `id` in `organisation.toml`.
- `domains`: one or more lowercase DNS names. Duplicate domains within a project or across projects are rejected.
- `secrets`: explicit secret declarations with a `name` and `purpose`. Names use uppercase letters, digits and underscores. Duplicate names are rejected.
- `settings`: project settings layer.

### Settings sections

All settings sections are optional and inherit from earlier layers.

- `application`: `type` (`prestashop`), `version_policy` (`latest-stable`, `latest-patch` or `pinned`), optional `version`. `version` is required when pinned and forbidden otherwise.
- `runtime`: `php` in `major.minor` form; `memory_limit` such as `512M` or `2G`.
- `database`: `engine` (`mariadb`, `mysql` or `postgresql`), `version_policy`, optional `version` with the same pinned rules as the application.
- `web`: `server` (`nginx`). Nginx is installed and managed on the host as the shared reverse proxy; it is not a project Compose service. Project domains are rendered into its managed server block and the installed host nginx version is recorded in the deployment lock.
- `services.redis`: `enabled` (default `false`), `maxmemory`.
- `services.mail`: `enabled` (default `false`), `provider` (`mailcow`), `host`. Provider and host are required when enabled and forbidden when disabled.
- `tls`: `enabled` (default `false`), `provider` (`letsencrypt`), `challenge` (`http-01` or `dns-01`), `email`, optional `dns_provider`. Enabled TLS requires provider, challenge and email. `dns-01` requires `dns_provider`; `http-01` forbids it.
- `backup`: `enabled` (default `false`), `schedule`, optional `timezone`, `retention_days` (1 to 3650, default 30), and `destinations`. Enabled backup requires a five-field cron `schedule` and at least one destination. `timezone` is an optional IANA timezone name; when omitted the host local timezone is used. Each destination has `name`, `type`, type-specific location fields and `required_secrets`. A `google-drive` destination requires `remote` and `path` and forbids `user` and `host`. An `sftp` destination requires `user`, `host` and `path` and forbids `remote`. Every referenced secret must be declared in the project's `secrets` list. Multiple destinations may be configured in the same project; backup operations document how multiple destinations are used.
- `resources`: optional `cpu_limit` (positive float) and `memory_limit`.
- `deployment`: `environment` (`development`, `staging` or `production`), `keep_releases` (default 3), `require_destructive_confirmation` (default `true`).

Optional services and TLS are disabled unless enabled by configuration. Enabling a feature with incomplete settings, or configuring a feature while it is disabled, is rejected as ambiguous.

## Secrets

Backup-specific secrets and SFTP key setup instructions are documented in [Backup secrets](BACKUP.md#backup-secrets).

Secret names, purposes and templates are version-controlled. Secret values are not.

- Copy `secrets.env.example` to `secrets.env` in the project directory.
- Set restrictive permissions before use: `chmod 600 secrets.env`.
- Permissions with any group or other bits are rejected.
- The file uses `KEY=VALUE` lines; blank lines and `#` comments are ignored. Single or double surrounding quotes are stripped.
- Every declared project secret must be present and non-empty. Undeclared secret names are rejected.
- Diagnostics, exceptions and command output never include secret values.

### Environment-variable secrets

Declared secrets may also be supplied through environment variables named exactly after the secret name (for example `DATABASE_PASSWORD`). Resolution precedence is:

1. the project `secrets.env` file, when present;
2. the environment variable of the same name.

A value supplied in the file takes precedence over the environment. An empty value is an error regardless of source. With `--require-secrets` and no `secrets.env` file, all declared secrets are resolved from the environment; any missing or empty secret is reported without printing values.

`shopstack init` creates a deployment `.gitignore` when missing or adds missing rules to an existing one without overwriting custom rules. It excludes `secrets.env`, `*.secrets.env`, `*.secrets.toml`, local `.env` files and generated state/restore directories while keeping `.example` templates tracked.

## Validation

Validate a configuration repository with the CLI:

```sh
./bin/shopstack validate examples/config
./bin/shopstack validate examples/config --require-secrets
./bin/shopstack validate --project example-shop /path/to/deployment-repo
```

Validation succeeds with exit code `0` and prints one `valid: <organisation>/<project>` line per project. Invalid configuration exits with code `1` and prints actionable diagnostics with the file path and field path to standard error without values.

If a project `secrets.env` exists it is always validated, including permission and secret-name checks. `--require-secrets` additionally makes a missing secret file an error.
