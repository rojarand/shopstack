# Shopstack Operations Guide

**Status:** Initial operational policy. Exact commands and paths will be finalised as implementation progresses.

## 1. Bootstrap

Shopstack installs its own execution prerequisites. Provide required secrets as environment variables (or in project `secrets.env` files) and run the installer once:

```sh
./bin/shopstack install
```

The launcher detects a missing or unusable Docker Engine/Compose v2 plugin, runs `scripts/install-docker.sh` (via `sudo` when not root), starts the Docker daemon if needed, adds the current user to the `docker` group, installs host nginx through `scripts/install-nginx.sh` when nginx is missing, and builds the pinned runtime image. It reports the installed nginx version to the runtime CLI. It is idempotent and safe to re-run. If Docker is installed and the daemon is running, but the current shell does not yet have permission to use `/var/run/docker.sock`, the launcher reports that the shell needs a re-login or `newgrp docker` instead of reinstalling Docker, and uses `sudo` for that invocation. Unsupported distributions fail with an actionable error instead of being guessed. Subsequent commands run through the same launcher.

Host environment variables for declared project secrets and known settings (`SHOPSTACK_REVISION`, `RESTIC_PASSWORD`, `RCLONE_CONFIG`, DNS credentials) are forwarded into the runtime container without being printed. The launcher also forwards the installed host nginx version as `SHOPSTACK_NGINX_VERSION`.

## Troubleshooting logs

The host launcher and runtime CLI write diagnostic logs so a hang or reboot can be traced to its last completed step. The launcher uses `/var/log/shopstack` when that directory is writable by the invoking user (or set `SHOPSTACK_LOG_DIR` to override it), otherwise it falls back to `<deployment-root>/.shopstack-state/logs/`. The directory is mounted into the runtime container at `/var/log/shopstack`.

- `launcher.log` records host-side timestamps for prerequisite checks, runtime image build start/finish and status, each runtime CLI invocation and host nginx synchronization. It also records host load average, available memory and free workspace disk space at each stage.
- `shopstack.log` is JSON lines from the runtime CLI. Every command start and finish, duration, exit code, subprocess call, artifact build step and download stage is recorded and flushed with `fsync` so the last completed event survives a host freeze or power loss.
- Application entrypoint logs are written to stderr (visible through `docker logs`) and appended to `/var/www/html/var/logs/shopstack-entrypoint.log` on the persistent application data volume, with timestamps, host memory readings, load average and stage markers for database wait, PrestaShop installation, TLS synchronization and container start.

Secret values are never logged; the logging helpers apply the same redaction policy as command output.

## Host nginx ingress

