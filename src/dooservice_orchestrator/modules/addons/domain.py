"""How each repository a project reads is read, decided from what GitHub says about it:

* public: with the project's key, over SSH;
* private, administered by the connected account: with its own deploy key, generated on the
  server and installed;
* private, only collaborated on: with the account's token, since only its administrator could
  install a key there.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
import uuid

from dooservice_git import Repo
import msgspec

SubmoduleId = uuid.UUID


class SubmoduleState(StrEnum):
    LOADED = "loaded"
    MISSING = "missing"


class OnGitHub(StrEnum):
    DECLARED = "declared"
    REMOVED = "removed"
    ADDED = "added"


class ReadWith(StrEnum):
    PROJECT_KEY = "project_key"
    DEPLOY_KEY = "deploy_key"
    TOKEN = "token"


class ProjectRepo(msgspec.Struct):
    """`private` is None until GitHub has been asked. `admin` means the repository is read with its
    own key: the account administers it, or GitHub hides it from the account and the token could
    not clone it either.
    """

    project_id: uuid.UUID
    repo: Repo | None
    private: bool | None = None
    admin: bool = False
    checked_at: datetime | None = None
    public_key: str = ""
    deploy_key_id: int = 0
    authorized_at: datetime | None = None

    @property
    def read_with(self) -> ReadWith:
        if not self.private:
            return ReadWith.PROJECT_KEY
        return ReadWith.DEPLOY_KEY if self.admin else ReadWith.TOKEN


class Submodule(msgspec.Struct):
    id: SubmoduleId
    project_id: uuid.UUID
    environment_id: str
    repo: Repo | None
    path: str
    branch: str
    commit: str
    state: SubmoduleState
    synced_at: datetime | None

    @property
    def name(self) -> str:
        return self.repo.path if self.repo else self.path


class SubmoduleView(msgspec.Struct):
    submodule: Submodule
    private: bool | None
    read_with: ReadWith
    public_key: str = ""
    key_title: str = ""
    key_installed: bool = False
    on_github: OnGitHub = OnGitHub.DECLARED


class Branches(msgspec.Struct):
    """`public_key` comes whenever the repository is read with its own key; one not installed is
    installed from the screen or pasted by hand.
    """

    branches: list[str] = msgspec.field(default_factory=list)
    head: str = ""
    public_key: str = ""
    key_title: str = ""
    key_installed: bool = False
    detail: str = ""
    failure_code: str = ""


class SubmoduleChange(msgspec.Struct):
    submodule_id: SubmoduleId
    name: str
    path: str
    branch: str
    pinned: str
    tip: str


class UpdatePlan(msgspec.Struct):
    """`behind` is true when the environment lags its branch even if no submodule moves."""

    head: str
    changes: list[SubmoduleChange]
    behind: bool


class UpdateStarted(msgspec.Struct):
    job_id: str
    commit: str
    changes: list[SubmoduleChange]
