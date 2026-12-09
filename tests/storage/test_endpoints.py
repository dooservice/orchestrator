import pytest

from dooservice_orchestrator.modules.storage.endpoints import PublicEndpoints
from dooservice_orchestrator.modules.storage.errors import StorageEndpointNotAllowedError


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://s3.amazonaws.com",
        "https://127.0.0.1:9000",
        "https://10.0.0.5",
        "https://169.254.169.254",
        "https://[::1]",
        "https://localhost",
        "https://user:pass@s3.amazonaws.com",
        "ftp://s3.amazonaws.com",
        "https://",
    ],
)
async def test_private_or_plain_endpoints_are_refused(endpoint: str) -> None:
    with pytest.raises(StorageEndpointNotAllowedError):
        await PublicEndpoints.ensure_public_endpoint(endpoint)


async def test_a_public_https_address_passes() -> None:
    await PublicEndpoints.ensure_public_endpoint("https://8.8.8.8")
