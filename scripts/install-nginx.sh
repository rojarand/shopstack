#!/bin/sh
# Install and start the host nginx reverse proxy when it is missing.
#
# Idempotent and safe to re-run. Requires root; re-run through sudo when invoked
# as an unprivileged user. Supports Debian/Ubuntu (apt), Fedora and the RHEL
# family (dnf). Other distributions are reported as unsupported.
set -eu

if [ "$(id -u)" -ne 0 ]; then
    echo "error: installing nginx requires root privileges." >&2
    echo "Re-run with: sudo $0" >&2
    exit 1
fi

have_nginx() {
    command -v nginx >/dev/null 2>&1
}

if ! have_nginx; then
    . /etc/os-release

    case "$ID" in
        debian|ubuntu)
            apt-get update
            apt-get install -y --no-install-recommends nginx
            ;;
        fedora)
            dnf -y install nginx
            ;;
        rhel|centos|rocky|almalinux)
            dnf -y install nginx
            ;;
        *)
            echo "error: unsupported distribution '${ID}'." >&2
            echo "Install nginx manually and re-run Shopstack." >&2
            exit 1
            ;;
    esac
fi

mkdir -p /etc/nginx/conf.d /etc/nginx/shopstack-tls \
    /var/www/shopstack-acme/.well-known/acme-challenge
chmod 0755 /var/www/shopstack-acme /var/www/shopstack-acme/.well-known \
    /var/www/shopstack-acme/.well-known/acme-challenge
if [ -n "${SUDO_USER:-}" ] && [ "${SUDO_USER}" != "root" ]; then
    chown -R "${SUDO_USER}" /var/www/shopstack-acme 2>/dev/null || true
fi

if command -v systemctl >/dev/null 2>&1; then
    systemctl enable --now nginx >/dev/null 2>&1 || true
elif command -v service >/dev/null 2>&1; then
    service nginx start >/dev/null 2>&1 || true
fi

nginx -v
echo "nginx is installed and ready."
