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

Set `RESTIC_PASSWORD` in the environment before running (it flows into the runtime image). The Restic repository is encrypted with this password.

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
