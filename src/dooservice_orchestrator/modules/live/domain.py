from __future__ import annotations

from enum import StrEnum


class NoticeKind(StrEnum):
    """The last tokens of a notice's subject; the panel refetches what each one names."""

    JOB_UPDATED = "job.updated"
    AGENT_UPDATED = "agent.updated"
    ENVIRONMENT_UPDATED = "environment.updated"
    ALERT_CREATED = "alert.created"
    ALERT_RESOLVED = "alert.resolved"
    MEMBERS_UPDATED = "members.updated"
