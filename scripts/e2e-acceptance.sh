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

cat > projects/e2e-shop/secrets.env <<EOF
DATABASE_PASSWORD=${E2E_DATABASE_PASSWORD:-e2e-database-password}
ADMIN_PASSWORD=${E2E_ADMIN_PASSWORD:-e2e-administrator-password}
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
    until curl -fsS -o /dev/null "$@" "$url"; do
        attempts=$((attempts + 1))
        if [ "$attempts" -ge 30 ]; then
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
fi
echo "e2e acceptance flow completed"
