#!/bin/sh
# Install a host scheduler that runs due project backups for a deployment
# repository. Uses a systemd timer when available, otherwise /etc/cron.d.
#
# Usage: sudo install-backup-timer.sh <deployment-repo-root>
set -eu

if [ "$(id -u)" -ne 0 ]; then
    echo "error: installing the backup schedule requires root privileges." >&2
    exit 1
fi

REPO_ROOT=${1:?usage: install-backup-timer.sh <deployment-repo-root>}
REPO_ROOT=$(CDPATH= cd -- "$REPO_ROOT" && pwd)
LAUNCHER_CLI=${SHOPSTACK_FRAMEWORK_ROOT:-}
if [ -z "$LAUNCHER_CLI" ]; then
    LAUNCHER_CLI=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
fi
LAUNCHER="$LAUNCHER_CLI/bin/shopstack"
if [ ! -x "$LAUNCHER" ]; then
    echo "error: Shopstack launcher not found or not executable: $LAUNCHER" >&2
    exit 1
fi

RUN_USER=$(stat -c '%U' "$REPO_ROOT" 2>/dev/null || true)
if [ -z "$RUN_USER" ] || [ "$RUN_USER" = "UNKNOWN" ]; then
    RUN_USER=root
fi

if command -v systemctl >/dev/null 2>&1; then
    DOCKER_GROUP_LINE=""
    if getent group docker >/dev/null 2>&1; then
        DOCKER_GROUP_LINE="SupplementaryGroups=docker"
    fi
    cat > /etc/systemd/system/shopstack-backup-scheduled.service <<EOF
[Unit]
Description=Run due Shopstack project backups
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=oneshot
User=$RUN_USER
$DOCKER_GROUP_LINE
WorkingDirectory=$REPO_ROOT
Environment=SHOPSTACK_SKIP_BUILD=1
ExecStart=$LAUNCHER backup run-scheduled .
EOF
    cat > /etc/systemd/system/shopstack-backup-scheduled.timer <<'EOF'
[Unit]
Description=Check and run due Shopstack backups

[Timer]
OnCalendar=*:0/5
AccuracySec=30s
Persistent=false

[Install]
WantedBy=timers.target
EOF
    systemctl daemon-reload
    systemctl enable --now shopstack-backup-scheduled.timer
    echo "installed systemd timer: shopstack-backup-scheduled.timer (user: $RUN_USER)"
else
    mkdir -p /var/log/shopstack
    cat > /etc/cron.d/shopstack-backup <<EOF
*/5 * * * * $RUN_USER cd $REPO_ROOT && SHOPSTACK_SKIP_BUILD=1 $LAUNCHER backup run-scheduled . >>/var/log/shopstack/backup.log 2>&1
EOF
    chmod 0644 /etc/cron.d/shopstack-backup
    echo "installed cron entry: /etc/cron.d/shopstack-backup (user: $RUN_USER)"
fi
