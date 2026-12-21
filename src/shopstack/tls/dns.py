"""DNS-01 provider interface and implementations."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Protocol


class DNSProvider(Protocol):
    """A DNS-01 challenge provider that publishes TXT records."""

    def create_txt(self, name: str, value: str) -> None: ...

    def delete_txt(self, name: str, value: str) -> None: ...


class FileDNSProvider:
    """A DNS provider that records TXT records in a JSON file.

    Intended for local ACME test servers (for example Pebble challtestsrv) and
    for tests. Real providers (Cloudflare, Route53 and so on) implement the same
    ``DNSProvider`` protocol.
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def _load(self) -> list[dict[str, str]]:
        if not self.path.exists():
            return []
        data = json.loads(self.path.read_text(encoding="utf-8") or "[]")
        return [dict(item) for item in data]

    def _save(self, records: list[dict[str, str]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(records, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def create_txt(self, name: str, value: str) -> None:
        records = self._load()
        records.append({"name": name, "value": value})
        self._save(records)

    def delete_txt(self, name: str, value: str) -> None:
        records = [
            record
            for record in self._load()
            if not (record.get("name") == name and record.get("value") == value)
        ]
        self._save(records)
