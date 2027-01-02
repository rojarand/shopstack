# Backup and Restore

**Status:** Restic backup and restore subsystem (M9 baseline).

Shopstack backs up project data through Restic, a single common engine for all destinations. Repositories are encrypted with a password supplied through the `RESTIC_PASSWORD` environment variable.

## Destinations

Repository URLs are constructed from the destination type and its configured location fields:

- `local` - a local path (useful for tests and staging).
- `sftp` - `sftp:user@host:/path` using `user`, `host` and `path`.
- `google-drive` - `rclone:remote:path` using `remote` and `path`.

Project backup destinations are declared in configuration as documented in [Configuration](CONFIGURATION.md#settings-sections). Multiple destinations may be configured, for example both SFTP and Google Drive. For a new project the guided backup setup offers `sftp only`, `google-drive only` or `both`, and initializes each configured destination. For an existing project, `Configure backup storage` shows the current destinations and lets you add or update an SFTP destination, add or update a Google Drive destination, remove a destination, or finish. Existing destinations are preserved when adding another destination, so adding Google Drive to a shop that already uses SFTP does not require re-entering SFTP settings. Removing a destination does not delete remote backup data; removing the last destination disables periodic backups. `shopstack backup create` stores a backup in every configured destination by default when no destination is selected, writing one manifest per destination named `backup-manifest-<destination>.json`. Use `--destination NAME` to store only in one configured destination. If exactly one destination is configured it is used automatically. `--repository URL` remains available as an explicit override for ad hoc backups or before configuration exists. The interactive `Create backup now` flow offers `All configured destinations` as the default choice when multiple destinations exist.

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

# List and verify snapshots using a configured project destination.
./bin/shopstack backup snapshots examples/config --project example-shop --destination remote-sftp
./bin/shopstack backup verify examples/config --project example-shop --destination remote-sftp

# Explicit repository override for ad hoc checks.
./bin/shopstack backup snapshots --repository sftp:user@host:/backup
./bin/shopstack backup verify --repository sftp:user@host:/backup
```

For project backups, and for `backup snapshots`, `backup verify` and `restore` when given a deployment root and `--project` (with `--destination` or `--repository`), the Restic password is read from the declared project secret `RESTIC_PASSWORD`, falling back to `BACKUP_ENCRYPTION_KEY` when present in the project secret file, and otherwise from the `RESTIC_PASSWORD` environment variable. For `sftp:` repositories, `BACKUP_SFTP_PRIVATE_KEY` is materialized for the Restic invocation so SSH uses key authentication with `StrictHostKeyChecking=accept-new` instead of prompting for a server password. The repository is encrypted with this password.

## Backup secrets

- `RESTIC_PASSWORD` or `BACKUP_ENCRYPTION_KEY` - password that encrypts the Restic repository. Keep it safe; it is required to restore backups. The menu can generate a safe value for this.
- `BACKUP_SFTP_PRIVATE_KEY` - SSH private key material used to authenticate the configured SFTP `user` to the backup server for an `sftp` destination. It is not the Restic repository encryption password. This is the content of the private key file, not a filesystem path. The menu points to the section below and explains the current limitation.
- `GOOGLE_DRIVE_CREDENTIALS` - the rclone configuration file content, as a single-line base64 value, used to access the configured Google Drive remote for a `google-drive` destination.

The menu displays these explanations and the documentation location when prompting for secret values. Non-password credentials are not auto-generated.

### SFTP SSH key

Create a dedicated key pair on the host. The host file `~/.ssh/shopstack_backup_ed25519` is the private key; the matching `.pub` file is the public key:

```sh
ssh-keygen -t ed25519 -a 100 \
  -f ~/.ssh/shopstack_backup_ed25519 \
  -C "shopstack-backup" \
  -N ""
chmod 600 ~/.ssh/shopstack_backup_ed25519
```

`BACKUP_SFTP_PRIVATE_KEY` means the contents of the private key file `~/.ssh/shopstack_backup_ed25519`, not its path and not the `.pub` public key. Keep the private key off Git and only copy the public key to the backup server.

Install the public key on the backup server:

- Prefer the backup provider's control panel: paste the contents of `~/.ssh/shopstack_backup_ed25519.pub` under the backup user's SSH keys.
- `ssh-copy-id` requires a shell login. If the server returns `This service allows sftp connections only.`, `ssh-copy-id` cannot be used. Use the provider panel, or upload the public key over SFTP if the account allows writing `.ssh/authorized_keys` in its home/chroot:

  ```sh
  sftp backup@backup.example.com
  ```

  ```text
  mkdir .ssh
  put /home/zebul/.ssh/shopstack_backup_ed25519.pub .ssh/authorized_keys
  chmod 700 .ssh
  chmod 600 .ssh/authorized_keys
  quit
  ```

  Chrooted SFTP accounts may not read `.ssh/authorized_keys` from the upload location; if so, use the provider panel or ask the server administrator.
- Verify that the public key works for SFTP after installation without falling back to a password:

  ```sh
  sftp -i ~/.ssh/shopstack_backup_ed25519 \
    -o IdentitiesOnly=yes -o BatchMode=yes \
    backup@backup.example.com
  ```

  If this is rejected with `Permission denied (publickey,password)`, the public key is not authorized for the account or the server does not allow key authentication for it. If `backup init` still prompts for the account password, the key is not being used or was rejected and OpenSSH fell back to password authentication. Ensure `BACKUP_SFTP_PRIVATE_KEY` is declared, populated and referenced by the destination, and that the private key matches the authorized public key. The `Warning: Permanently added ... to the list of known hosts` message is expected with `StrictHostKeyChecking=accept-new` and temporary known-hosts files and is not an authentication failure.

Ensure the configured SFTP `path` exists and is writable by the backup user. Verify both the path and write access from an SFTP session using the backup key:

```sh
sftp -i ~/.ssh/shopstack_backup_ed25519 \
  -o IdentitiesOnly=yes -o BatchMode=yes \
  backup@backup.example.com
```

```text
pwd
ls -la
cd <configured path>
mkdir test-write
rmdir test-write
```

Restic creates the repository directories (`snapshots`, `data`, `index`, `keys` and `config`) under the configured path, so the backup user must be able to create directories there.

For chrooted SFTP accounts, the SFTP root `/` is the account's chroot directory, not the host filesystem root. Use the path as seen inside the SFTP session. For example, if `pwd` shows `/` and `ls` shows `upload`, configure `path = "/upload"`, not `path = "/home/sftpuser/upload"`; the host-absolute path would resolve inside the chroot and fail. If initialization fails with `MkdirAll <path>/keys: permission denied` or `MkdirAll <path>/snapshots: permission denied`, use the SFTP session above to check that the configured path is correct for the account's root and writable, and on the server grant ownership or permissions to the backup user where necessary.

Store the private key as a single-line base64 value in `secrets.env`:

```sh
base64 -w0 ~/.ssh/shopstack_backup_ed25519
```

Set the resulting single line as:

```text
BACKUP_SFTP_PRIVATE_KEY=<base64-output>
```

The file must remain mode `0600`. Do not store the path to the key file and do not use the `.pub` public key. Shopstack decodes the value for each backup operation into a temporary mode-0600 key file, passes it to Restic's SSH SFTP invocation with `IdentitiesOnly=yes`, and removes the temporary file after the command. Host-key checking uses `StrictHostKeyChecking=accept-new` with a temporary known-hosts file per backup run.

### Google Drive rclone remote

Shopstack stores Google Drive backups through Restic's `rclone` backend. An rclone remote is a named storage connection saved in rclone's configuration file, for example a Google Drive account named `gdrive`.

Create and authorize the remote with rclone on a machine with a web browser where rclone is installed:

```sh
rclone config
```

Typical answers for a personal Google Drive remote named `gdrive`:

- `n` for a new remote
- name: `gdrive`
- storage type: `drive` (Google Drive)
- `client_id` and `client_secret`: leave blank to use rclone's built-in client unless you use your own Google Cloud OAuth client
- scope: `drive` for full backup access
- `service_account_file`: leave blank for OAuth user authorization
- advanced config: `n`
- use web browser to authenticate: `y`
- sign in to Google and grant rclone access
- shared drive: `n` unless you use a Google Workspace Shared Drive
- confirm: `y`

Verify the remote:

```sh
rclone listremotes
rclone mkdir gdrive:shopstack/example-shop
```

If `rclone listremotes` prints `gdrive:`, the rclone remote name is `gdrive`. Enter it in Shopstack without brackets, without a colon and without a path. The backup path is configured separately, for example `shopstack/example-shop`, and the resulting Restic repository URL is `rclone:gdrive:shopstack/example-shop`. If rclone does not accept `rclone mkdir`, confirm the Google account permission and that the target path is writable.

For a headless server without a browser, run `rclone config` on a workstation with a browser, authorize Google Drive there, then copy the resulting `rclone.conf` to the host. Do not use a service-account JSON path that points to a host file, because Shopstack passes only the configuration content into the runtime container; prefer an OAuth rclone remote whose token is stored inside the config file.

Check the config file location and encode it as a single-line base64 secret:

```sh
rclone config file
base64 -w0 ~/.config/rclone/rclone.conf
```

Set the resulting value as `GOOGLE_DRIVE_CREDENTIALS` in `projects/<project-id>/secrets.env`. The configured remote name must exist as a `[gdrive]` section in that rclone configuration file. Shopstack validates the base64 config, decodes it into a temporary mode-0600 file for each backup operation, passes it to rclone through `RCLONE_CONFIG`, and removes the temporary file afterward. The `rclone.conf` content contains OAuth tokens and must be kept secret, mode `0600` in `secrets.env`, and never committed to Git.

## Scheduled backups

`shopstack backup run-scheduled` is the non-interactive scheduled entry point. It loads all projects under the configuration root, evaluates each enabled project's cron `schedule` in its configured `timezone` (or host local time when omitted), and creates backups to every configured destination for projects whose schedule is due. Each project's lock is expected at `locks/<project-id>.lock.json`.

```sh
./bin/shopstack backup run-scheduled /path/to/deployment-repo
```

The command tracks the last successful cron slot per project in the project state directory so repeated timer runs in the same window do not duplicate snapshots. With one configured destination the manifest is `backup-manifest.json`; with multiple destinations each destination has `backup-manifest-<destination>.json`.

The host launcher installs and updates a host schedule that runs the check every five minutes automatically whenever any project in the deployment repository has backups enabled, and stops and removes it when no remaining project needs it; no manual timer command is required. The underlying installer (`scripts/install-backup-timer.sh`) installs a systemd timer when systemd is available and otherwise writes `/etc/cron.d/shopstack-backup`; `scripts/remove-host-timer.sh` stops and removes it when no remaining project needs it. The timer runs as the deployment repository owner after the host has been bootstrapped, invokes the command above with `SHOPSTACK_SKIP_BUILD=1` so scheduled runs reuse the pinned runtime image, and is re-installed automatically if missing, disabled, inactive or pointing at a different deployment repository. `--force` runs all backup-enabled projects immediately regardless of their schedule; `--now` overrides the current time for testing.

## Manifest

Each backup records a manifest with the project identity, snapshot ID, lock SHA-256, configuration revision, and the exact resolved component versions (application, PHP, database, web). With one destination the manifest is `backup-manifest.json`; with multiple destinations each destination has `backup-manifest-<destination>.json`. Manifests are stored in the project state directory and are used to plan restores.

## Recovery kit

A snapshot alone is not sufficient for recovery. Preserve these items outside the production host and outside Git before relying on backups:

1. **Backup repository** - the configured SFTP or Google Drive Restic repository.
2. **Backup credentials and encryption material** - `RESTIC_PASSWORD` or `BACKUP_ENCRYPTION_KEY`, the SFTP private key secret (`BACKUP_SFTP_PRIVATE_KEY`) or `GOOGLE_DRIVE_CREDENTIALS`, and the repository encryption password. Losing these makes the snapshots unrecoverable.
3. **Project secret file** - `projects/<project-id>/secrets.env`, containing the database and administrator passwords and other declared secrets. Keep it mode `0600`, off Git, and in encrypted or offline secure storage.
4. **Desired deployment state** - the deployment repository configuration (`organisation.toml`, optional `global.toml`, `projects/<project-id>/project.toml`) and deployment locks (`locks/<project-id>.lock.json`). Prefer a pushed Git remote; secrets remain outside Git.
5. **Customisation source** - the per-project customisation repository if the shop uses one, including its committed baseline metadata and patches.
6. **Backup manifest** - a copy per snapshot. `backup-manifest.json` is overwritten by newer manual backups, so save a copy named for the snapshot when it matters.
7. **Artifact image or rebuild inputs** - the immutable `shopstack-app-<organisation>-<project>:<version>` image, or the preserved lock, customisation source and network access needed to rebuild it.
8. **Optional host ingress state** - TLS certificate material is included in the project state backup. Host nginx staged configuration can be regenerated by applying the preserved configuration and lock, or copied from `.shopstack-state/host-nginx` if exact host state is desired.

Example commands for saving the local project files:

```sh
# Keep secrets and recovery copies outside Git with restrictive permissions.
install -d -m 700 /path/to/secure-recovery/<project-id>
install -m 600 projects/<project-id>/secrets.env \
  /path/to/secure-recovery/<project-id>/secrets.env

# Save a manifest copy tied to this snapshot id.
install -d -m 700 /path/to/secure-recovery/<project-id>/manifests
install -m 600 \
  .shopstack-state/<organisation-id>/<project-id>/backup/backup-manifest.json \
  /path/to/secure-recovery/<project-id>/manifests/backup-manifest-<snapshot-id>.json

# Optional: preserve the immutable application image for offline rebuilds.
docker save shopstack-app-<organisation-id>-<project-id>:<version> \
  | gzip > /path/to/secure-recovery/<project-id>/application-image.tar.gz
```

Encrypt the recovery location at rest or store the secret material in a secure password manager. Do not place `secrets.env` or private keys in the deployment Git repository.

Before relying on a backup, verify it and perform a non-destructive restore drill to a new folder as described under [Restore](#restore).

## Restore

When restoring from the interactive menu, Shopstack first asks whether to save the backup files to a folder or recover the running shop. It lists the snapshots available in the selected repository with their ids, timestamps and hostnames, and lets you select one by number or id. If snapshots cannot be listed automatically, run `shopstack backup snapshots` to obtain the snapshot id. The restore target prompt explains that the backup contents are written to a new folder; for a file-only restore that folder is the final output and the running shop is not changed; for live recovery it is a safety copy made before replacing live data. The menu suggests a `restore-<project>-<snapshot-prefix>` folder inside the deployment directory, rejects non-empty or out-of-workspace folders, uses the local backup manifest automatically when present, and reports where restored files were written.

Restore is guarded:

1. the repository is verified before anything is changed;
2. a plan is displayed with the snapshot, target and exact recorded component versions;
3. destructive restore requires explicit confirmation (`--approve` or an interactive prompt);
4. the exact snapshot is restored without re-resolving versions;
5. live recovery requires the backup manifest for project identity and compatibility fallback, verifies the deployment lock restored inside the selected snapshot against the running deployment lock, displays a live recovery plan and requires explicit destructive confirmation.

The restored tree contains configuration, lock, state and (when captured from a live deployment) the staged database dump and application volume archives under the state directory's `backup/staging` path.

```sh
# Restore backup files to a folder only.
./bin/shopstack restore examples/config --project example-shop \
  --destination remote-sftp \
  --snapshot <snapshot-id> \
  --target /tmp/restored \
  --manifest .shopstack-state/example-org/example-shop/backup/backup-manifest.json \
  --approve

# Also replace the running deployment's database and application volume data.
./bin/shopstack restore examples/config --project example-shop \
  --destination remote-sftp \
  --snapshot <snapshot-id> \
  --target /tmp/restored \
  --manifest .shopstack-state/example-org/example-shop/backup/backup-manifest.json \
  --approve --apply

# Explicit repository override works the same way as backup snapshots and verify.
./bin/shopstack restore --repository sftp:user@host:/backup \
  --snapshot <snapshot-id> --target /tmp/restored --approve
```

Live recovery (`--apply`) uses the recorded deployment state and Compose file. It stops the application service, starts the database service if needed, replaces the database contents from `database.sql`/`database.dump`, replaces each recorded PrestaShop application volume from its archive, and restarts the application service. Compatibility is checked against the lock file restored inside the selected snapshot, falling back to the manifest lock when the snapshot has no lock file, so older snapshots can be recovered when their deployment lock still matches the running deployment. Missing manifest, project mismatch, restored-lock mismatch, missing capture files or missing deployment state all fail safely before live data is changed.

## Restic and rclone

The runtime image includes pinned Restic and rclone binaries (`--restic-bin` overrides the Restic path for local testing). Google Drive destinations additionally require an rclone remote configured with the appropriate credentials, supplied as secrets outside Git.
