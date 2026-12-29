#!/bin/sh
# Disposable end-to-end acceptance flow for a new Shopstack shop.
#
# Requires a host where Shopstack can bootstrap Docker and nginx. Downloads the
# pinned PrestaShop archive and builds the application image, so network access
# and sudo access may be required. The deployment repository is created in a
# temporary directory and removed on exit.
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO_ROOT=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd)
WORK=$(mktemp -d)
cleanup() {
    exit_code=$?
    if [ "$exit_code" -ne 0 ] && [ "${E2E_KEEP:-0}" = "1" ]; then
        echo "keeping failed e2e deployment at $WORK" >&2
        return
    fi
    state_compose="$WORK/.shopstack-state/e2e-org/e2e-shop/compose.yaml"
    if [ -f "$state_compose" ]; then
        docker compose -f "$state_compose" -p e2e-org-e2e-shop down \
            --volumes --remove-orphans >/dev/null 2>&1 \
            || sudo docker compose -f "$state_compose" -p e2e-org-e2e-shop down \
                --volumes --remove-orphans >/dev/null 2>&1 \
            || true
    fi
    if [ -f /etc/nginx/conf.d/shopstack-e2e-org-e2e-shop.conf ]; then
        if [ "$(id -u)" -eq 0 ]; then
            rm -f /etc/nginx/conf.d/shopstack-e2e-org-e2e-shop.conf
            nginx -t >/dev/null 2>&1 && systemctl reload nginx >/dev/null 2>&1 || true
        else
            sudo rm -f /etc/nginx/conf.d/shopstack-e2e-org-e2e-shop.conf
            sudo nginx -t >/dev/null 2>&1 && sudo systemctl reload nginx >/dev/null 2>&1 || true
        fi
    fi
    rm -rf "$WORK"
}
trap cleanup EXIT

cd "$WORK"
"$REPO_ROOT/bin/shopstack" init . \
    --organisation e2e-org \
    --organisation-name "E2E Organisation" \
    --project e2e-shop \
    --name "E2E Shop" \
    --domain e2e.example.test

cat >> projects/e2e-shop/project.toml <<'EOF'

[[secrets]]
name = "RESTIC_PASSWORD"
purpose = "Encryption password for Restic backup repositories; keep it to restore backups"
EOF

cat > projects/e2e-shop/secrets.env <<EOF
DATABASE_PASSWORD=${E2E_DATABASE_PASSWORD:-e2e-database-password}
ADMIN_PASSWORD=${E2E_ADMIN_PASSWORD:-e2e-administrator-password}
RESTIC_PASSWORD=${E2E_RESTIC_PASSWORD:-e2e-restic-password}
EOF
chmod 600 projects/e2e-shop/secrets.env

"$REPO_ROOT/bin/shopstack" validate . --require-secrets
"$REPO_ROOT/bin/shopstack" resolve . --project e2e-shop \
    --output locks/e2e-shop.lock.json
"$REPO_ROOT/bin/shopstack" build . --project e2e-shop \
    --lock locks/e2e-shop.lock.json
"$REPO_ROOT/bin/shopstack" apply . --project e2e-shop \
    --lock locks/e2e-shop.lock.json --auto-approve
STATUS=$("$REPO_ROOT/bin/shopstack" status . --project e2e-shop)
printf '%s\n' "$STATUS"
PORT=$(printf '%s\n' "$STATUS" | sed -n 's/.*127\.0\.0\.1:\([0-9][0-9]*\).*/\1/p')
"$REPO_ROOT/bin/shopstack" verify . --project e2e-shop

wait_for_http() {
    url=$1
    shift
    attempts=0
    until curl -fs -o /dev/null "$@" "$url"; do
        attempts=$((attempts + 1))
        if [ "$attempts" -ge 120 ]; then
            echo "error: endpoint did not become healthy: $url" >&2
            exit 1
        fi
        sleep 2
    done
}

if command -v curl >/dev/null 2>&1; then
    if [ -n "$PORT" ]; then
        wait_for_http "http://127.0.0.1:${PORT}/"
    fi
    wait_for_http "http://127.0.0.1/" -H "Host: e2e.example.test"
else
    echo "warning: curl unavailable; skipping HTTP shop readiness check" >&2
fi

STATE_COMPOSE="$WORK/.shopstack-state/e2e-org/e2e-shop/compose.yaml"

compose() {
    if docker info >/dev/null 2>&1; then
        docker compose "$@"
    else
        sudo docker compose "$@"
    fi
}

INSPECT=$("$REPO_ROOT/bin/shopstack" inspect . --project e2e-shop)
printf '%s\n' "$INSPECT"
ADMIN_URL=$(printf '%s\n' "$INSPECT" | sed -n 's/^  Admin: //p' | head -n 1)
case "$ADMIN_URL" in
    http://*|https://*) ;;
    *)
        echo "error: inspect did not report a usable admin URL: $ADMIN_URL" >&2
        exit 1
        ;;
