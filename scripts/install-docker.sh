#!/bin/sh
# Install Docker Engine and the Docker Compose v2 plugin on the host.
#
# Idempotent and safe to re-run. Requires root; re-run through sudo when invoked
# as an unprivileged user. Supports Debian/Ubuntu (apt), Fedora and the RHEL
# family (dnf). Other distributions are reported as unsupported rather than
# guessed.
set -eu

if [ "$(id -u)" -ne 0 ]; then
    echo "error: installing Docker requires root privileges." >&2
    echo "Re-run with: sudo $0" >&2
    exit 1
fi

have_docker() {
    command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1
}

if ! have_docker; then
    . /etc/os-release

    case "$ID" in
        debian|ubuntu)
            apt-get update
            apt-get install -y ca-certificates curl
            install -m 0755 -d /etc/apt/keyrings
            curl -fsSL "https://download.docker.com/linux/${ID}/gpg" \
                -o /etc/apt/keyrings/docker.asc
            chmod a+r /etc/apt/keyrings/docker.asc
            printf '%s\n' \
                "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/${ID} ${VERSION_CODENAME} stable" \
                > /etc/apt/sources.list.d/docker.list
            apt-get update
            apt-get install -y docker-ce docker-ce-cli containerd.io \
                docker-buildx-plugin docker-compose-plugin
            ;;
        fedora)
            dnf -y install dnf-plugins-core
            dnf -y config-manager --add-repo \
                "https://download.docker.com/linux/fedora/docker-ce.repo"
            dnf -y install docker-ce docker-ce-cli containerd.io \
                docker-buildx-plugin docker-compose-plugin
            ;;
        rhel|centos|rocky|almalinux)
            dnf -y install dnf-plugins-core
            dnf -y config-manager --add-repo \
                "https://download.docker.com/linux/centos/docker-ce.repo"
            dnf -y install docker-ce docker-ce-cli containerd.io \
                docker-buildx-plugin docker-compose-plugin
            ;;
        *)
            echo "error: unsupported distribution '${ID}'." >&2
            echo "Install Docker Engine and the Compose v2 plugin manually." >&2
            exit 1
            ;;
    esac
fi

if ! docker info >/dev/null 2>&1; then
    if command -v systemctl >/dev/null 2>&1; then
        systemctl enable --now docker
    elif command -v service >/dev/null 2>&1; then
        service docker start
    else
        echo "warning: no service manager found; start the Docker daemon manually." >&2
    fi
fi

# Add the invoking user to the docker group so the daemon socket is reachable
# without root. The group takes effect on the user's next login/shell.
if [ -n "${SUDO_USER:-}" ] && [ "${SUDO_USER}" != "root" ]; then
    if ! id -nG "$SUDO_USER" | tr ' ' '\n' | grep -qx docker; then
        usermod -aG docker "$SUDO_USER"
        echo "note: user '$SUDO_USER' was added to the docker group; re-login to use docker without sudo."
    fi
fi

docker --version
docker compose version
if ! docker info >/dev/null 2>&1; then
    echo "error: the Docker daemon is not reachable after installation." >&2
    exit 1
fi

echo "Docker Engine and Compose v2 are installed and running."
