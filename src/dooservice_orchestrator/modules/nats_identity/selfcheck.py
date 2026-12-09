"""Checks at boot that the orchestrator's own credentials grant what its listeners subscribe to.

The credentials file is written by a bootstrap script, apart from the code, and a refused
subscription only reaches the NATS client's error handler; so a gap is logged by name.
"""

from __future__ import annotations

import logging
from pathlib import Path

from dooservice_transport.credentials import CredentialsFile

from . import profiles
from .constants import REISSUE_HINT

log = logging.getLogger(__name__)


class CredentialGrants:
    @staticmethod
    def subscribed(creds: str) -> set[str]:
        jwt = CredentialsFile.read_jwt(creds)
        return CredentialsFile.grants(jwt)[1] if jwt else set()

    @staticmethod
    def published(creds: str) -> set[str]:
        jwt = CredentialsFile.read_jwt(creds)
        return CredentialsFile.grants(jwt)[0] if jwt else set()

    @classmethod
    def missing(cls, creds: str) -> list[str]:
        return sorted(set(profiles.NatsProfiles.orchestrator()["sub"]["allow"]) - cls.subscribed(creds))

    @classmethod
    def unpublishable(cls, creds: str) -> list[str]:
        return sorted(set(profiles.NatsProfiles.orchestrator()["pub"]["allow"]) - cls.published(creds))


class IdentitySelfCheck:
    """Never refuses to start: most of the platform works without one subscription."""

    def __init__(self, creds_path: str) -> None:
        self.creds_path = creds_path

    async def start(self) -> None:
        if not self.creds_path:
            return
        try:
            creds = Path(self.creds_path).read_text()
        except OSError:
            log.warning("could not read %s to check what it grants", self.creds_path)
            return
        missing = CredentialGrants.missing(creds)
        if missing:
            log.error(
                "this orchestrator's NATS identity does not grant %s — those subscriptions will be "
                "refused and whatever depends on them stays silent; %s",
                ", ".join(missing),
                REISSUE_HINT,
            )
        unpublishable = CredentialGrants.unpublishable(creds)
        if unpublishable:
            log.error(
                "this orchestrator's NATS identity cannot publish to %s — whatever is sent there is dropped; %s",
                ", ".join(unpublishable),
                REISSUE_HINT,
            )

    async def stop(self) -> None:
        return
