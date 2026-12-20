# syntax=docker/dockerfile:1

ARG PYTHON_IMAGE=python:3.13.5-slim-bookworm
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.14.0

FROM ${UV_IMAGE} AS uv

FROM ${PYTHON_IMAGE} AS base

COPY --from=uv /uv /uvx /bin/

RUN apt-get update \
    && apt-get install --no-install-recommends -y ca-certificates git \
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

RUN groupadd --gid 10001 shopstack \
    && useradd --uid 10001 --gid shopstack --no-create-home \
        --home-dir /app --shell /usr/sbin/nologin shopstack \
    && uv sync --frozen --no-dev --no-progress \
    && chown -R shopstack:shopstack /app

USER shopstack

ENTRYPOINT ["shopstack"]
CMD ["version"]
