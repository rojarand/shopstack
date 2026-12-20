# Backup and Restore

**Status:** Restic backup and restore subsystem (M9 baseline).

Shopstack backs up project data through Restic, a single common engine for all destinations. Repositories are encrypted with a password supplied through the `RESTIC_PASSWORD` environment variable.

## Destinations

Repository URLs are constructed from the destination type:

- `local` - a local path (useful for tests and staging).
- `sftp` - `sftp:user@host:/path` (remote Linux host).
- `google-drive` - `rclone:remote:path` (Google Drive through rclone).

## Backup set

A backup includes the project's deployment lock, deployment state directory and configuration files. Additional paths (for example application data or a database dump) can be added with `--paths`.

## Commands

```sh
# One-time repository initialisation.
docker compose run --rm dev shopstack backup init --repository sftp:user@host:/backup

# Create a backup.
docker compose run --rm dev shopstack backup create examples/config \
  --project example-shop --lock locks/example-shop.lock.json \
  --repository sftp:user@host:/backup

# List and verify snapshots.
docker compose run --rm dev shopstack backup snapshots --repository sftp:user@host:/backup
docker compose run --rm dev shopstack backup verify --repository sftp:user@host:/backup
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

```sh
docker compose run --rm dev shopstack restore \
  --repository sftp:user@host:/backup \
  --snapshot <snapshot-id> \
  --target /tmp/restored \
  --manifest .shopstack-state/example-org/example-shop/backup/backup-manifest.json \
  --approve
```

## Restic and rclone

The runtime image includes pinned Restic and rclone binaries (`--restic-bin` overrides the Restic path for local testing). Google Drive destinations additionally require an rclone remote configured with the appropriate credentials, supplied as secrets outside Git.
