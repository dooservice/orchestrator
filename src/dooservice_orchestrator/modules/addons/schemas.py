from __future__ import annotations

from datetime import datetime
import uuid

from pydantic import Field
from spica.http.responses import Schema

from dooservice_orchestrator.fields.validated import BranchName

from .domain import SubmoduleView


class AddSubmoduleRequest(Schema):
    """An empty `path` means `owner/name`, so `OCA/web` and `acme/web` never collide."""

    repo_url: str = Field(min_length=4, max_length=512)
    branch: BranchName
    path: str = Field(default="", max_length=255)


class BranchesRequest(Schema):
    repo_url: str = Field(min_length=4, max_length=512)


class KeysResyncedResponse(Schema):
    """`failed` lists keys GitHub refused, left to be pasted by hand; `pruned` counts orphan keys
    of ours removed.
    """

    checked: int
    renewed: list[str]
    failed: list[str]
    pruned: int


class BranchesResponse(Schema):
    """Empty `branches` with a `public_key` when that key has to be pasted first. When the
    repository cannot be read, `detail` is what the server said and `failure_code`, empty from
    older agents, names why for the panel."""

    branches: list[str]
    head: str
    public_key: str = ""
    key_title: str = ""
    key_installed: bool = False
    detail: str = ""
    failure_code: str = ""


class SyncRequest(Schema):
    """An empty `repo_url` synchronizes every submodule."""

    repo_url: str = Field(default="", max_length=512)


class JobStarted(Schema):
    job_id: str


class SubmoduleResponse(Schema):
    """`private` is None until GitHub has been asked; `public_key` comes only for a private
    repository read with its own key, so it can be pasted when it could not be installed.
    """

    id: uuid.UUID
    name: str
    repo_url: str
    path: str
    branch: str
    commit: str
    state: str
    private: bool | None
    read_with: str
    public_key: str
    key_title: str
    key_installed: bool
    on_github: str
    synced_at: datetime | None

    @classmethod
    def of(cls, view: SubmoduleView) -> SubmoduleResponse:
        submodule = view.submodule
        return cls(
            id=submodule.id,
            name=submodule.name,
            repo_url=submodule.repo.ssh if submodule.repo else "",
            path=submodule.path,
            branch=submodule.branch,
            commit=submodule.commit,
            state=str(submodule.state),
            private=view.private,
            read_with=str(view.read_with),
            public_key=view.public_key,
            key_title=view.key_title,
            key_installed=view.key_installed,
            on_github=str(view.on_github),
            synced_at=submodule.synced_at,
        )


class CandidateResponse(Schema):
    full_name: str
    private: bool
    fork: bool
    description: str


class SubmoduleChangeResponse(Schema):
    submodule_id: uuid.UUID
    name: str
    path: str
    branch: str
    pinned: str
    tip: str


class UpdatePlanResponse(Schema):
    head: str
    changes: list[SubmoduleChangeResponse]
    behind: bool


class UpdateStartedResponse(Schema):
    """`job_id` is empty when everything was already up to date."""

    job_id: str
    commit: str
    changes: list[SubmoduleChangeResponse]


class ActivityResponse(Schema):
    job_id: str | None
    kind: str = ""
    started_at: datetime | None = None
