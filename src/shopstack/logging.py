"""Structured logging and secret redaction."""

from __future__ import annotations

import json
import sys
from collections.abc import Iterable
from typing import TextIO


def redact(text: str, secrets: Iterable[str]) -> str:
    """Replace secret values in ``text`` with a placeholder.

    Longer secrets are replaced first so overlapping values are fully masked.
    This is best effort: callers must never place secret values into output in
    the first place, and this function provides a defensive backstop.
    """
    result = text
    for secret in sorted({item for item in secrets if item}, key=len, reverse=True):
        result = result.replace(secret, "[REDACTED]")
    return result


class StructuredLogger:
    """Minimal JSON-lines logger with optional secret redaction."""

    def __init__(self, stream: TextIO | None = None, secrets: Iterable[str] = ()) -> None:
        self._stream = stream if stream is not None else sys.stderr
        self._secrets = set(secrets)

    def log(self, event: str, **fields: object) -> None:
        payload = {"event": event, **fields}
        rendered = redact(
            json.dumps(payload, sort_keys=True, default=str),
            self._secrets,
        )
        self._stream.write(rendered + "\n")
        self._stream.flush()
