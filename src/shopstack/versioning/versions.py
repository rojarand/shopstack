"""Version parsing and stable-release ordering helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass

_VERSION_RE = re.compile(r"^(?P<numeric>\d+(?:\.\d+){1,3})(?:-(?P<prerelease>[0-9A-Za-z.-]+))?$")


@dataclass(frozen=True)
class ParsedVersion:
    """A numeric release version with optional prerelease suffix."""

    raw: str
    numeric: tuple[int, ...]
    prerelease: str | None

    @property
    def stable(self) -> bool:
        """Whether this version is a stable release."""
        return self.prerelease is None

    @property
    def major_minor(self) -> str:
        """Return the major.minor portion of the numeric version."""
        return f"{self.numeric[0]}.{self.numeric[1]}"

    @property
    def sort_key(self) -> tuple[tuple[int, int, int, int], int, str]:
        """Return a deterministic ordering key with stable releases after prereleases."""
        parts = self.numeric + (0,) * (4 - len(self.numeric))
        padded = (parts[0], parts[1], parts[2], parts[3])
        return (padded, 1 if self.stable else 0, self.prerelease or "")


def parse_version(text: str) -> ParsedVersion:
    """Parse a version string or raise ValueError."""
    match = _VERSION_RE.fullmatch(text)
    if match is None:
        msg = f"invalid version '{text}'"
        raise ValueError(msg)
    numeric = tuple(int(part) for part in match.group("numeric").split("."))
    return ParsedVersion(
        raw=text,
        numeric=numeric,
        prerelease=match.group("prerelease"),
    )


def version_sort_key(text: str) -> tuple[tuple[int, int, int, int], int, str]:
    """Return a deterministic sort key for a version string."""
    return parse_version(text).sort_key
