from __future__ import annotations

from datetime import datetime
from typing import Annotated
import uuid

from pydantic import Field
from spica.fields.validated import (
    ByteCount,
    CustomDomain,
    Description,
    EmailAddress,
    GivenPassword,
    Identifier,
    Opaque,
    OptionalIdentifier,
    TextLine,
    TimeZoneName,
)
from spica.http.responses import Response, Schema

from dooservice_orchestrator.fields.validated import BranchName, LanguageTag, ProviderCode
from dooservice_orchestrator.modules.storage.api import CheckReason, UploadedPart
from dooservice_orchestrator.modules.storage.domain import BackupPlace
from dooservice_protocol import (
    BackupOrigin,
    BackupSource,
    BackupState,
    BackupType,
    DeploymentState,
    DomainState,
    EnvironmentMode,
    EnvironmentState,
    LifecycleState,
    ListedEnvironment,
    StorageType,
)


class ProvisionEnvironmentRequest(Schema):
    branch: BranchName | None = None
    new_branch: bool = False
    source_branch: BranchName | None = None
    odoo_version: ProviderCode | None = None
    admin_email: EmailAddress | None = None
    admin_password: GivenPassword | None = None
    timezone: TimeZoneName | None = None
    language: LanguageTag | None = None
    neutralize: bool = True


class CloneEnvironmentRequest(Schema):
    """`backup_id` clones that full backup instead of the live source, fetched from `origin`.
    `temporary` makes a copy that deletes itself after a day, on the source's branch with its data
    neutralized, whatever else is asked.
    """

    temporary: bool = False
    branch: BranchName | None = None
    new_branch: bool = True
    source_branch: BranchName | None = None
    neutralize: bool = True
    backup_id: OptionalIdentifier = ""
    origin: BackupOrigin = BackupOrigin.ANY


class SetDomainRequest(Schema):
    domain: CustomDomain


class CreateBackupRequest(Schema):
    environment_id: Identifier
    backup_type: BackupType = BackupType.FULL
    description: Description = ""


class MultipartUrlRequest(Schema):
    """`environment_name` is part of the object key; when omitted it is resolved from the last usage reading."""

    environment_id: Identifier
    file_size: ByteCount
    environment_name: TextLine = ""


class CompleteMultipartRequest(Schema):
    environment_id: Identifier
    object_key: Opaque
    upload_id: Opaque
    parts: list[UploadedPart]
    file_size: ByteCount
    description: Description = ""
    backup_id: OptionalIdentifier = ""
    destination: TextLine = ""


class RestoreBackupRequest(Schema):
    environment_id: Identifier
    origin: BackupOrigin = BackupOrigin.ANY


class RollbackRequest(Schema):
    environment_id: Identifier
    revision: Annotated[int, Field(ge=0)]


class JobDispatched(Response):
    job_id: uuid.UUID
    nats_ws_url: str
    nats_creds: str | None = None
    environment_id: uuid.UUID | None = None


class CustomDomainResponse(Response):
    domain: str
    status: DomainState
    expected_target: str = ""
    verification_error: str | None = None
    created_at: datetime | None = None
    verified_at: datetime | None = None
    last_checked_at: datetime | None = None


class EnvironmentConfigResponse(Response):
    primary_domain: str = ""
    custom_domain: CustomDomainResponse | None = None
    base_workers: int = 0
    extra_workers: int = 0
    timezone: str = ""
    language: str = ""
    admin_email: str = ""
    auto_backup_enabled: bool = True


class EnvironmentLoadResponse(Response):
    """What the environment's container consumes and how it is doing, as its server last said.
    `restarts` counts the restarts in the last hour, Docker's and the agent's; `requests`,
    `server_errors` and `p95_ms` are what the proxy served it over the last hour."""

    container_status: str
    health: str = ""
    memory_bytes: int = 0
    memory_limit_bytes: int = 0
    cpu_percent: float = 0.0
    restarts: int = 0
    oom_killed: bool = False
    requests: int = 0
    server_errors: int = 0
    p95_ms: int = 0
    measured_at: datetime


