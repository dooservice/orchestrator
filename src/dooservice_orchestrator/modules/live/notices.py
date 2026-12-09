from __future__ import annotations

import logging
import uuid

import msgspec

from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.nats_identity.constants import NOTICE_SUBJECT

from .domain import NoticeKind

log = logging.getLogger(__name__)


class LiveNotices:
    """Ids and states only, never a secret or a name: the panel asks the API for the rest,
    which checks the reader's permissions as always. A notice lost is caught by the panel's
    slow polling, so a failure is logged and never raised."""

    def __init__(self, transport: JobTransport) -> None:
        self.transport = transport

    async def send(self, org_id: uuid.UUID, kind: NoticeKind, body: dict[str, object]) -> None:
        subject = NOTICE_SUBJECT.format(org_id=org_id, kind=kind)
        try:
            await self.transport.announce(subject, msgspec.json.encode(body))
        except Exception:
            log.warning("could not send the notice %s", subject, exc_info=True)