Host ingress architecture, managed file layout, validation and rollback are documented in [Host ingress](INFRASTRUCTURE.md#host-ingress).

Operators must not edit Shopstack-managed nginx files directly. Change project domains or TLS settings in Git, re-resolve the lock when the host nginx version changes, and re-apply. Use `shopstack status` for the recorded ingress port and configuration path and nginx logs for request handling.

Do not install or rely on a host Python runtime.

## Interactive menu

Run the menu from the deployment repository root:

```sh
/path/to/shopstack/bin/shopstack menu
```

Running the launcher with no arguments also opens the menu. It presents outcome-based options with short parenthetical explanations, prompts for missing values, prints the equivalent `shopstack` command before executing it, and delegates to the existing CLI implementations. Validation, plan/apply, TLS, backup/restore and customisation safeguards remain in those commands. Host prerequisite installation remains a host-side command documented in [Bootstrap](#1-bootstrap). The host launcher automatically installs or updates the host TLS renewal timer when TLS is enabled and the host backup timer when backups are enabled, and stops and removes a timer when no project in the deployment repository needs it; no manual timer command is required. The menu shows a notice below its options whenever changes require host application. On exit, the launcher asks for the sudo password only when nginx synchronization or timer installation or removal is actually needed, printing why the password is required. When there are no pending host changes, the menu shows no password notice and does not prompt for sudo.

Run the menu from a deployment repository, not from the Shopstack framework repository. If the framework repository is detected, the menu warns and refuses to create a new shop there; create a separate deployment directory on the host and launch the menu from that directory instead. Only the directory the launcher is run from is mounted into the container: use `.` or a relative path inside that directory, or enter the equivalent host path under the mounted workspace directory. Paths outside the mounted workspace are rejected with instructions. Multi-step wizards number each stage and explain what it does before running the equivalent command, including configuration creation, secret entry, validation, lock resolution, artifact building, planning/applying and verification. Secret prompts offer to generate safe random alphanumeric values for password secrets (`DATABASE_PASSWORD`, `ADMIN_PASSWORD`, `RESTIC_PASSWORD`, `BACKUP_ENCRYPTION_KEY`); generated values are stored only in the mode-0600 project `secrets.env` and are not printed. Non-password credentials such as SSH private keys and cloud credential files are entered manually.

After an apply or TLS issue/renew, the menu explains that host nginx changes are staged but not active yet, prints the expected shop addresses, DNS and firewall checks, and asks whether to exit so the host launcher can synchronize `/etc/nginx/conf.d` and reload nginx. Host nginx is not reloaded while the menu process remains open.

Guided setup continues after the initial deployment. When the menu exits to synchronize host nginx, the launcher automatically resumes the menu with the next guided stage. The wizard then offers to enable HTTPS through Let's Encrypt HTTP-01, guides backup storage selection (SFTP, Google Drive or both), destination and schedule configuration, initializes the configured backup repositories, and finishes with a summary of shop/admin addresses, configuration paths, TLS/backup status and automatic host timer installation. Backup configuration is verified by initializing the repository; if that fails, the wizard reports the failure and re-prompts for corrected destination settings and credentials until repository initialization succeeds or the operator chooses to stop and retry later. Choosing to decline a step records that it was skipped and still lets the remaining steps continue.

The menu option `Inspect or check a shop` selects a project without requiring secrets and offers an overview with login access, status and health, live PrestaShop fields, and TLS certificate status. The overview and guided setup summary use live inspection on every call: they observe Docker services, query the running application container and database in read-only mode, and discover the PrestaShop admin directory from the application filesystem. No admin URL or installation field is cached and no install metadata file is created. When the app container is stopped, the database is unreachable, PrestaShop is not installed or the admin directory is still PrestaShop's blocked default `admin`, the admin URL is reported as unavailable with the reason instead of guessing a URL. In the default-directory case, rebuild and apply the deployment so the new entrypoint renames the admin directory to a secure name.

The menu option `Inspect or check a shop` also exists as the non-interactive `shopstack inspect` command, documented in [Live inspection](INFRASTRUCTURE.md#live-inspection) and [Live PrestaShop fields](APPLICATION.md#live-prestashop-fields).

The backup menu also includes `Configure backup storage`, which shows existing destinations and lets an existing project add or update an SFTP destination, add or update a Google Drive destination, remove a destination or finish. Existing destinations are preserved while adding another, so adding Google Drive to a shop that already uses SFTP does not require re-entering SFTP settings. Removing the last destination disables periodic backups without deleting remote backup data. Manual backups store in all configured destinations by default; the menu offers `All configured destinations` as the default choice.

The menu also includes `Clean up a shop deployment`, which requires typing the project id to confirm full removal of runtime resources, associated containers, image, ingress route, no-longer-needed host timers, state, project configuration and lock. Cleanup does not read or require project secrets or valid project configuration, and tolerates missing lock, state, image or Compose files so a broken deployment can still be removed. Cleanup plan and command details are documented in [Destroying a deployment](INFRASTRUCTURE.md#destroying-a-deployment). After cleanup the menu prompts to exit so the host launcher removes the nginx route, reloads nginx and stops any host backup or TLS timer that is no longer needed.

## 2. New shop runbook

1. Bootstrap the host once as described in [Bootstrap](#1-bootstrap).
2. Create a deployment repository and scaffold the project with the only maintained `shopstack init` example:

   ```sh
   mkdir /srv/deployments/example-org && cd /srv/deployments/example-org
   /path/to/shopstack/bin/shopstack init . \
     --organisation example-org --organisation-name "Example Organisation" \
     --project shop-a --name "Shop A" --domain shop-a.example.com \
     --domain www.shop-a.example.com
   ```

3. Create `projects/shop-a/secrets.env` from the generated template and apply the rules in [Secrets](CONFIGURATION.md#secrets). `shopstack init` creates or updates the deployment `.gitignore` so secret files, generated state and restore scratch directories are ignored before secrets are added, and creates a starter deployment `README.md` when none exists.
4. Validate the repository using the command reference in [Validation](CONFIGURATION.md#validation).
5. Resolve the deployment lock using the command reference in [Versioning CLI usage](VERSIONING.md#cli-usage).
6. Build the immutable application artifact using the command reference in [Artifact build](APPLICATION.md#artifact-build).
7. If the project enables TLS, issue the certificate using [TLS commands](TLS.md#commands).
8. Review and apply the deployment plan, then verify the deployment using the command reference in [Infrastructure CLI usage](INFRASTRUCTURE.md#cli-usage).
9. Confirm DNS points the project domains at the host and that host ports 80 and 443 are reachable. The launcher synchronizes ingress configuration as described in [Host ingress](INFRASTRUCTURE.md#host-ingress); `shopstack status` prints the project ingress port.
10. The host launcher installs and updates the TLS renewal timer automatically when TLS is enabled and the backup timer automatically when backups are enabled, as documented in [Renewal schedule and host reload](TLS.md#renewal-schedule-and-host-reload) and [Scheduled backups](BACKUP.md#scheduled-backups).

A disposable live acceptance harness is available at `scripts/e2e-acceptance.sh`. It builds and deploys a new shop, checks shop readiness, live inspection, the secured admin login page and admin directory persistence across container recreation, then exercises local Restic backup, snapshot listing, verification and restore.

## 3. Operating model

Use the Shopstack CLI from its pinned Docker execution image via the `./bin/shopstack` launcher.

Routine changes follow this sequence:

1. update desired configuration in Git;
2. validate configuration;
3. resolve versions or confirm the existing lock;
4. generate and inspect a plan;
5. apply the approved plan;
6. verify services and application health;
7. record deployment state and commit/reconcile lock updates according to repository policy.

Never edit generated server-side files as a substitute for changing desired configuration in Git.

## 4. Deployment safety

- Review the target project and environment before applying.
- Review all replacements and deletions.
- Require explicit confirmation for destructive actions.
- Do not proceed when the plan contains unexplained unknown state.
- Keep a verified backup before high-risk changes.
- Preserve the previous deployment lock and artifact for rollback.
- Do not silently upgrade during restore.

## 5. Secrets

- Keep project secret files outside Git and apply restrictive filesystem permissions.
- Use environment variables only through controlled secret injection; avoid shell history and process-list exposure.
- Do not paste secrets into tickets, logs or generated plans.
- Rotate credentials after suspected exposure.
- Keep Google Drive, remote SSH/SFTP and DNS API credentials separate and least-privileged.
- Back up required secret material only through encrypted backup procedures.

## 6. TLS operations

Certificate lifecycle, commands, challenge configuration and renewal scheduling are documented in [TLS](TLS.md).

Operators should monitor:
- certificate expiry;
- renewal job success/failure;
- ACME challenge failures;
- DNS/API credential validity for DNS-01;
- host nginx certificate deployment and reload health.

A renewal failure must alert operators while retaining the currently valid certificate. Do not overwrite a working certificate with an invalid or incomplete renewal result.

## 7. Backup policy

Destinations, backup collection, snapshot contents, the recovery kit that must be saved outside the host, and backup/restore commands are documented in [Backup and Restore](BACKUP.md).

Each project must declare:
- one or more destinations;
- schedule and timezone;
- retention policy;
- encryption key reference;
- included database and persistent application data;
- verification cadence;
- alerting destination/policy.

Use a separate repository per project and preferably separate credentials/permissions per destination. Keep at least one backup copy off the production host. A local staging cache is not a backup destination by itself.

## 8. Backup verification

A successful upload alone does not prove recoverability. Verification should include:
- repository integrity checks;
- snapshot availability and deployment lock compatibility;
- checksums where applicable;
- periodic test restore to an isolated environment;
- application and database health checks after restore.

Record verification date, result, backup identifier and any limitations.

## 9. Restore procedure

Use the guarded restore workflow and command reference in [Restore](BACKUP.md#restore).

Before restoring, confirm target identity, required secrets, platform compatibility and image availability. After restoring, verify database, persistent files, containers, TLS and application health and record provenance. If a required version is unavailable or incompatible, stop and report it; do not substitute a newer version automatically.

## 10. Incident handling

For a failed deployment or restore:
- preserve logs and plan output after secret redaction;
- capture current observed state;
- avoid repeated destructive retries;
- compare desired config, lock and actual state;
- use the last known-good artifact/lock where appropriate;
- document root cause and recovery actions.

## 11. Operational records

Retain deployment state, backup verification results, failure reports and relevant audit events according to a documented retention policy. These records must not contain secret values.
