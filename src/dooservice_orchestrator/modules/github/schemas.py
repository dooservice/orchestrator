from __future__ import annotations

from datetime import datetime

from pydantic import Field
from spica.fields.validated import Description
from spica.http.responses import Schema

from dooservice_orchestrator.fields.validated import ProviderCode


class GitHubConnectionResponse(Schema):
    connected: bool
    login: str | None = None
    avatar_url: str | None = None
    scopes: list[str] = Field(default_factory=list)


class OwnerResponse(Schema):
    login: str
    type: str
    avatar_url: str


class RepoResponse(Schema):
    id: int
    full_name: str
    name: str
    private: bool
    html_url: str
    default_branch: str


class CreateRepoRequest(Schema):
    name: ProviderCode
    owner: ProviderCode | None = None
    private: bool = True
    description: Description = ""


class CreatedRepoResponse(Schema):
    id: int
    full_name: str
    clone_url: str
    ssh_url: str
    html_url: str
    default_branch: str


class DeployKeyResponse(Schema):
    public_key: str | None
    exists: bool
    installed: bool = False
    checked_at: datetime | None = None


class WebhookReply(Schema):
    ok: bool = True
    ignored: bool = False
    dispatched: list[dict] = Field(default_factory=list)


class StatusReply(Schema):
    ok: bool = True