class EnvironmentResponse(Response):
    """`temporary_until` is when a temporary copy deletes itself; null for any other environment.
    `load` is null until its server reports it."""

    id: uuid.UUID
    name: str
    project_id: uuid.UUID | None = None
    mode: EnvironmentMode
    branch: str | None = None
    commit: str | None = None
    runtime_state: EnvironmentState
    lifecycle_state: LifecycleState = LifecycleState.ACTIVE
    odoo_version: str = ""
    has_repository: bool = False
    config: EnvironmentConfigResponse
    created_at: datetime | None = None
    updated_at: datetime | None = None
    temporary_until: datetime | None = None
    load: EnvironmentLoadResponse | None = None

    @classmethod
    def of(cls, listed: ListedEnvironment) -> EnvironmentResponse:
        return cls.model_validate(listed)


class EnvironmentListResponse(Response):
    """`stale` when the server did not answer and these are the last known, as of `refreshed_at`;
    `agent_online` says whether the server is still heard from."""

    environments: list[EnvironmentResponse]
    stale: bool = False
    refreshed_at: datetime | None = None
    agent_online: bool = True


class LogsResponse(Response):
    logs: str
    lines: int


class CustomDomainReply(Response):
    """`verified`, after a check, says the environment has a custom domain to check."""

    custom_domain: CustomDomainResponse | None = None
    verified: bool = False


class DomainRemovedResponse(Response):
    removed: bool


class RepoCommitResponse(Response):
    sha: str
    message: str
    author_name: str
    author_login: str = ""
    avatar_url: str = ""
    url: str = ""
    committed_at: str = ""


class DeploymentResponse(Response):
    """`commit` is the commit it took, as the repository described it when first seen; null when that
    was never known."""

    id: uuid.UUID
    environment_id: uuid.UUID | None = None
    revision: int
    triggered_by: str = ""
    commit_before: str | None = None
    commit_after: str | None = None
    branch: str | None = None
    backup_id: uuid.UUID | None = None
    status: DeploymentState
    created_at: str = ""
    commit: RepoCommitResponse | None = None


class DeploymentListResponse(Response):
    """`unavailable` when the server did not answer: the list is empty rather than known to be."""

    deployments: list[DeploymentResponse]
    unavailable: bool = False


class CommitsBetweenResponse(Response):
    """Oldest first; `known` is false when the range can no longer be resolved."""

    known: bool
    commits: list[RepoCommitResponse]


class BackupCopyResponse(Response):
    """One copy of a backup kept off its server; a vault copy says until when it is locked and when
    it goes."""

    place: BackupPlace
    area: str
    stored_at: datetime
    locked_until: datetime | None = None
    expires_on: datetime | None = None


class RestoreCheckResponse(Response):
    """`reason` says why it did not prove the backup; empty when it did."""

    checked_at: datetime
    ok: bool
    skipped: str
    tables: int
    users: int
    reason: CheckReason = CheckReason.NONE


class BackupResponse(Response):
    """`kept_as` names why the retention keeps it and `on_server` whether its file is on the server;
    an agent too old to say leaves them empty and null."""

    id: uuid.UUID
    environment_id: uuid.UUID | None = None
    environment_name: str = ""
    project_name: str = ""
    backup_type: BackupType
    storage_type: StorageType
    filename: str = ""
    size_bytes: int = 0
    description: str = ""
    status: BackupState
    source: BackupSource
    created_at: str = ""
    sha256: str = ""
    kept_as: list[str] = Field(default_factory=list)
    on_server: bool | None = None
    copies: list[BackupCopyResponse] = Field(default_factory=list)


class BackupPageResponse(Response):
    """Newest first. `origins` says whether this server restores from a chosen location; otherwise it uses
    the fastest. `unavailable` when the server did not answer: the page is empty rather than known to be.
    `next_before` is the `before` of the next, older page; null on the last one."""

    items: list[BackupResponse]
    next_before: str | None = None
    last_check: RestoreCheckResponse | None = None
    origins: bool = False
    unavailable: bool = False


class BackupDownloadResponse(Response):
    """A link, or word that the server is putting the archive together in `job_id`, to follow over NATS."""

    download_url: str = ""
    preparing: bool = False
    job_id: uuid.UUID | None = None
    nats_ws_url: str = ""
    nats_creds: str | None = None


class MultipartUploadResponse(Response):
    backup_id: uuid.UUID
    object_key: str
    upload_id: str
    part_urls: list[str]
    part_size: int
    destination: str


class ProjectSummaryResponse(Response):
    """A project's production and its last deployment, as its server last answered; both null when it
    has none or did not answer."""

    project_id: uuid.UUID
    environment: EnvironmentResponse | None = None
    deployment: DeploymentResponse | None = None
