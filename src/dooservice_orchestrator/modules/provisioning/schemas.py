from __future__ import annotations

from datetime import datetime
import uuid

from spica.fields.validated import Label, Secret, TimeZoneName
from spica.http.responses import Schema

from dooservice_orchestrator.fields.validated import ProviderCode

from .domain import CloudCatalog, CloudCredential, CloudName, CloudServer, ProvisionedServer


class CloudCredentialResponse(Schema):
    cloud: CloudName
    label: str
    token_hint: str
    updated_at: datetime

    @classmethod
    def of(cls, credential: CloudCredential) -> CloudCredentialResponse:
        return cls(
            cloud=credential.cloud,
            label=credential.label,
            token_hint=credential.token_hint,
            updated_at=credential.updated_at,
        )


class SaveCloudCredentialRequest(Schema):
    token: Secret
    label: Label = ""


class ServerRegionResponse(Schema):
    id: str
    city: str
    country: str


class ServerSizeResponse(Schema):
    id: str
    label: str
    vcpus: int
    memory_gb: float
    disk_gb: int
    monthly_price: float
    currency: str
    regions: list[str]


class CloudCatalogResponse(Schema):
    regions: list[ServerRegionResponse]
    sizes: list[ServerSizeResponse]

    @classmethod
    def of(cls, catalog: CloudCatalog) -> CloudCatalogResponse:
        return cls(
            regions=[
                ServerRegionResponse(id=region.id, city=region.city, country=region.country)
                for region in catalog.regions
            ],
            sizes=[
                ServerSizeResponse(
                    id=size.id,
                    label=size.label,
                    vcpus=size.vcpus,
                    memory_gb=size.memory_gb,
                    disk_gb=size.disk_gb,
                    monthly_price=size.monthly_price,
                    currency=size.currency,
                    regions=size.regions,
                )
                for size in catalog.sizes
            ],
        )


class CloudServerResponse(Schema):
    provider_id: str
    name: str
    region: str
    size: str
    ip: str
    running: bool
    monthly_price: float
    currency: str
    enrolled: bool

    @classmethod
    def of(cls, server: CloudServer) -> CloudServerResponse:
        return cls(
            provider_id=server.provider_id,
            name=server.name,
            region=server.region,
            size=server.size,
            ip=server.ip,
            running=server.running,
            monthly_price=server.monthly_price,
            currency=server.currency,
            enrolled=server.enrolled,
        )


class LaunchServerRequest(Schema):
    cloud: CloudName
    name: Label
    region: ProviderCode
    size: ProviderCode
    timezone: TimeZoneName = ""


class ProvisionedServerResponse(Schema):
    id: uuid.UUID
    cloud: CloudName
    name: str
    region: str
    size: str
    ip: str
    state: str
    detail: str
    created_at: datetime

    @classmethod
    def of(cls, server: ProvisionedServer) -> ProvisionedServerResponse:
        return cls(
            id=server.id,
            cloud=server.cloud,
            name=server.name,
            region=server.region,
            size=server.size,
            ip=server.ip,
            state=str(server.state),
            detail=server.detail,
            created_at=server.created_at,
        )


class CloudsResponse(Schema):
    clouds: list[CloudName]
    credentials: list[CloudCredentialResponse]


class StatusReply(Schema):
    ok: bool = True