esac
ADMIN_DIR=$("$REPO_ROOT/bin/shopstack" inspect . --project e2e-shop --fields-only \
    | sed -n 's/^  admin directory: //p')
case "$ADMIN_DIR" in
    admin|"")
        echo "error: admin directory is missing or still default: $ADMIN_DIR" >&2
        exit 1
        ;;
esac
PERSISTED_ADMIN_DIR=$(
    compose --env-file projects/e2e-shop/secrets.env -f "$STATE_COMPOSE" \
        -p e2e-org-e2e-shop exec -T app cat /var/www/html/var/.shopstack-admin-dir \
        | tr -d '\r\n'
)
if [ "$PERSISTED_ADMIN_DIR" != "$ADMIN_DIR" ]; then
    echo "error: persisted admin directory '$PERSISTED_ADMIN_DIR' != '$ADMIN_DIR'" >&2
    exit 1
fi

if command -v curl >/dev/null 2>&1; then
    ADMIN_CODE=$(curl -sS -o "$WORK/admin-login.html" -w '%{http_code}' \
        -H "Host: e2e.example.test" \
        "http://127.0.0.1:${PORT}/${ADMIN_DIR}/")
    case "$ADMIN_CODE" in
        200|302|303) ;;
        *)
            echo "error: admin login page returned HTTP $ADMIN_CODE" >&2
            exit 1
            ;;
    esac
    if grep -q "renamed the /admin folder" "$WORK/admin-login.html"; then
        echo "error: admin login is blocked by PrestaShop default /admin guard" >&2
        exit 1
    fi
fi

# Recreate the application container and verify the admin name survives.
compose --env-file projects/e2e-shop/secrets.env -f "$STATE_COMPOSE" \
    -p e2e-org-e2e-shop up -d --force-recreate --no-deps app
if command -v curl >/dev/null 2>&1; then
    if [ -n "$PORT" ]; then
        wait_for_http "http://127.0.0.1:${PORT}/"
    fi
    wait_for_http "http://127.0.0.1/" -H "Host: e2e.example.test"
else
    sleep 10
fi
ADMIN_DIR_AFTER=$("$REPO_ROOT/bin/shopstack" inspect . --project e2e-shop --fields-only \
    | sed -n 's/^  admin directory: //p')
if [ "$ADMIN_DIR_AFTER" != "$ADMIN_DIR" ]; then
    echo "error: admin directory changed after container recreation" >&2
    exit 1
fi

# Exercise local Restic backup, snapshot listing, verification and restore.
BACKUP_ROOT=/workspace
BACKUP_REPO=/workspace/e2e-backup-repo
"$REPO_ROOT/bin/shopstack" backup init "$BACKUP_ROOT" \
    --project e2e-shop --repository "$BACKUP_REPO"
"$REPO_ROOT/bin/shopstack" backup create "$BACKUP_ROOT" \
    --project e2e-shop --lock /workspace/locks/e2e-shop.lock.json \
    --repository "$BACKUP_REPO"
MANIFEST="$WORK/.shopstack-state/e2e-org/e2e-shop/backup/backup-manifest.json"
SNAPSHOT_ID=$(sed -n 's/.*"snapshot_id": "\([^"]*\)".*/\1/p' "$MANIFEST" | head -n 1)
if [ -z "$SNAPSHOT_ID" ]; then
    echo "error: backup manifest does not contain a snapshot id" >&2
    exit 1
fi
SNAPSHOTS=$("$REPO_ROOT/bin/shopstack" backup snapshots "$BACKUP_ROOT" \
    --project e2e-shop --repository "$BACKUP_REPO")
printf '%s\n' "$SNAPSHOTS"
printf '%s\n' "$SNAPSHOTS" | grep -q "$SNAPSHOT_ID"
"$REPO_ROOT/bin/shopstack" backup verify "$BACKUP_ROOT" \
    --project e2e-shop --repository "$BACKUP_REPO"
"$REPO_ROOT/bin/shopstack" restore "$BACKUP_ROOT" \
    --project e2e-shop --repository "$BACKUP_REPO" \
    --snapshot "$SNAPSHOT_ID" --target /workspace/e2e-restored \
    --manifest /workspace/.shopstack-state/e2e-org/e2e-shop/backup/backup-manifest.json \
    --approve
if ! find "$WORK/e2e-restored" -path '*/projects/e2e-shop/project.toml' | grep -q .; then
    echo "error: restored tree does not contain the project configuration" >&2
    exit 1
fi

echo "e2e acceptance flow completed"
