#!/bin/sh
# Stop and remove a Shopstack host timer for one deployment repository.
# Uses a systemd timer when present, otherwise /etc/cron.d.
#
# Usage: sudo remove-host-timer.sh <deployment-repo-root> <backup|tls>
set -eu

if [ "$(id -u)" -ne 0 ]; then
    echo "error: removing a host timer requires root privileges." >&2
    exit 1
fi

REPO_ROOT=${1:?usage: remove-host-timer.sh <deployment-repo-root> <backup|tls>}
REPO_ROOT=$(CDPATH= cd -- "$REPO_ROOT" && pwd)
KIND=${2:?usage: remove-host-timer.sh <deployment-repo-root> <backup|tls>}

case "$KIND" in
    backup)
        SERVICE_NAME=shopstack-backup-scheduled.service
        TIMER_NAME=shopstack-backup-scheduled.timer
        CRON_FILE=/etc/cron.d/shopstack-backup
        ;;
    tls)
        SERVICE_NAME=shopstack-tls-renew.service
        TIMER_NAME=shopstack-tls-renew.timer
        CRON_FILE=/etc/cron.d/shopstack-tls-renew
        ;;
    *)
        echo "error: unknown timer kind '$KIND' (expected backup or tls)." >&2
        exit 1
        ;;
esac

SERVICE_PATH="/etc/systemd/system/$SERVICE_NAME"
TIMER_PATH="/etc/systemd/system/$TIMER_NAME"

if [ -f "$SERVICE_PATH" ] && grep -Fxq "WorkingDirectory=$REPO_ROOT" "$SERVICE_PATH"; then
    if command -v systemctl >/dev/null 2>&1; then
        systemctl disable --now "$TIMER_NAME" >/dev/null 2>&1 || true
        systemctl stop "$SERVICE_NAME" >/dev/null 2>&1 || true
    fi
    rm -f "$SERVICE_PATH" "$TIMER_PATH"
    if command -v systemctl >/dev/null 2>&1; then
        systemctl daemon-reload >/dev/null 2>&1 || true
    fi
    echo "stopped and removed systemd timer: $TIMER_NAME"
fi

if [ -f "$CRON_FILE" ] && grep -Fq "cd $REPO_ROOT &&" "$CRON_FILE"; then
    rm -f "$CRON_FILE"
    echo "removed cron entry: $CRON_FILE"
fi
