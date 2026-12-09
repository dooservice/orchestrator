"""Any module may import this file: it imports nothing of the platform."""

from __future__ import annotations

import uuid

import msgspec


class OrgDeleted(msgspec.Struct, frozen=True):
    org_id: uuid.UUID


class MembersChanged(msgspec.Struct, frozen=True):
    """Somebody joined, or the organization's invitations changed."""

    org_id: uuid.UUID
