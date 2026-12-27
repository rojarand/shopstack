"""Structured logging and secret redaction."""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO

LOG_FILE_ENV = "SHOPSTACK_LOG_FILE"

_warned_log_paths: set[str] = set()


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


def utc_timestamp() -> str:
    """Return the current UTC timestamp in ISO-8601 form."""
    return datetime.now(UTC).isoformat()


def host_resources() -> dict[str, object]:
    """Return lightweight host resource readings for diagnostic logs."""
    resources: dict[str, object] = {}
    try:
        meminfo = Path("/proc/meminfo").read_text(encoding="utf-8")
    except OSError:
        meminfo = ""
    for line in meminfo.splitlines():
        key, _, value = line.partition(":")
        if key == "MemTotal":
            resources["mem_total_kb"] = value.strip().split()[0] if value.strip() else "unknown"
        elif key == "MemAvailable":
            resources["mem_available_kb"] = value.strip().split()[0] if value.strip() else "unknown"
    try:
        loadavg = Path("/proc/loadavg").read_text(encoding="utf-8").split()
        if len(loadavg) >= 3:
            resources["load1"] = loadavg[0]
            resources["load5"] = loadavg[1]
            resources["load15"] = loadavg[2]
    except OSError:
        pass
    return resources


class FileLogger:
    """Append-only JSON-lines logger with timestamping, flushing and fsync.

    The log is opened and synced for every event so the last completed event
    survives a hard host hang or power loss, which is the main reason this
    logger exists.
    """

    def __init__(self, path: Path, secrets: Iterable[str] = ()) -> None:
        self._path = Path(path)
        self._secrets = set(secrets)

    @property
    def path(self) -> Path:
        return self._path

    def log(self, event: str, **fields: object) -> None:
        payload = {"timestamp": utc_timestamp(), "event": event, **fields}
        rendered = redact(
            json.dumps(payload, sort_keys=True, default=str),
            self._secrets,
        )
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open("a", encoding="utf-8") as handle:
            handle.write(rendered + "\n")
            handle.flush()
            os.fsync(handle.fileno())


def file_logger_from_env(secrets: Iterable[str] = ()) -> FileLogger | None:
    """Return a file logger when ``SHOPSTACK_LOG_FILE`` is configured."""
    path = os.environ.get(LOG_FILE_ENV)
    if not path:
        return None
    return FileLogger(Path(path), secrets=secrets)


def log_event(event: str, **fields: object) -> None:
    """Emit a diagnostic log event when persistent file logging is enabled."""
    logger = file_logger_from_env()
    if logger is None:
        return
    try:
        logger.log(event, **fields)
    except OSError as exc:
        path = str(logger.path)
        if path not in _warned_log_paths:
            _warned_log_paths.add(path)
            print(f"warning: cannot write Shopstack log {path}: {exc}", file=sys.stderr)


def log_command_start(argv: Sequence[str]) -> float:
    """Log a command start and return a monotonic timestamp for completion."""
    log_event("command.start", argv=list(argv))
    return time.monotonic()


def log_command_finish(
    argv: Sequence[str],
    returncode: int,
    started: float,
    *,
    error: str | None = None,
) -> None:
    """Log a command completion with its duration and optional error detail."""
    duration = round(time.monotonic() - started, 3)
    fields: dict[str, object] = {
        "argv": list(argv),
        "returncode": returncode,
        "duration_s": duration,
    }
    if error:
        fields["error"] = error[:1000]
    log_event("command.finish", **fields)
