# syntax=docker/dockerfile:1

ARG PYTHON_IMAGE=python:3.13.5-slim-bookworm
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.14.0
ARG DOCKER_CLI_IMAGE=docker:29.10.2-cli
ARG COMPOSE_IMAGE=docker/compose-bin:v5.8.1

FROM ${UV_IMAGE} AS uv
FROM ${DOCKER_CLI_IMAGE} AS dockercli
FROM ${COMPOSE_IMAGE} AS compose

FROM ${PYTHON_IMAGE} AS base

COPY --from=uv /uv /uvx /bin/

RUN apt-get update \
    && apt-get install --no-install-recommends -y ca-certificates git openssh-client \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=0 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    MYPY_CACHE_DIR=/tmp/mypy-cache \
    RUFF_CACHE_DIR=/tmp/ruff-cache

WORKDIR /workspace

# Development and CI environment. Source is mounted at /workspace by compose.yaml.
FROM base AS dev

COPY pyproject.toml uv.lock README.md ./
COPY src ./src
COPY tests ./tests
COPY docker/dev-entrypoint.sh /usr/local/bin/shopstack-dev

RUN chmod +x /usr/local/bin/shopstack-dev \
    && uv sync --frozen --group dev --no-progress

ENTRYPOINT ["/usr/local/bin/shopstack-dev"]
CMD ["pytest"]

# Minimal runtime image for the Shopstack CLI.
FROM base AS runtime

ENV UV_PROJECT_ENVIRONMENT=/app/.venv \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

COPY pyproject.toml uv.lock README.md ./
COPY src ./src

COPY --from=dockercli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=compose /docker-compose /usr/libexec/docker/cli-plugins/docker-compose
COPY docker/runtime-entrypoint.sh /usr/local/bin/shopstack-runtime

# Install the pinned Restic and rclone binaries for the backup subsystem.
ARG RESTIC_VERSION=0.20.0
ARG RCLONE_VERSION=1.76.1
ENV RESTIC_VERSION=$RESTIC_VERSION RCLONE_VERSION=$RCLONE_VERSION
RUN python3 - <<'PY'
import bz2
import os
import shutil
import urllib.request
import zipfile

machine = os.uname().machine
arch = "arm64" if machine == "aarch64" else "amd64"
restic_version = os.environ["RESTIC_VERSION"]
rclone_version = os.environ["RCLONE_VERSION"]


def download(url, destination):
    request = urllib.request.Request(url, headers={"User-Agent": "shopstack-build/0.1"})
    with urllib.request.urlopen(request) as response, open(destination, "wb") as out:
        shutil.copyfileobj(response, out)


restic_url = (
    f"https://github.com/restic/restic/releases/download/"
    f"v{restic_version}/restic_{restic_version}_linux_{arch}.bz2"
)
download(restic_url, "/tmp/restic.bz2")
with bz2.open("/tmp/restic.bz2") as src, open("/tmp/restic", "wb") as dst:
    shutil.copyfileobj(src, dst)
os.chmod("/tmp/restic", 0o755)
shutil.move("/tmp/restic", "/usr/local/bin/restic")

rclone_url = (
    f"https://downloads.rclone.org/v{rclone_version}/"
    f"rclone-v{rclone_version}-linux-{arch}.zip"
)
download(rclone_url, "/tmp/rclone.zip")
with zipfile.ZipFile("/tmp/rclone.zip") as archive:
    for name in archive.namelist():
        if name.endswith("/rclone"):
            with archive.open(name) as src, open("/tmp/rclone", "wb") as dst:
                shutil.copyfileobj(src, dst)
            break
os.chmod("/tmp/rclone", 0o755)
shutil.move("/tmp/rclone", "/usr/local/bin/rclone")
PY

RUN chmod +x /usr/local/bin/shopstack-runtime /usr/libexec/docker/cli-plugins/docker-compose \
    && groupadd --gid 10001 shopstack \
    && useradd --uid 10001 --gid shopstack --no-create-home \
        --home-dir /app --shell /usr/sbin/nologin shopstack \
    && uv sync --frozen --no-dev --no-progress \
    && chown -R shopstack:shopstack /app

USER shopstack

ENTRYPOINT ["/usr/local/bin/shopstack-runtime"]
CMD ["version"]
