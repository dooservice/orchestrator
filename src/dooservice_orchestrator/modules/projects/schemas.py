from __future__ import annotations

from datetime import datetime
import uuid

from dooservice_kernel.http import Schema
from dooservice_kernel.validated import (
    BranchName,
    LanguageTag,
    OptionalEmailAddress,
    Password,
    ProviderCode,
    TextLine,
    TimeZoneName,
)
from pydantic import Field

from dooservice_orchestrator.modules.access.domain import Permission, ProjectRole
from dooservice_orchestrator.modules.projects.names import ProjectName

from .domain import ProjectAgent


class CreateProjectRequest(Schema):
    """`name` becomes the production hostname label and the agent's folder and container
    names. Validated here because the panel is not the only caller."""

    agent_pk: uuid.UUID
    name: ProjectName
    org_id: uuid.UUID | None = None
    has_repository: bool = False
    odoo_version: ProviderCode
    timezone: TimeZoneName = "UTC"
    language: LanguageTag = "en_US"
    admin_email: OptionalEmailAddress = ""
    admin_password: Password
    repo_full_name: TextLine | None = None
    repo_id: int = 0
    default_branch: BranchName = "main"
    production_workers: int = Field(default=1, ge=1, le=16)


class NameAvailabilityResponse(Schema):
    available: bool


class ProjectResponse(Schema):
    """`hold_stage` is the stage at which the project is held, or empty. Unrelated to
    `locked`, which is set by hand."""

    id: uuid.UUID
    name: str
    odoo_version: str
    region: str
    agent_pk: uuid.UUID
    org_id: uuid.UUID | None
    has_repository: bool
    repo_full_name: str | None
    locked: bool
    role: ProjectRole
    permissions: list[str]
    created_at: datetime
    hold_stage: str | None = None

    @classmethod
    def from_mapping(
        cls,
        mapping: ProjectAgent,
        role: ProjectRole,
        permissions: frozenset[Permission],
        hold_stage: str | None = None,
    ) -> ProjectResponse:
        return cls(
            id=mapping.project_id,
            name=mapping.project_name,
            odoo_version=mapping.odoo_version,
            region=mapping.region,
            agent_pk=mapping.agent_id,
            org_id=mapping.org_id,
            has_repository=mapping.has_repository,
            repo_full_name=mapping.repo_full_name,
            locked=mapping.locked,
            role=role,
            permissions=sorted(str(permission) for permission in permissions),
            created_at=mapping.created_at,
            hold_stage=hold_stage,
        )


class CreateProjectResponse(Schema):
    project_id: uuid.UUID
    environment_id: uuid.UUID
    env_job_id: uuid.UUID
    agent_pk: uuid.UUID
    agent_ownership: str
    nats_ws_url: str
    nats_creds: str | None = None
    public_key: str | None = None


class LockResponse(Schema):
    locked: bool


class StatusReply(Schema):
    ok: bool = True
