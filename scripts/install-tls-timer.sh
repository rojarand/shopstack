#!/bin/sh
# Install a host scheduler that renews TLS certificates for all Shopstack
# projects. Uses a systemd timer when available, otherwise /etc/cron.d.
#
# Usage: sudo install-tls-timer.sh <repo-root>
set -eu

if [ "$(id -u)" -ne 0 ]; then
    echo "error: installing the TLS renewal schedule requires root privileges." >&2
    exit 1
fi

REPO_ROOT=${1:?usage: install-tls-timer.sh <repo-root>}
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
    cat > /etc/systemd/system/shopstack-tls-renew.service <<EOF
[Unit]
Description=Renew Shopstack TLS certificates
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=oneshot
User=$RUN_USER
$DOCKER_GROUP_LINE
WorkingDirectory=$REPO_ROOT
Environment=SHOPSTACK_SKIP_BUILD=1
ExecStart=$LAUNCHER tls renew --all
EOF
    cat > /etc/systemd/system/shopstack-tls-renew.timer <<'EOF'
[Unit]
Description=Daily Shopstack TLS certificate renewal

[Timer]
OnCalendar=*-*-* 03:30:00
Persistent=true
RandomizedDelaySec=1h

[Install]
WantedBy=timers.target
EOF
    systemctl daemon-reload
    systemctl enable --now shopstack-tls-renew.timer
    echo "installed systemd timer: shopstack-tls-renew.timer (user: $RUN_USER)"
else
    mkdir -p /var/log/shopstack
    cat > /etc/cron.d/shopstack-tls-renew <<EOF
30 3 * * * $RUN_USER cd $REPO_ROOT && SHOPSTACK_SKIP_BUILD=1 $LAUNCHER tls renew --all >>/var/log/shopstack/tls-renew.log 2>&1
EOF
    chmod 0644 /etc/cron.d/shopstack-tls-renew
    echo "installed cron entry: /etc/cron.d/shopstack-tls-renew (user: $RUN_USER)"
fi
