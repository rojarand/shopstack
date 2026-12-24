# Backup and Restore

**Status:** Restic backup and restore subsystem (M9 baseline).

Shopstack backs up project data through Restic, a single common engine for all destinations. Repositories are encrypted with a password supplied through the `RESTIC_PASSWORD` environment variable.

## Destinations

Repository URLs are constructed from the destination type and its configured location fields:

- `local` - a local path (useful for tests and staging).
- `sftp` - `sftp:user@host:/path` using `user`, `host` and `path`.
- `google-drive` - `rclone:remote:path` using `remote` and `path`.

Project backup destinations are declared in configuration as documented in [Configuration](CONFIGURATION.md#settings-sections). `shopstack backup create` resolves the repository URL from the selected configured destination. If exactly one destination is configured it is used automatically; with multiple destinations, select one with `--destination NAME`. `--repository URL` remains available as an explicit override for ad hoc backups or before configuration exists.

## Backup set

A backup includes the project's deployment lock, deployment state directory and configuration files. Additional paths can be added with `--paths`.

When the project has a recorded deployment, `shopstack backup create` also collects live data from the running stack before invoking Restic:

- a consistent database dump from the `db` service (`mariadb-dump`, `mysqldump` or `pg_dump`);
- compressed archives of each recorded persistent application volume target.

The collected database dump and application archives are staged under the project's backup staging directory, included in the snapshot, and removed from the local staging directory after the backup completes. The manifest records datasets `config`, `lock`, `state`, and for live deployments `database` and `application-data`.

## Commands

```sh
# One-time repository initialisation.
./bin/shopstack backup init --repository sftp:user@host:/backup

# Create a backup using a configured destination.
./bin/shopstack backup create examples/config \
  --project example-shop --lock locks/example-shop.lock.json \
  --destination google-drive

# List and verify snapshots.
./bin/shopstack backup snapshots --repository sftp:user@host:/backup
./bin/shopstack backup verify --repository sftp:user@host:/backup
```

For project backups, the Restic password is read from the declared project secret `RESTIC_PASSWORD`, falling back to `BACKUP_ENCRYPTION_KEY` when present in the project secret file, and otherwise from the `RESTIC_PASSWORD` environment variable. The repository is encrypted with this password.

## Backup secrets

- `RESTIC_PASSWORD` or `BACKUP_ENCRYPTION_KEY` - password that encrypts the Restic repository. Keep it safe; it is required to restore backups. The menu can generate a safe value for this.
- `BACKUP_SFTP_PRIVATE_KEY` - SSH private key used to authenticate the configured SFTP `user` to the backup server for an `sftp` destination. It is not the Restic repository encryption password. Use the private key corresponding to the remote SSH user and ensure SSH host-key handling is configured for the runtime.
- `GOOGLE_DRIVE_CREDENTIALS` - rclone credentials/configuration used to access the configured Google Drive remote for a `google-drive` destination.

The menu displays these explanations when prompting for secret values. Non-password credentials are not auto-generated.

## Scheduled backups

`shopstack backup run-scheduled` is the non-interactive scheduled entry point. It loads all projects under the configuration root, evaluates each enabled project's cron `schedule` in its configured `timezone` (or host local time when omitted), and creates backups to every configured destination for projects whose schedule is due. Each project's lock is expected at `locks/<project-id>.lock.json`.

```sh
./bin/shopstack backup run-scheduled /path/to/deployment-repo
```

The command tracks the last successful cron slot per project in the project state directory so repeated timer runs in the same window do not duplicate snapshots. With one configured destination the manifest is `backup-manifest.json`; with multiple destinations each destination has `backup-manifest-<destination>.json`.

Install a host schedule that runs the check every five minutes:

```sh
sudo scripts/install-backup-timer.sh /path/to/deployment-repo
```

The script installs a systemd timer when systemd is available and otherwise writes `/etc/cron.d/shopstack-backup`. The timer runs as the deployment repository owner after the host has been bootstrapped, and invokes the command above with `SHOPSTACK_SKIP_BUILD=1` so scheduled runs reuse the pinned runtime image. `--force` runs all backup-enabled projects immediately regardless of their schedule; `--now` overrides the current time for testing.

## Manifest

Each backup records a manifest (`backup-manifest.json`) with the project identity, snapshot ID, lock SHA-256, configuration revision, and the exact resolved component versions (application, PHP, database, web). It is stored in the project state directory and is used to plan restores.

## Restore

Restore is guarded:

1. the repository is verified before anything is changed;
2. a plan is displayed with the snapshot, target and exact recorded component versions;
3. destructive restore requires explicit confirmation (`--approve` or an interactive prompt);
4. the exact snapshot is restored without re-resolving versions.

The restored tree contains configuration, lock, state and (when captured from a live deployment) the staged database dump and application volume archives under the state directory's `backup/staging` path. Database and volume data are restored by an operator from those artifacts using the exact recorded component versions.

```sh
./bin/shopstack restore \
  --repository sftp:user@host:/backup \
  --snapshot <snapshot-id> \
  --target /tmp/restored \
  --manifest .shopstack-state/example-org/example-shop/backup/backup-manifest.json \
  --approve
```

## Restic and rclone

The runtime image includes pinned Restic and rclone binaries (`--restic-bin` overrides the Restic path for local testing). Google Drive destinations additionally require an rclone remote configured with the appropriate credentials, supplied as secrets outside Git.
