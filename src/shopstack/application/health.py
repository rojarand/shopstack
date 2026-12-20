"""Application-level health checks."""

from __future__ import annotations

import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

from shopstack.application.models import HealthResult

UrlOpener = Callable[..., Any]


def check_http_health(
    url: str,
    *,
    timeout: float = 5.0,
    urlopen: UrlOpener = urllib.request.urlopen,
) -> HealthResult:
    """Probe ``url`` and report whether it returns a successful HTTP status."""
    try:
        with urlopen(url, timeout=timeout) as response:
            raw_status = getattr(response, "status", None) or getattr(response, "code", None)
            status_code = int(raw_status) if raw_status is not None else None
            ok = status_code is not None and 200 <= status_code < 400
            return HealthResult(
                ok=ok,
                status_code=status_code,
                detail=f"HTTP {status_code}" if status_code is not None else "no status",
            )
    except (OSError, urllib.error.URLError, ValueError) as exc:
        return HealthResult(ok=False, status_code=None, detail=str(exc))
