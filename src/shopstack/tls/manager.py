"""Certificate lifecycle management: issue, renew, validate and deploy."""

from __future__ import annotations

from collections.abc import Callable

from shopstack.tls.challenges import Dns01Solver, Http01Solver
from shopstack.tls.client import AcmeClient
from shopstack.tls.errors import RenewalError
from shopstack.tls.keys import (
    days_remaining,
    generate_csr_pem,
    generate_rsa_key,
    parse_certificate,
    private_key_pem,
)
from shopstack.tls.models import CertificateState, TlsStatus
from shopstack.tls.storage import CertificateStorage


class CertificateManager:
    """Issues, renews and reports on a project's TLS certificate."""

    def __init__(
        self,
        client_factory: Callable[[str], AcmeClient],
        storage: CertificateStorage,
        *,
        reload: Callable[[], None] | None = None,
        renew_days: int = 30,
    ) -> None:
        self._client_factory = client_factory
        self._storage = storage
        self._reload = reload
        self._renew_days = renew_days

    def _account_key_pem(self) -> str:
        existing = self._storage.load_account_key()
        if existing is not None:
            return existing
        key = generate_rsa_key()
        pem = private_key_pem(key)
        self._storage.store_account_key(pem)
        return pem

    def _client(self) -> AcmeClient:
        return self._client_factory(self._account_key_pem())

    def _issue_and_validate(
        self,
        domains: list[str],
        *,
        http01: Http01Solver | None,
        dns01: Dns01Solver | None,
    ) -> CertificateState:
        key = generate_rsa_key()
        key_pem = private_key_pem(key)
        csr = generate_csr_pem(key, domains)
        fullchain = self._client().issue(domains, csr, http01=http01, dns01=dns01)
        info = parse_certificate(fullchain)
        if set(info.domains) != set(domains):
            raise RenewalError(
                f"issued certificate domains {sorted(info.domains)} do not match "
                f"requested domains {sorted(domains)}"
            )
        if days_remaining(info.not_after) <= 0:
            raise RenewalError("issued certificate is already expired")
        return self._storage.store(
            private_key_pem=key_pem, fullchain_pem=fullchain, domains=domains
        )

    def issue(
        self,
        domains: list[str],
        *,
        http01: Http01Solver | None = None,
        dns01: Dns01Solver | None = None,
    ) -> CertificateState:
        """Issue a new certificate and deploy it after validation."""
        state = self._issue_and_validate(domains, http01=http01, dns01=dns01)
        if self._reload is not None:
            self._reload()
        return state

    def renew(
        self,
        domains: list[str],
        *,
        http01: Http01Solver | None = None,
        dns01: Dns01Solver | None = None,
        force: bool = False,
    ) -> CertificateState | None:
        """Renew the certificate when near expiry; never replace a valid cert on failure."""
        existing = self._storage.load_state()
        if (
            existing is not None
            and not force
            and days_remaining(existing.not_after) > self._renew_days
        ):
            return None

        state = self._issue_and_validate(domains, http01=http01, dns01=dns01)
        if self._reload is not None:
            self._reload()
        return state

    def status(self) -> TlsStatus:
        state = self._storage.load_state()
        if state is None:
            return TlsStatus(present=False)
        return TlsStatus(
            present=True,
            domains=state.domains,
            not_after=state.not_after,
            days_remaining=days_remaining(state.not_after),
            issuer=state.issuer,
        )
