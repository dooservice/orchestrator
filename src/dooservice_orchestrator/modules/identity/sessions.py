from __future__ import annotations

from datetime import UTC, datetime, timedelta
import logging
import time

from dooservice_kernel.config import SessionConfig
from dooservice_kernel.security import CookieSigner
from fastapi import Request, Response

from .constants import (
    LAST_SEEN_RESOLUTION_SECONDS,
    MFA_UNLOCK_SECONDS,
    SECURE_SESSION_COOKIE_NAME,
    SESSION_COOKIE_NAME,
    SESSION_USER_AGENT_MAX,
)
from .domain import SecondFactorState, Session, UserId
from .errors import (
    AuthenticationRequiredError,
    MfaChallengePendingError,
    MfaEnrollmentRequiredError,
    MfaUnlockRequiredError,
    SessionExpiredError,
)
from .repository import MfaRepository, SessionRepository, UserRepository

log = logging.getLogger(__name__)


class SessionService:
    """Server-side session rows referenced by a signed cookie, so logout and account deletion
    revoke access at once.

    Two-factor authentication is mandatory: every sign-in opens a session that reaches
    nothing until a code passes, and somebody without an authenticator may only set one up.
    """

    def __init__(
        self,
        config: SessionConfig,
        signer: CookieSigner,
        sessions: SessionRepository,
        users: UserRepository | None = None,
        factors: MfaRepository | None = None,
    ) -> None:
        self.config = config
        self.signer = signer
        self.sessions = sessions
        self.users = users or UserRepository()
        self.factors = factors or MfaRepository()
        self._seen: dict[UserId, float] = {}

    @property
    def cookie_name(self) -> str:
        return SECURE_SESSION_COOKIE_NAME if self.config.cookie_secure else SESSION_COOKIE_NAME

    def read_token(self, request: Request) -> str | None:
        raw_cookie = request.cookies.get(self.cookie_name)
        if not raw_cookie:
            return None
        return self.signer.unsign(raw_cookie, max_age_seconds=self.config.ttl_seconds)

    async def open_session(self, request: Request) -> Session:
        """The session the cookie names, signed in or still waiting for its second factor."""
        token = self.read_token(request)
        if token is None:
            raise AuthenticationRequiredError()
        session = await self.sessions.find_valid(token)
        if session is None:
            raise SessionExpiredError()
        await self.record_seen(session.user_id)
        return session

    async def state_of(self, session: Session) -> SecondFactorState:
        if session.second_factor_done:
            return SecondFactorState.DONE
        if await self.factors.is_enabled(session.user_id):
            return SecondFactorState.PENDING
        return SecondFactorState.ENROLLMENT_REQUIRED

    async def signed_in_session(self, request: Request) -> Session:
        """A session past its second factor; every route but a handful asks for one."""
        session = await self.open_session(request)
        match await self.state_of(session):
            case SecondFactorState.PENDING:
                raise MfaChallengePendingError()
            case SecondFactorState.ENROLLMENT_REQUIRED:
                raise MfaEnrollmentRequiredError()
            case SecondFactorState.DONE:
                return session

    async def authenticate(self, request: Request) -> UserId:
        return (await self.signed_in_session(request)).user_id

    async def enrolling_session(self, request: Request) -> Session:
        """Signed in, or signed in by somebody who still has to set up an authenticator.
        One with an authenticator that has not typed its code yet is refused."""
        session = await self.open_session(request)
        if await self.state_of(session) is SecondFactorState.PENDING:
            raise MfaChallengePendingError()
        return session

    @staticmethod
    def require_unlocked(session: Session) -> None:
        if not session.unlocked(datetime.now(UTC)):
            raise MfaUnlockRequiredError()

    async def unlock(self, session: Session) -> datetime:
        """For a few minutes after a code, this session may take sensitive actions."""
        until = datetime.now(UTC) + timedelta(seconds=MFA_UNLOCK_SECONDS)
        await self.sessions.set_unlocked_until(session.id, until)
        return until

    async def record_seen(self, user_id: UserId) -> None:
        """Record activity at most once per `LAST_SEEN_RESOLUTION_SECONDS`.

        Failures are logged and swallowed: a statistic must never fail a request.
        """
        now = time.monotonic()
        seen = self._seen.get(user_id)
        if seen is not None and now - seen < LAST_SEEN_RESOLUTION_SECONDS:
            return
        self._seen[user_id] = now

        try:
            await self.users.touch(user_id, datetime.now(UTC) - timedelta(seconds=LAST_SEEN_RESOLUTION_SECONDS))
        except Exception:
            log.exception("could not record last seen for %s", user_id)

    async def start(self, request: Request, response: Response, user_id: UserId) -> SecondFactorState:
        """Open a session for somebody who just proved who they are, replacing the one the
        request came with. It waits for a code, or for an authenticator to be set up."""
        await self.end_current(request)
        session, token = await self.open(request, user_id, second_factor_done=False)
        self.set_cookie(response, token)
        return await self.state_of(session)

    async def complete(self, request: Request, response: Response, pending: Session) -> None:
        """The same person, now fully signed in, under a new token."""
        await self.sessions.delete_by_id(pending.id)
        _, token = await self.open(request, pending.user_id, second_factor_done=True)
        self.set_cookie(response, token)

    async def open(self, request: Request, user_id: UserId, second_factor_done: bool) -> tuple[Session, str]:
        user_agent = request.headers.get("user-agent", "")[:SESSION_USER_AGENT_MAX] or None
        return await self.sessions.create(user_id, self.config.ttl_seconds, user_agent, second_factor_done)

    def set_cookie(self, response: Response, token: str) -> None:
        response.set_cookie(
            key=self.cookie_name,
            value=self.signer.sign(token),
            path="/",
            httponly=True,
            samesite=self.config.cookie_samesite,
            secure=self.config.cookie_secure,
            max_age=self.config.ttl_seconds,
        )

    async def end_current(self, request: Request) -> None:
        token = self.read_token(request)
        if token is not None:
            await self.sessions.delete(token)

    async def end(self, request: Request, response: Response) -> None:
        await self.end_current(request)
        self.clear_cookie(response)

    def clear_cookie(self, response: Response) -> None:
        response.delete_cookie(key=self.cookie_name, path="/", httponly=True, secure=self.config.cookie_secure)
