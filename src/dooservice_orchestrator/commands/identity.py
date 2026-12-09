"""People's accounts, for what only an operator may do."""

from __future__ import annotations

import logging

from dooservice_orchestrator.application import OrchestratorSettings
from dooservice_orchestrator.database.engine import OrchestratorDatabase
from dooservice_orchestrator.modules.identity.repository import MfaRepository, SessionRepository, UserRepository

log = logging.getLogger(__name__)


class IdentityCommands:
    async def mfa_reset(self, email: str) -> None:
        """Take away somebody's authenticator and recovery codes, and close their sessions.

        For a person who lost both their phone and their codes, once who they are has been
        checked some other way. Their next sign-in asks them to set up an authenticator again.

        Args:
            email: the account's email address.
        """
        config = OrchestratorSettings.load()
        engine = OrchestratorDatabase.engine(config.database.url)
        await engine.init()
        try:
            user = await UserRepository().find_by_email(email.strip().lower())
            if user is None:
                raise SystemExit(f"No account with the email {email}.")
            await MfaRepository().delete_for_user(user.id)
            closed = await SessionRepository().delete_for_user(user.id)
        finally:
            await engine.close()
        print(f"{user.email}: two-factor authentication reset, {closed} sessions closed.")
