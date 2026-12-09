from __future__ import annotations

from dooservice_kernel.errors import DomainError


class CertificateError(DomainError):
    status = 502
    title = "Certificate Error"


class AcmeFailedError(CertificateError):
    code = "acme_failed"

    def __init__(self, detail: str) -> None:
        super().__init__(f"the certificate authority refused the order: {detail}")


class ChallengeNotReadyError(CertificateError):
    code = "acme_challenge_missing"

    def __init__(self, domain: str) -> None:
        super().__init__(f"{domain} cannot be proved over DNS by this certificate authority")


class NoDnsProviderError(CertificateError):
    code = "dns_provider_missing"

    def __init__(self) -> None:
        super().__init__("no DNS provider is configured, so no name can be proved from here")


class ServerNotPrivateError(CertificateError):
    status = 400
    code = "server_not_private"

    def __init__(self, agent_id: str) -> None:
        super().__init__(f"{agent_id} is reachable from the internet and gets its certificate itself")
