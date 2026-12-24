#!/bin/sh
# Synchronize Shopstack-managed host nginx configuration from a project state
# directory, validate it with nginx -t, and reload nginx only on success.
#
# Usage: sync-nginx.sh <repo-root>
# Requires root; invoked by the host launcher through sudo when needed.
set -eu

REPO_ROOT=${1:?usage: sync-nginx.sh <repo-root>}
DESIRED="$REPO_ROOT/.shopstack-state/host-nginx"
CONF_DIR=/etc/nginx/conf.d
TLS_DIR=/etc/nginx/shopstack-tls
SYNC_MARKER="$DESIRED/.synced"

if [ "$(id -u)" -ne 0 ]; then
    echo "error: synchronizing nginx requires root privileges." >&2
    exit 1
fi

if [ ! -d "$DESIRED" ]; then
    exit 0
fi

mkdir -p "$CONF_DIR" "$TLS_DIR" /var/www/shopstack-acme/.well-known/acme-challenge
chmod 0755 /var/www/shopstack-acme /var/www/shopstack-acme/.well-known \
    /var/www/shopstack-acme/.well-known/acme-challenge
REPO_OWNER=$(stat -c '%U' "$REPO_ROOT" 2>/dev/null || true)
if [ -n "$REPO_OWNER" ] && [ "$REPO_OWNER" != "root" ]; then
    chown -R "$REPO_OWNER" /var/www/shopstack-acme 2>/dev/null || true
fi

BACKUP=$(mktemp -d)
cleanup() {
    rm -rf "$BACKUP"
}
trap cleanup EXIT

backup_managed() {
    mkdir -p "$BACKUP/conf" "$BACKUP/tls"
    for file in "$CONF_DIR"/shopstack-*.conf; do
        [ -f "$file" ] || continue
        cp -p "$file" "$BACKUP/conf/"
    done
    for file in "$TLS_DIR"/*; do
        [ -f "$file" ] || continue
        cp -p "$file" "$BACKUP/tls/"
    done
}

restore_managed() {
    for file in "$CONF_DIR"/shopstack-*.conf; do
        [ -f "$file" ] || continue
        rm -f "$file"
    done
    for file in "$TLS_DIR"/*; do
        [ -f "$file" ] || continue
        rm -f "$file"
    done
    for file in "$BACKUP/conf"/*; do
        [ -f "$file" ] || continue
        cp -p "$file" "$CONF_DIR/"
    done
    for file in "$BACKUP/tls"/*; do
        [ -f "$file" ] || continue
        cp -p "$file" "$TLS_DIR/"
    done
}

changed=0
backup_managed

if [ -d "$DESIRED/conf.d" ]; then
    for source in "$DESIRED/conf.d"/*.conf; do
        [ -f "$source" ] || continue
        name=$(basename "$source")
        destination="$CONF_DIR/shopstack-$name"
        if [ ! -f "$destination" ] || ! cmp -s "$source" "$destination"; then
            cp "$source" "$destination"
            chmod 0644 "$destination"
            chown root:root "$destination" 2>/dev/null || true
            changed=1
        fi
    done
fi

# Remove managed config files that are no longer desired.
for existing in "$CONF_DIR"/shopstack-*.conf; do
    [ -f "$existing" ] || continue
    name=$(basename "$existing")
    key=${name#shopstack-}
    if [ ! -f "$DESIRED/conf.d/$key" ]; then
        rm -f "$existing"
        changed=1
    fi
done

if [ -d "$DESIRED/tls" ]; then
    for source in "$DESIRED/tls"/*; do
        [ -f "$source" ] || continue
        name=$(basename "$source")
        destination="$TLS_DIR/$name"
        if [ ! -f "$destination" ] || ! cmp -s "$source" "$destination"; then
            cp "$source" "$destination"
            case "$name" in
                *.key) chmod 0600 "$destination" ;;
                *) chmod 0644 "$destination" ;;
            esac
            chown root:root "$destination" 2>/dev/null || true
            changed=1
        fi
    done
fi

for existing in "$TLS_DIR"/*; do
    [ -f "$existing" ] || continue
    name=$(basename "$existing")
    if [ ! -f "$DESIRED/tls/$name" ]; then
        rm -f "$existing"
        changed=1
    fi
done

reload_nginx() {
    if command -v systemctl >/dev/null 2>&1; then
        if systemctl is-active --quiet nginx; then
            systemctl reload nginx
        else
            systemctl start nginx
        fi
    elif command -v service >/dev/null 2>&1; then
        if service nginx status >/dev/null 2>&1; then
            service nginx reload
        else
            service nginx start
        fi
    else
        nginx -s reload
    fi
}

if [ "$changed" -eq 1 ]; then
    if ! nginx -t; then
        echo "error: nginx configuration validation failed; restoring previous managed config" >&2
        restore_managed
        exit 1
    fi
    if ! reload_nginx; then
        echo "error: nginx reload failed; restoring previous managed config" >&2
        restore_managed
        nginx -t >/dev/null 2>&1 || true
        reload_nginx >/dev/null 2>&1 || true
        exit 1
    fi
fi

rm -f "$DESIRED/.pending"
touch "$SYNC_MARKER"
exit 0
