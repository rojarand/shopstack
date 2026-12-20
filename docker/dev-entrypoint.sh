#!/bin/sh
set -eu

uv sync --frozen --group dev --no-progress
exec "$@"
