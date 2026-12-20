from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from shopstack.tls import (
    AcmeError,
    CertificateManager,
    CertificateStorage,
    FileDNSProvider,
    Http01Solver,
    RenewalError,
    days_remaining,
    generate_csr_pem,
    generate_rsa_key,
    parse_certificate,
    private_key_pem,
)


def _self_signed_cert(domains: list[str], *, days: int = 90) -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, domains[0])])
    san = x509.SubjectAlternativeName([x509.DNSName(domain) for domain in domains])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=days))
        .add_extension(san, critical=False)
        .sign(key, hashes.SHA256())
    )
    return cert.public_bytes(serialization.Encoding.PEM).decode("utf-8")


class _FakeClient:
    def __init__(self, fullchain: str, *, fail: bool = False) -> None:
        self._fullchain = fullchain
        self._fail = fail
        self.calls = 0

    def issue(
        self,
        domains: list[str],
        csr_pem: str,
        *,
        http01: object | None = None,
        dns01: object | None = None,
    ) -> str:
        self.calls += 1
        if self._fail:
            raise AcmeError("acme failed")
        return self._fullchain


def test_key_and_csr_generation() -> None:
    key = generate_rsa_key()
    pem = private_key_pem(key)
    csr = generate_csr_pem(key, ["example.com", "www.example.com"])

    assert pem.startswith("-----BEGIN RSA PRIVATE KEY-----")
    assert csr.startswith("-----BEGIN CERTIFICATE REQUEST-----")


def test_parse_certificate_and_days_remaining() -> None:
    cert = _self_signed_cert(["example.com"], days=30)

    info = parse_certificate(cert)

    assert info.domains == ["example.com"]
    assert 25 <= days_remaining(info.not_after) <= 31
    assert days_remaining(info.not_before) < 0


def test_storage_round_trip_and_private_key_permissions(tmp_path: Path) -> None:
    storage = CertificateStorage(tmp_path)
    cert = _self_signed_cert(["example.com"])

    state = storage.store(private_key_pem="secret-key", fullchain_pem=cert, domains=["example.com"])

    assert storage.load_state() == state
    assert storage.load_fullchain() == cert
    assert storage.load_private_key() == "secret-key"
    mode = os.stat(tmp_path / "private_key.pem").st_mode & 0o777
    assert mode == 0o600


def test_storage_account_key(tmp_path: Path) -> None:
    storage = CertificateStorage(tmp_path)
    storage.store_account_key("account-key")

    assert storage.load_account_key() == "account-key"


def test_file_dns_provider_records_and_deletes(tmp_path: Path) -> None:
    provider = FileDNSProvider(tmp_path / "dns.json")

    provider.create_txt("_acme-challenge.example.com", "token")
    provider.create_txt("_acme-challenge.example.com", "token2")
    provider.delete_txt("_acme-challenge.example.com", "token")

    records = json.loads((tmp_path / "dns.json").read_text(encoding="utf-8"))
    assert records == [{"name": "_acme-challenge.example.com", "value": "token2"}]


def test_http01_solver_presents_and_cleans(tmp_path: Path) -> None:
    solver = Http01Solver(tmp_path / "webroot")

    solver.present("token", "token.keyauth")
    path = tmp_path / "webroot" / ".well-known" / "acme-challenge" / "token"
    assert path.read_text(encoding="utf-8") == "token.keyauth"

    solver.cleanup("token")
    assert not path.exists()


def test_manager_issue_and_reload(tmp_path: Path) -> None:
    cert = _self_signed_cert(["example.com"])
    storage = CertificateStorage(tmp_path)
    client = _FakeClient(cert)
    reloaded: list[bool] = []

    manager = CertificateManager(lambda _key: client, storage, reload=lambda: reloaded.append(True))

    state = manager.issue(["example.com"])

    assert state.domains == ["example.com"]
    assert client.calls == 1
    assert reloaded == [True]
    assert storage.load_account_key() is not None


def test_manager_renew_skips_when_not_due(tmp_path: Path) -> None:
    cert = _self_signed_cert(["example.com"], days=90)
    storage = CertificateStorage(tmp_path)
    storage.store(private_key_pem="key", fullchain_pem=cert, domains=["example.com"])
    client = _FakeClient(cert)

    manager = CertificateManager(lambda _key: client, storage)

    assert manager.renew(["example.com"]) is None
    assert client.calls == 0


def test_manager_renew_issues_when_due(tmp_path: Path) -> None:
    cert = _self_signed_cert(["example.com"], days=90)
    storage = CertificateStorage(tmp_path)
    storage.store(private_key_pem="key", fullchain_pem=cert, domains=["example.com"])
    client = _FakeClient(cert)

    manager = CertificateManager(lambda _key: client, storage)

    result = manager.renew(["example.com"], force=True)

    assert result is not None
    assert client.calls == 1


def test_failed_renewal_retains_existing_certificate(tmp_path: Path) -> None:
    cert = _self_signed_cert(["example.com"], days=90)
    storage = CertificateStorage(tmp_path)
    original = storage.store(
        private_key_pem="original-key",
        fullchain_pem=cert,
        domains=["example.com"],
    )
    client = _FakeClient(cert, fail=True)

    manager = CertificateManager(lambda _key: client, storage)

    with pytest.raises(AcmeError, match="acme failed"):
        manager.renew(["example.com"], force=True)

    assert storage.load_state() == original
    assert storage.load_private_key() == "original-key"


def test_issue_rejects_mismatched_domains(tmp_path: Path) -> None:
    cert = _self_signed_cert(["other.com"], days=90)
    storage = CertificateStorage(tmp_path)
    client = _FakeClient(cert)

    manager = CertificateManager(lambda _key: client, storage)

    with pytest.raises(RenewalError, match="do not match"):
        manager.issue(["example.com"])
