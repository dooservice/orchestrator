from __future__ import annotations

from typing import Annotated

from pydantic import Field
from spica.fields.validated import ByteCount, Identifier, Opaque, Secret, Sha256, TextLine
from spica.http.responses import Schema

from dooservice_models import DAILY_BACKUPS_KEPT, MONTHLY_BACKUPS_KEPT, WEEKLY_BACKUPS_KEPT
from dooservice_orchestrator.fields.validated import ProviderCode, StorageEndpoint
from dooservice_orchestrator.modules.nats_identity.api import AgentCredential
from dooservice_protocol import BackupOrigin, VaultCopy

from .domain import CustomerStorage, Location


class UploadedPart(Schema):
    PartNumber: Annotated[int, Field(ge=1, le=10000)]
    ETag: Annotated[str, Field(min_length=1, max_length=256)]


class CustomerStorageResponse(Schema):
    """A customer's bucket, never with its secret key; the access key reduced to its last four characters."""

    endpoint: str
    bucket: str
    region: str
    access_key_hint: str

    @classmethod
    def of(cls, storage: CustomerStorage) -> CustomerStorageResponse:
        return cls(
            endpoint=storage.endpoint,
            bucket=storage.bucket,
            region=storage.region,
            access_key_hint=storage.access_key_hint,
        )


class SaveCustomerStorageRequest(Schema):
    endpoint: StorageEndpoint
    access_key: Secret
    secret_key: Secret
    bucket: ProviderCode
    region: ProviderCode = "us-east-1"


class PlatformDestinationResponse(Schema):
    """What a destination is called, never where it is or how to write to it."""

    name: str


class ProjectHoldingResponse(Schema):
    project_id: str
    project_name: str
    used_bytes: int


class LocationResponse(Schema):
    """`available`: the platform has built it; `active`: this organization's backups go there."""

    position: int
    name: str
    available: bool
    active: bool
    used_bytes: int
    projects: list[ProjectHoldingResponse]
    area: str = ""
    last_copy_at: str | None = None

    @classmethod
    def of(cls, location: Location, area: str = "", last_copy_at: str | None = None) -> LocationResponse:
        return cls(
            position=location.position,
            name=location.name,
            available=location.available,
            active=location.active,
            used_bytes=location.used_bytes,
            area=area,
            last_copy_at=last_copy_at,
            projects=[
                ProjectHoldingResponse(
                    project_id=holding.project_id, project_name=holding.project_name, used_bytes=holding.used_bytes
                )
                for holding in location.projects
            ],
        )


class VaultResponse(Schema):
    area: str
    used_bytes: int
    copies: int
    last_copy_at: str | None
    next_copy_on: str | None
    kept_days: int
    locked_days: int


class RetentionResponse(Schema):
    daily: int = DAILY_BACKUPS_KEPT
    weekly: int = WEEKLY_BACKUPS_KEPT
    monthly: int = MONTHLY_BACKUPS_KEPT


class BackupStorageResponse(Schema):
    """`backup_gb` is `None` when there is no limit; no destinations means backups stay on the server."""

    platform_destinations: list[PlatformDestinationResponse]
    own_storage: CustomerStorageResponse | None = None
    locations: list[LocationResponse] = Field(default_factory=list)
    own_location: LocationResponse | None = None
    backup_gb: int | None = None
    vault: VaultResponse | None = None
    retention: RetentionResponse = Field(default_factory=RetentionResponse)


class StatusReply(Schema):
    ok: bool = True


class AgentUploadPlanRequest(Schema):
    credential: AgentCredential
    backup_id: Identifier
    environment_id: Identifier
    project_name: TextLine
    environment_name: TextLine
    filename: TextLine
    file_size: ByteCount
    sha256: Sha256 = ""
    vault: VaultCopy = VaultCopy.WITH


class SignedUploadResponse(Schema):
    """A multipart upload opened on one destination, every part signed; `seal_key` when that
    destination keeps what it stores sealed."""

    destination: str
    object_key: str
    upload_id: str
    part_urls: list[str]
    part_size: int
    seal_key: str = ""


class AgentUploadPlanResponse(Schema):
    """An empty list is a complete answer: backups stay on the server."""

    uploads: list[SignedUploadResponse]


class AgentAbortRequest(Schema):
    """No object key: the orchestrator reads it back from the row."""

    credential: AgentCredential
    backup_id: Identifier
    destination: TextLine
    upload_id: Opaque


class AgentConfirmRequest(Schema):
    """No object key: the orchestrator reads it back from the row, not trusting the agent."""

    credential: AgentCredential
    backup_id: Identifier
    destination: TextLine
    upload_id: Opaque
    parts: list[UploadedPart]
    size_bytes: ByteCount


class AgentDownloadRequest(Schema):
    credential: AgentCredential
    backup_id: Identifier
    origin: BackupOrigin = BackupOrigin.ANY


class AgentDownloadResponse(Schema):
    """The vault keeps a zip of a backup the others keep as a dump and a file list."""

    download_url: str
    seal_key: str = ""
    object_key: str = ""
    sha256: str = ""
