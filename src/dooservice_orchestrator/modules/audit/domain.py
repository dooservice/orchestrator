from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
import uuid

import msgspec

AuditValue = str | int | bool | None


class AuditAction(StrEnum):
    """What the trail records; the panel words each one, so a new action needs its text.

    A module installed apart brings its own `StrEnum` of actions; the trail keeps any of them as text.
    """

    MEMBER_ADDED = "member.added"
    MEMBER_ROLE_CHANGED = "member.role_changed"
    MEMBER_ACCESS_CHANGED = "member.access_changed"
    MEMBER_REMOVED = "member.removed"
    INVITATION_SENT = "invitation.sent"
    INVITATION_REVOKED = "invitation.revoked"
    INVITATION_ACCEPTED = "invitation.accepted"
    ORG_DELETED = "org.deleted"
    PROJECT_CREATED = "project.created"
    PROJECT_DELETED = "project.deleted"
    PROJECT_LOCKED = "project.locked"
    PROJECT_UNLOCKED = "project.unlocked"
    ENVIRONMENT_CLONED = "environment.cloned"
    ENVIRONMENT_DELETED = "environment.deleted"
    ENVIRONMENT_RESTORED = "environment.restored"
    DEPLOYMENT_ROLLED_BACK = "deployment.rolled_back"
    BACKUP_DOWNLOAD_ISSUED = "backup.download_issued"
    BACKUP_UPLOADED = "backup.uploaded"
    BACKUP_STORAGE_SAVED = "backup_storage.saved"
    BACKUP_STORAGE_REMOVED = "backup_storage.removed"
    CONNECT_SIGNED_IN = "connect.signed_in"
    CONSOLE_PRODUCTION_OPENED = "console.production_opened"
    CONSOLE_POLICY_CHANGED = "console.policy_changed"
    GITHUB_ACCOUNT_LINKED = "github.account_linked"
    GITHUB_ACCOUNT_UNLINKED = "github.account_unlinked"
    GITHUB_REPOSITORY_LINKED = "github.repository_linked"
    SERVER_ENROLLED = "server.enrolled"
    SERVER_REMOVED = "server.removed"
    MCP_CONNECTED = "mcp.connected"
    MCP_DISCONNECTED = "mcp.disconnected"
    MCP_POLICY_CHANGED = "mcp.policy_changed"
    MCP_TOOL_CALLED = "mcp.tool_called"
    MCP_PROPOSED = "mcp.proposed"
    MCP_PROPOSAL_APPROVED = "mcp.proposal_approved"
    MCP_PROPOSAL_REJECTED = "mcp.proposal_rejected"


class ActorKind(StrEnum):
    USER = "user"
    AGENT = "agent"
    OPERATOR = "operator"
    SYSTEM = "system"


class SubjectKind(StrEnum):
    ORG = "org"
    MEMBER = "member"
    INVITATION = "invitation"
    PROJECT = "project"
    ENVIRONMENT = "environment"
    BACKUP = "backup"
    GITHUB_ACCOUNT = "github_account"
    REPOSITORY = "repository"
    SERVER = "server"
    AI_CONNECTION = "ai_connection"


class Actor(msgspec.Struct, frozen=True):
    """Who did it. A person is kept by id, and their email is copied when the entry is
    written, so the entry still names them after the account is gone."""

    kind: ActorKind
    id: str = ""

    @classmethod
    def user(cls, user_id: uuid.UUID) -> Actor:
        return cls(ActorKind.USER, str(user_id))

    @classmethod
    def agent(cls, agent_id: str) -> Actor:
        return cls(ActorKind.AGENT, agent_id)

    @classmethod
    def operator(cls) -> Actor:
        return cls(ActorKind.OPERATOR)

    @classmethod
    def system(cls) -> Actor:
        return cls(ActorKind.SYSTEM)


class Subject(msgspec.Struct, frozen=True):
    """What it was done to: a kind and that thing's own id, never a person's details. Other
    modules bring their own kinds as a `StrEnum`."""

    kind: StrEnum
    id: str = ""


class AuditScope(msgspec.Struct, frozen=True):
    """Whose trail shows the entry: an organization, and within it a project."""

    org_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None


class AuditEntry(msgspec.Struct, kw_only=True, frozen=True):
    """One link of the chain. `hash` covers every other field, `prev_hash` included, so
    changing, removing or reordering any entry breaks every link after it.

    Kinds and actions are kept as the text written, so an action retired from the code
    still reads back and still hashes the same."""

    sequence: int
    created_at: datetime
    actor_kind: str
    actor_id: str
    actor_email: str
    action: str
    org_id: uuid.UUID | None
    project_id: uuid.UUID | None
    subject_kind: str
    subject_id: str
    data: dict[str, AuditValue]
    prev_hash: str
    hash: str

    @staticmethod
    def instant(value: datetime) -> str:
        """The moment as the hash covers it: UTC, to the second, whatever the database gives back."""
        moment = value if value.tzinfo else value.replace(tzinfo=UTC)
        return moment.astimezone(UTC).replace(microsecond=0).isoformat()


class AuditAnchor(msgspec.Struct, kw_only=True, frozen=True):
    """The head of the chain at an hour, written down outside the chain. A rewrite of the
    trail after that moment cannot give the same hash at that sequence."""

    sequence: int
    head_hash: str
    anchored_at: datetime


class StoredAnchor(msgspec.Struct, kw_only=True, frozen=True):
    """An anchor and the buckets that took a copy of it; none means it stayed here."""

    anchor: AuditAnchor
    copies: list[str]


class ChainCheck(msgspec.Struct, kw_only=True, frozen=True):
    entries: int
    head_hash: str
    broken_at: int | None = None
    problem: str | None = None

    @property
    def intact(self) -> bool:
        return self.problem is None


class AnchorProblem(msgspec.Struct, frozen=True):
    """An anchor that does not hold: where it was found, the sequence it covers, what is wrong."""

    source: str
    sequence: int
    problem: str


class AuditVerification(msgspec.Struct, kw_only=True, frozen=True):
    chain: ChainCheck
    anchors_checked: int
    problems: list[AnchorProblem]

    @property
    def intact(self) -> bool:
        return self.chain.intact and not self.problems
