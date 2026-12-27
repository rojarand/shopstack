"""Upstream distribution retrieval and checksum verification."""

from __future__ import annotations

import hashlib
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from shopstack.application.errors import ChecksumError, RetrievalError
from shopstack.logging import log_event

UrlOpener = Callable[..., Any]
DownloadProgress = Callable[[int, int | None], None]

_CHUNK_SIZE = 65536


def _content_length(response: Any) -> int | None:
    headers = getattr(response, "headers", None)
    if headers is None or not hasattr(headers, "get"):
        return None
    value = headers.get("Content-Length")
    if value is None:
        return None
    try:
        length = int(value)
    except (TypeError, ValueError):
        return None
    return length if length > 0 else None


def sha256_file(path: Path) -> str:
    """Return the SHA-256 digest of a file in ``sha256:<hex>`` form."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK_SIZE):
            digest.update(chunk)
    return f"sha256:{digest.hexdigest()}"


def verify_sha256(path: Path, expected: str) -> None:
    """Verify a file's SHA-256 digest, raising ChecksumError on mismatch."""
    actual = sha256_file(path)
    if actual != expected:
        raise ChecksumError(f"checksum mismatch for {path.name}: expected {expected}, got {actual}")


def download(
    url: str,
    dest: Path,
    *,
    urlopen: UrlOpener = urllib.request.urlopen,
    progress: DownloadProgress | None = None,
) -> None:
    """Download ``url`` to ``dest`` without holding the whole file in memory."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with urlopen(url, timeout=120.0) as response, dest.open("wb") as out:
            total = _content_length(response)
            log_event("download.start", url=url, dest=str(dest), total_bytes=total)
            downloaded = 0
            if progress is not None:
                progress(downloaded, total)
            while chunk := response.read(_CHUNK_SIZE):
                out.write(chunk)
                downloaded += len(chunk)
                if progress is not None:
                    progress(downloaded, total)
            log_event("download.finish", url=url, dest=str(dest), downloaded_bytes=downloaded)
    except (OSError, urllib.error.URLError) as exc:
        raise RetrievalError(f"cannot download {url}: {exc}") from exc


def retrieve_archive(
    url: str,
    sha256: str,
    dest: Path,
    *,
    urlopen: UrlOpener = urllib.request.urlopen,
    progress: DownloadProgress | None = None,
) -> Path:
    """Download and verify an upstream distribution archive."""
    download(url, dest, urlopen=urlopen, progress=progress)
    verify_sha256(dest, sha256)
    return dest
