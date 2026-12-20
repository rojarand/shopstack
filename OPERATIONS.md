# Shopstack Operations Guide

**Status:** Initial operational policy. Exact commands and paths will be finalised as implementation progresses.

## 1. Operating model

Use the Shopstack CLI from its pinned Docker execution image. Do not install or rely on a host Python runtime.

Routine changes follow this sequence:

1. update desired configuration in Git;
2. validate configuration;
3. resolve versions or confirm the existing lock;
4. generate and inspect a plan;
5. apply the approved plan;
6. verify services and application health;
7. record deployment state and commit/reconcile lock updates according to repository policy.

Never edit generated server-side files as a substitute for changing desired configuration in Git.

## 2. Deployment safety

- Review the target project and environment before applying.
- Review all replacements and deletions.
- Require explicit confirmation for destructive actions.
- Do not proceed when the plan contains unexplained unknown state.
- Keep a verified backup before high-risk changes.
- Preserve the previous deployment lock and artifact for rollback.
- Do not silently upgrade during restore.

## 3. Secrets

- Keep project secret files outside Git and apply restrictive filesystem permissions.
- Use environment variables only through controlled secret injection; avoid shell history and process-list exposure.
- Do not paste secrets into tickets, logs or generated plans.
- Rotate credentials after suspected exposure.
- Keep Google Drive, remote SSH/SFTP and DNS API credentials separate and least-privileged.
- Back up required secret material only through encrypted backup procedures.

## 4. TLS operations

Shopstack should issue certificates through Let's Encrypt and renew them automatically.

Operators should monitor:
- certificate expiry;
- renewal job success/failure;
- ACME challenge failures;
- DNS/API credential validity for DNS-01;
- proxy certificate deployment and reload health.

A renewal failure must alert operators while retaining the currently valid certificate. Do not overwrite a working certificate with an invalid or incomplete renewal result.

## 5. Backup policy

Each project must declare:
- one or more destinations;
- schedule and timezone;
- retention policy;
- encryption key reference;
- included database and persistent application data;
- verification cadence;
- alerting destination/policy.

Initial supported destination types:
- Google Drive via rclone;
- remote Linux host/disk via SFTP/SSH.

Use a separate repository per project and preferably separate credentials/permissions per destination. Keep at least one backup copy off the production host. A local staging cache is not a backup destination by itself.

Backups must be encrypted. The backup manifest must include the deployment lock and exact component identifiers, but never secret values.

## 6. Backup verification

A successful upload alone does not prove recoverability. Verification should include:
- repository integrity checks;
- snapshot/manifest availability;
- checksums where applicable;
- periodic test restore to an isolated environment;
- application and database health checks after restore.

Record verification date, result, backup identifier and any limitations.

## 7. Restore procedure

1. Select the intended backup and destination.
2. Verify repository access and backup integrity.
3. Read the manifest and recorded deployment lock.
4. Check platform compatibility and availability of required images/artifacts.
5. Check that required secret references can be supplied.
6. Generate and review the restore plan.
7. Confirm destructive effects and target.
8. Restore into the intended environment.
9. Verify database, persistent files, containers, TLS and application health.
10. Record restore provenance and resulting state.

If a required version is unavailable or incompatible, stop and report it. Do not substitute a newer version automatically.

## 8. Incident handling

For a failed deployment or restore:
- preserve logs and plan output after secret redaction;
- capture current observed state;
- avoid repeated destructive retries;
- compare desired config, lock and actual state;
- use the last known-good artifact/lock where appropriate;
- document root cause and recovery actions.

## 9. Operational records

Retain deployment and backup manifests, verification results, failure reports and relevant audit events according to a documented retention policy. These records must not contain secret values.
