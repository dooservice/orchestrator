from __future__ import annotations

from dooservice_kernel.errors import BadRequestError, ConflictError, UnavailableError


class DnsProviderNotSupportedError(UnavailableError):
    code = "dns_provider_not_supported"
    title = "DNS Provider Not Supported"

    def __init__(self, provider: str) -> None:
        super().__init__(f"platform_domain.dns.provider '{provider}' is not one this orchestrator can build")


class DnsCredentialMissingError(UnavailableError):
    code = "dns_credential_missing"
    title = "DNS Credential Missing"

    def __init__(self, provider: str, field_name: str) -> None:
        super().__init__(f"platform_domain.dns.{field_name} is required for provider '{provider}'")


class InstanceNameInvalidError(BadRequestError):
    """A dot would bring a domain the platform can neither write records in nor prove to a CA."""

    code = "instance_name_invalid"
    title = "Invalid Name"

    def __init__(self, name: str) -> None:
        super().__init__(f"{name!r} is not a name: use letters, digits and hyphens, with no dots")


class HostnameTakenError(ConflictError):
    """Publishing it would point another customer's address, or the platform's, at this server."""

    code = "hostname_taken"
    title = "Hostname Taken"

    def __init__(self, fqdn: str) -> None:
        super().__init__(f"{fqdn} already answers for something else")
