"""ACME client integration using the ``acme`` library."""

from __future__ import annotations

from typing import Protocol

import requests
from acme import challenges as acme_challenges
from acme import client as acme_client
from acme import errors as acme_errors
from acme import messages
from cryptography.hazmat.primitives import serialization
from josepy import jwk

from shopstack.tls.challenges import Dns01Solver, Http01Solver
from shopstack.tls.errors import AcmeError


class AcmeClient(Protocol):
    """A high-level ACME certificate issuer (replaceable in tests)."""

    def issue(
        self,
        domains: list[str],
        csr_pem: str,
        *,
        http01: Http01Solver | None = None,
        dns01: Dns01Solver | None = None,
    ) -> str:
        """Issue a certificate and return the fullchain PEM."""
        ...


def _load_account_key(pem: str) -> jwk.JWKRSA:
    key = serialization.load_pem_private_key(pem.encode("utf-8"), password=None)
    return jwk.JWKRSA(key=key)


class LetEncryptClient:
    """ACME v2 client for Let's Encrypt and compatible test servers."""

    def __init__(
        self,
        directory_url: str,
        email: str,
        account_key_pem: str,
        *,
        user_agent: str = "shopstack",
        verify_ssl: bool = True,
    ) -> None:
        account_key = _load_account_key(account_key_pem)
        self._net = acme_client.ClientNetwork(
            account_key, user_agent=user_agent, verify_ssl=verify_ssl
        )
        try:
            self._directory = messages.Directory.from_json(self._net.get(directory_url).json())
        except requests.exceptions.RequestException as exc:
            raise AcmeError(f"cannot reach ACME directory {directory_url}: {exc}") from exc
        self._client = acme_client.ClientV2(self._directory, net=self._net)
        self._email = email
        self._registered = False

    def register(self) -> None:
        registration = messages.NewRegistration.from_data(
            email=self._email, terms_of_service_agreed=True
        )
        try:
            self._client.new_account(registration)
        except acme_errors.ConflictError as exc:
            existing = messages.RegistrationResource(uri=exc.location, body=registration)
            self._client.query_registration(existing)
        self._registered = True

    def issue(
        self,
        domains: list[str],
        csr_pem: str,
        *,
        http01: Http01Solver | None = None,
        dns01: Dns01Solver | None = None,
    ) -> str:
        try:
            if not self._registered:
                self.register()
            order = self._client.new_order(csr_pem.encode("utf-8"))
            for authorization in order.authorizations:
                self._solve(authorization, http01, dns01)
            finalized = self._client.poll_and_finalize(order)
            return finalized.fullchain_pem
        except (requests.exceptions.RequestException, acme_errors.Error) as exc:
            raise AcmeError(f"ACME request failed: {exc}") from exc

    def _solve(
        self,
        authorization: messages.AuthorizationResource,
        http01: Http01Solver | None,
        dns01: Dns01Solver | None,
    ) -> None:
        domain = authorization.body.identifier.value
        for challenge in authorization.body.challenges:
            challenge_body = challenge.chall
            if isinstance(challenge_body, acme_challenges.HTTP01) and http01 is not None:
                response, validation = challenge_body.response_and_validation(self._net.key)
                http01.present(challenge_body.encode("token"), validation)
                self._client.answer_challenge(challenge, response)
            elif isinstance(challenge_body, acme_challenges.DNS01) and dns01 is not None:
                response, validation = challenge_body.response_and_validation(self._net.key)
                dns01.present(domain, validation)
                self._client.answer_challenge(challenge, response)
