#!/bin/sh
# Run the Shopstack CLI as the invoking host user.
#
# The launcher starts this image as root only so this script can register a
# passwd entry for the host UID/GID. Tools such as OpenSSH require getpwuid()
# to succeed even when the container runs with an arbitrary numeric UID.
set -eu

if [ "$(id -u)" -eq 0 ] && [ -n "${SHOPSTACK_HOST_UID:-}" ]; then
    host_uid="$SHOPSTACK_HOST_UID"
    host_gid="${SHOPSTACK_HOST_GID:-$host_uid}"
    if [ "$host_uid" -ne 0 ]; then
        if ! getent passwd "$host_uid" >/dev/null 2>&1; then
            printf 'shopstack-host:x:%s:%s:Shopstack host user:/tmp:/bin/sh\n' \
                "$host_uid" "$host_gid" >> /etc/passwd
        fi
        if ! getent group "$host_gid" >/dev/null 2>&1; then
            printf 'shopstack-host:x:%s:\n' "$host_gid" >> /etc/group
        fi
        supplementary=""
        for gid in $(id -G); do
            if [ "$gid" -eq 0 ] || [ "$gid" -eq "$host_gid" ]; then
                continue
            fi
            if ! getent group "$gid" >/dev/null 2>&1; then
                printf 'shopstack-host-g%s:x:%s:\n' "$gid" "$gid" >> /etc/group
            fi
            supplementary="${supplementary:+$supplementary,}$gid"
        done
        export HOME=/tmp
        if [ -n "$supplementary" ]; then
            exec setpriv --reuid="$host_uid" --regid="$host_gid" \
                --groups="$supplementary" -- shopstack "$@"
        fi
        exec setpriv --reuid="$host_uid" --regid="$host_gid" \
            --clear-groups -- shopstack "$@"
    fi
fi

exec shopstack "$@"
