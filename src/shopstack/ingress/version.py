"""Installed host nginx version detection and lock validation."""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Mapping, Sequence

from shopstack.ingress.errors import IngressError
from shopstack.versioning.models import DeploymentLock

_NGINX_VERSION_VALUE = re.compile(r"^[0-9]+(?:\.[0-9]+){1,3}$")
_NGINX_VERSION_OUTPUT = re.compile(r"nginx/([0-9]+(?:\.[0-9]+){1,3})")
_VERSION_ENV = "SHOPSTACK_NGINX_VERSION"


def parse_nginx_version_value(raw: str) -> str:
    """Validate an installed nginx version string."""
    value = raw.strip()
    if _NGINX_VERSION_VALUE.fullmatch(value) is None:
        raise IngressError(f"invalid installed nginx version '{value}'")
    return value


def parse_nginx_version_output(output: str) -> str:
    """Extract the version from `nginx -v` output."""
    match = _NGINX_VERSION_OUTPUT.search(output)
    if match is None:
        raise IngressError("could not determine installed nginx version from `nginx -v`")
    return parse_nginx_version_value(match.group(1))


def detect_installed_nginx_version(
    *,
    env: Mapping[str, str] | None = None,
    runner: Sequence[str] | None = None,
) -> str:
    """Return the host-installed nginx version reported to the runtime."""
    source = os.environ if env is None else env
    configured = source.get(_VERSION_ENV)
    if configured:
        return parse_nginx_version_value(configured)

    command = ["nginx", "-v"] if runner is None else list(runner)
    try:
        completed = subprocess.run(command, capture_output=True, text=True, check=False)
    except OSError as exc:
        raise IngressError(
            f"installed nginx version is unavailable; run Shopstack through ./bin/shopstack "
            f"or set {_VERSION_ENV}"
        ) from exc
    if completed.returncode != 0:
        raise IngressError(f"installed nginx version is unavailable; `{' '.join(command)}` failed")
    return parse_nginx_version_output(completed.stdout + completed.stderr)


def validate_installed_nginx_version(lock: DeploymentLock, installed_version: str) -> None:
    """Validate that a lock records the host's currently installed nginx version."""
    expected = lock.components.web.version
    actual = parse_nginx_version_value(installed_version)
    if expected != actual:
        raise IngressError(
            f"lock records web server version '{expected}' but installed nginx version "
            f"is '{actual}'; re-resolve the lock on this host"
        )
