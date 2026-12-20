"""HTTP-01 and DNS-01 ACME challenge solvers."""

from __future__ import annotations

from pathlib import Path

from shopstack.tls.dns import DNSProvider


class Http01Solver:
    """Serves HTTP-01 challenges from a local webroot."""

    def __init__(self, webroot: Path) -> None:
        self.webroot = Path(webroot)

    def _path(self, token: str) -> Path:
        return self.webroot / ".well-known" / "acme-challenge" / token

    def present(self, token: str, key_auth: str) -> None:
        path = self._path(token)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(key_auth, encoding="utf-8")

    def cleanup(self, token: str) -> None:
        self._path(token).unlink(missing_ok=True)


class Dns01Solver:
    """Publishes DNS-01 TXT records through a DNS provider."""

    def __init__(self, provider: DNSProvider) -> None:
        self.provider = provider

    def present(self, domain: str, validation: str) -> None:
        self.provider.create_txt(f"_acme-challenge.{domain}", validation)

    def cleanup(self, domain: str, validation: str) -> None:
        self.provider.delete_txt(f"_acme-challenge.{domain}", validation)
