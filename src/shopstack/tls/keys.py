"""Key, CSR and certificate helpers."""

from __future__ import annotations

from datetime import UTC, datetime

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from shopstack.tls.models import CertificateInfo


def generate_rsa_key(bits: int = 2048) -> rsa.RSAPrivateKey:
    """Generate an RSA private key for a certificate or ACME account."""
    return rsa.generate_private_key(public_exponent=65537, key_size=bits)


def private_key_pem(key: rsa.RSAPrivateKey) -> str:
    """Serialize a private key to unencrypted PEM."""
    return key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.TraditionalOpenSSL,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")


def generate_csr_pem(key: rsa.RSAPrivateKey, domains: list[str]) -> str:
    """Generate a certificate signing request for the given domains."""
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, domains[0])])
    san = x509.SubjectAlternativeName([x509.DNSName(domain) for domain in domains])
    csr = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(subject)
        .add_extension(san, critical=False)
        .sign(key, hashes.SHA256())
    )
    return csr.public_bytes(serialization.Encoding.PEM).decode("utf-8")


def parse_certificate(pem: str) -> CertificateInfo:
    """Parse certificate metadata from a PEM certificate."""
    cert = x509.load_pem_x509_certificate(pem.encode("utf-8"))
    domains: list[str] = []
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName)
        domains = sorted(san.value.get_values_for_type(x509.DNSName))
    except x509.ExtensionNotFound:
        pass

    return CertificateInfo(
        not_before=cert.not_valid_before_utc.isoformat(),
        not_after=cert.not_valid_after_utc.isoformat(),
        issuer=cert.issuer.rfc4514_string(),
        serial_number=format(cert.serial_number, "x"),
        domains=domains,
    )


def days_remaining(not_after: str, *, now: datetime | None = None) -> int:
    """Return whole days until ``not_after`` (negative when already expired)."""
    expires = datetime.fromisoformat(not_after)
    current = now if now is not None else datetime.now(UTC)
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=UTC)
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    return (expires - current).days
