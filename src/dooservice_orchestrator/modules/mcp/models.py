from __future__ import annotations

import uuid

from tortoise import fields
from tortoise.indexes import Index
from tortoise.models import Model


class McpClientModel(Model):
    """An agent's client, as it registered itself (RFC 7591)."""

    client_id = fields.CharField(max_length=64, primary_key=True)
    name = fields.CharField(max_length=200)
    information = fields.JSONField()
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta(Model.Meta):
        table = "mcp_clients"


class McpRequestModel(Model):
    """An authorization waiting for the person on the panel's consent page."""

    id_hash = fields.CharField(max_length=64, primary_key=True)
    client_id = fields.CharField(max_length=64)
    parameters = fields.JSONField()
    expires_at = fields.DatetimeField(db_index=True)

    class Meta(Model.Meta):
        table = "mcp_requests"


class McpGrantModel(Model):
    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    client_id = fields.CharField(max_length=64)
    user_id = fields.UUIDField(db_index=True)
    org_id = fields.UUIDField(db_index=True)
    project_ids = fields.JSONField()
    level = fields.CharField(max_length=16)
    created_at = fields.DatetimeField(auto_now_add=True)
    last_used_at = fields.DatetimeField(null=True)
    revoked_at = fields.DatetimeField(null=True)

    class Meta(Model.Meta):
        table = "mcp_grants"


class McpSecretModel(Model):
    """An authorization code, access token or refresh token of a grant, kept by its hash only."""

    hash = fields.CharField(max_length=64, primary_key=True)
    kind = fields.CharField(max_length=16)
    grant_id = fields.UUIDField()
    expires_at = fields.DatetimeField(db_index=True)
    details = fields.JSONField(default=dict)

    class Meta(Model.Meta):
        table = "mcp_secrets"
        indexes = (Index(fields=("grant_id", "kind")),)


class McpOrgPolicyModel(Model):
    """Whether an organization lets agents in at all; one without a row does."""

    org_id = fields.UUIDField(primary_key=True)
    enabled = fields.BooleanField(default=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta(Model.Meta):
        table = "mcp_org_policies"


class McpJobModel(Model):
    """A job an agent sent through a grant: it counts against its organization's jobs at once,
    and a clone names the environment that agent may delete again."""

    job_id = fields.UUIDField(primary_key=True)
    grant_id = fields.UUIDField()
    org_id = fields.UUIDField()
    kind = fields.CharField(max_length=100)
    environment_id = fields.CharField(max_length=64, default="")
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta(Model.Meta):
        table = "mcp_jobs"
        indexes = (Index(fields=("org_id", "created_at")), Index(fields=("grant_id", "kind")))


class McpProposalModel(Model):
    """An action on production an agent asked for, until a person approves or rejects it or it expires."""

    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    grant_id = fields.UUIDField()
    client_name = fields.CharField(max_length=200)
    requested_by = fields.UUIDField()
    org_id = fields.UUIDField()
    project_id = fields.UUIDField()
    environment_id = fields.CharField(max_length=64)
    action = fields.CharField(max_length=16)
    reason = fields.TextField()
    backup_id = fields.CharField(max_length=64, default="")
    revision = fields.IntField(null=True)
    workers = fields.IntField(null=True)
    state = fields.CharField(max_length=16)
    created_at = fields.DatetimeField(auto_now_add=True)
    expires_at = fields.DatetimeField()
    decided_by = fields.UUIDField(null=True)
    decided_at = fields.DatetimeField(null=True)
    job_id = fields.UUIDField(null=True)

    class Meta(Model.Meta):
        table = "mcp_proposals"
        indexes = (Index(fields=("project_id", "state")), Index(fields=("state", "expires_at")))


class McpWorkspaceModel(Model):
    """A workspace an agent opened on a server, apart from every environment, until it closes
    it or the week it is kept runs out."""

    id = fields.UUIDField(primary_key=True)
    grant_id = fields.UUIDField(db_index=True)
    project_id = fields.UUIDField()
    environment_id = fields.CharField(max_length=64)
    branch = fields.CharField(max_length=255)
    created_at = fields.DatetimeField(auto_now_add=True)
    closed_at = fields.DatetimeField(null=True)

    class Meta(Model.Meta):
        table = "mcp_workspaces"


class OdooAuthorizationModel(Model):
    """A person's Odoo user in one environment, as they authorized it in that Odoo.

    Pending until Odoo reports who accepted `request`; then it names the user until it expires.
    """

    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    request = fields.CharField(max_length=64, unique=True)
    user_id = fields.UUIDField()
    project_id = fields.UUIDField()
    environment_id = fields.CharField(max_length=64, db_index=True)
    client_name = fields.CharField(max_length=200, default="")
    odoo_uid = fields.IntField(null=True)
    odoo_login = fields.CharField(max_length=255, default="")
    odoo_name = fields.CharField(max_length=255, default="")
    created_at = fields.DatetimeField(auto_now_add=True)
    expires_at = fields.DatetimeField(db_index=True)

    class Meta(Model.Meta):
        table = "odoo_authorizations"
        indexes = (Index(fields=("user_id", "environment_id")),)
