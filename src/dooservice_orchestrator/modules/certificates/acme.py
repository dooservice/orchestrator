"""ACME (RFC 8555) DNS-01 issuance for servers the internet cannot reach.

A private server cannot answer HTTP-01, so the name is proved here with a TXT record in the platform's zone.
The account key lives here; the certificate's private key is made on the server and never leaves it,
so only the CSR and the signed certificate cross the bus.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
import httpx

from dooservice_dns import DnsManager

from .constants import (
    JOSE_CONTENT_TYPE,
    LETS_ENCRYPT,
    POLL_ATTEMPTS,
    POLL_SECONDS,
    PROPAGATION_ATTEMPTS,
    PROPAGATION_SECONDS,
    RESOLVERS,
)
from .errors import AcmeFailedError, ChallengeNotReadyError

log = logging.getLogger(__name__)


class AcmeEncoding:
    @staticmethod
    def encode(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    @staticmethod
    def pem_to_der(csr: str) -> bytes:
        body = "".join(line.strip() for line in csr.splitlines() if line.strip() and not line.startswith("-----"))
        if not body:
            raise AcmeFailedError("the signing request is empty")
        return base64.b64decode(body)


class AccountKey:
    def __init__(self, pem: str) -> None:
        private = serialization.load_pem_private_key(pem.encode(), password=None)
        if not isinstance(private, ec.EllipticCurvePrivateKey):
            raise AcmeFailedError("the account key is not an elliptic curve key")
        self.private: ec.EllipticCurvePrivateKey = private

    @classmethod
    def create(cls) -> str:
        key = ec.generate_private_key(ec.SECP256R1())
        return key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode()

    @property
    def jwk(self) -> dict[str, str]:
        numbers = self.private.public_key().public_numbers()
        return {
            "kty": "EC",
            "crv": "P-256",
            "x": AcmeEncoding.encode(numbers.x.to_bytes(32, "big")),
            "y": AcmeEncoding.encode(numbers.y.to_bytes(32, "big")),
        }

    @property
    def thumbprint(self) -> str:
        canonical = json.dumps(self.jwk, separators=(",", ":"), sort_keys=True).encode()
        return AcmeEncoding.encode(hashlib.sha256(canonical).digest())

    def sign(self, payload: bytes) -> bytes:
        signature = self.private.sign(payload, ec.ECDSA(hashes.SHA256()))
        r, s = decode_dss_signature(signature)
        return r.to_bytes(32, "big") + s.to_bytes(32, "big")


class AcmeClient:
    def __init__(
        self,
        key: AccountKey,
        email: str,
        client: httpx.AsyncClient,
        directory_url: str = LETS_ENCRYPT,
        sleep=None,
    ) -> None:
        self.key = key
        self.email = email
        self.client = client
        self.directory_url = directory_url
        self.directory: dict[str, str] = {}
        self.nonce = ""
        self.account = ""
        self.sleep = sleep or self.wait

    @staticmethod
    async def wait(seconds: float) -> None:
        await asyncio.sleep(seconds)

    async def request(self, url: str, payload: dict | None, *, key_id: bool = True) -> httpx.Response:
        """A `payload` of None is ACME's POST-as-GET."""
        if not self.nonce:
            await self.refresh_nonce()
        header: dict[str, object] = {"alg": "ES256", "nonce": self.nonce, "url": url}
        if key_id and self.account:
            header["kid"] = self.account
        else:
            header["jwk"] = self.key.jwk
        protected = AcmeEncoding.encode(json.dumps(header, separators=(",", ":")).encode())
        body = "" if payload is None else AcmeEncoding.encode(json.dumps(payload, separators=(",", ":")).encode())
        signature = AcmeEncoding.encode(self.key.sign(f"{protected}.{body}".encode()))
        response = await self.client.post(
            url,
            content=json.dumps({"protected": protected, "payload": body, "signature": signature}),
            headers={"Content-Type": JOSE_CONTENT_TYPE},
        )
        self.nonce = response.headers.get("Replay-Nonce", "")
        if response.status_code >= 400:
            raise AcmeFailedError(f"{url}: HTTP {response.status_code} {response.text[:300]}")
        return response

    async def refresh_nonce(self) -> None:
        await self.load_directory()
        response = await self.client.head(self.directory["newNonce"])
        self.nonce = response.headers.get("Replay-Nonce", "")

    async def load_directory(self) -> None:
        if self.directory:
            return
        response = await self.client.get(self.directory_url)
        if response.status_code >= 400:
            raise AcmeFailedError(f"the certificate authority did not answer: HTTP {response.status_code}")
        self.directory = response.json()

    async def register(self) -> None:
        await self.load_directory()
        payload: dict[str, object] = {"termsOfServiceAgreed": True}
        if self.email:
            payload["contact"] = [f"mailto:{self.email}"]
        response = await self.request(self.directory["newAccount"], payload, key_id=False)
        self.account = response.headers.get("Location", "")

    async def order(self, domains: list[str], csr: str, dns: DnsManager) -> str:
        await self.register()
        response = await self.request(
            self.directory["newOrder"],
            {"identifiers": [{"type": "dns", "value": domain} for domain in domains]},
        )
        order_url = response.headers.get("Location", "")
        order = response.json()
        published: list[tuple[str, str]] = []
        try:
            challenges = []
            for authorization_url in order["authorizations"]:
                name, value, challenge_url = await self.publish_challenge(authorization_url, dns)
                if name:
                    published.append((name, value))
                    challenges.append((name, value, challenge_url))
            for name, value, challenge_url in challenges:
                await self.await_record(name, value)
                await self.request(challenge_url, {})
            for authorization_url in order["authorizations"]:
                await self.await_status(authorization_url, "valid")
            await self.request(order["finalize"], {"csr": AcmeEncoding.encode(AcmeEncoding.pem_to_der(csr))})
            issued = await self.await_status(order_url, "valid")
            certificate = await self.request(issued["certificate"], None)
            return certificate.text
        finally:
            for name, value in published:
                try:
                    await dns.remove_text_record(name, value)
                except Exception:
                    log.warning("Could not remove the challenge record %s", name, exc_info=True)

    async def publish_challenge(self, authorization_url: str, dns: DnsManager) -> tuple[str, str, str]:
        authorization = (await self.request(authorization_url, None)).json()
        if authorization["status"] == "valid":
            return ("", "", "")
        challenge = next(
            (item for item in authorization["challenges"] if item["type"] == "dns-01"),
            None,
        )
        if challenge is None:
            raise ChallengeNotReadyError(authorization["identifier"]["value"])
        name = f"_acme-challenge.{authorization['identifier']['value']}"
        digest = hashlib.sha256(f"{challenge['token']}.{self.key.thumbprint}".encode()).digest()
        value = AcmeEncoding.encode(digest)
        await dns.add_text_record(name, value)
        return (name, value, challenge["url"])

    async def await_record(self, name: str, value: str) -> None:
        """Uses DNS-over-HTTPS so it works from a container without a resolver, against two resolvers."""
        for attempt in range(PROPAGATION_ATTEMPTS):
            if await self.record_is_visible(name, value):
                return
            await self.sleep(POLL_SECONDS if attempt < 2 else PROPAGATION_SECONDS)
        raise AcmeFailedError(f"{name} did not carry the challenge value after waiting for DNS to catch up")

    async def record_is_visible(self, name: str, value: str) -> bool:
        for resolver in RESOLVERS:
            try:
                response = await self.client.get(
                    resolver,
                    params={"name": name, "type": "TXT"},
                    headers={"Accept": "application/dns-json"},
                )
            except httpx.HTTPError:
                continue
            if response.status_code >= 400:
                continue
            answers = response.json().get("Answer") or []
            if any(value in str(answer.get("data", "")) for answer in answers):
                return True
        return False

    async def await_status(self, url: str, wanted: str) -> dict:
        status = "unknown"
        for _ in range(POLL_ATTEMPTS):
            body = (await self.request(url, None)).json()
            status = body.get("status")
            if status == wanted:
                return body
            if status in {"invalid", "revoked", "deactivated"}:
                raise AcmeFailedError(f"{url}: {json.dumps(body.get('error') or body)[:300]}")
            await self.sleep(POLL_SECONDS)
        raise AcmeFailedError(f"{url}: still {status!r} after waiting")
