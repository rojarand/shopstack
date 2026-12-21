"""Persistent certificate and private-key storage."""

from __future__ import annotations

import json
import os
from pathlib import Path

from shopstack.tls.errors import TlsError
from shopstack.tls.keys import parse_certificate
from shopstack.tls.models import CertificateState

STATE_FILE = "state.json"
CERT_FILE = "cert.pem"
KEY_FILE = "private_key.pem"
ACCOUNT_KEY_FILE = "account_key.pem"


class CertificateStorage:
    """Stores issued certificates and private keys with restrictive permissions."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def store(
        self,
        *,
        private_key_pem: str,
        fullchain_pem: str,
        domains: list[str],
    ) -> CertificateState:
        """Atomically store a validated certificate and its private key."""
        self.root.mkdir(parents=True, exist_ok=True)
        info = parse_certificate(fullchain_pem)
        state = CertificateState(
            schema_version=1,
            domains=domains,
            not_before=info.not_before,
            not_after=info.not_after,
            issuer=info.issuer,
            serial_number=info.serial_number,
        )
        self._write_private(self.root / KEY_FILE, private_key_pem)
        self._atomic_write(self.root / CERT_FILE, fullchain_pem)
        self._atomic_write(
            self.root / STATE_FILE,
            json.dumps(state.model_dump(mode="json"), indent=2, sort_keys=True) + "\n",
        )
        return state

    def store_account_key(self, pem: str) -> None:
        """Persist the ACME account private key."""
        self.root.mkdir(parents=True, exist_ok=True)
        self._write_private(self.root / ACCOUNT_KEY_FILE, pem)

    def load_state(self) -> CertificateState | None:
        path = self.root / STATE_FILE
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise TlsError(f"cannot read certificate state {path}: {exc}") from exc
        return CertificateState.model_validate(data)

    def load_account_key(self) -> str | None:
        path = self.root / ACCOUNT_KEY_FILE
        if not path.exists():
            return None
        return path.read_text(encoding="utf-8")

    def load_fullchain(self) -> str | None:
        path = self.root / CERT_FILE
        if not path.exists():
            return None
        return path.read_text(encoding="utf-8")

    def load_private_key(self) -> str | None:
        path = self.root / KEY_FILE
        if not path.exists():
            return None
        return path.read_text(encoding="utf-8")

    @staticmethod
    def _atomic_write(path: Path, content: str) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(content, encoding="utf-8")
        os.replace(tmp, path)

    @staticmethod
    def _write_private(path: Path, content: str) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(content, encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
