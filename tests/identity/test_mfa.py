"""Two-factor authentication is mandatory: a session reaches nothing until its code passes,
somebody without an authenticator may only set one up, and sensitive actions ask for a code
again. Failed attempts are kept in the database."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import time

from fastapi import FastAPI
from httpx import AsyncClient

from dooservice_orchestrator.modules.identity.constants import SESSION_IDLE_TIMEOUT_SECONDS
from dooservice_orchestrator.modules.identity.domain import User
from dooservice_orchestrator.modules.identity.models import AuthFailureModel, SessionModel
from dooservice_orchestrator.modules.identity.totp import Totp
from dooservice_orchestrator.testing.factories import Factory

PASSWORD = "s3cret!pw"


class Codes:
    @staticmethod
    def now(secret: str, ahead: int = 0) -> str:
        return Totp(secret).code_at(Totp.counter_at(time.time()) + ahead)


async def user_with_password(app: FastAPI, factory: Factory, email: str) -> User:
    return await factory.users.create(
        email=email, display_name="Ana", avatar_url=None, password_hash=app.state.password_hasher.hash(PASSWORD)
    )


async def login(client: AsyncClient, email: str) -> dict:
    response = await client.post("/api/v2/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200
    return response.json()


async def test_without_an_authenticator_only_enrollment_is_reachable(
    app: FastAPI, client: AsyncClient, factory: Factory
) -> None:
    user = await user_with_password(app, factory, "ana@example.com")
    assert (await login(client, user.email))["second_factor"] == "enrollment_required"

    restored = await client.get("/api/v2/auth/session")
    assert restored.json()["second_factor"] == "enrollment_required"
    assert (await client.get("/api/v2/users/me")).status_code == 200
    blocked = await client.get("/api/v2/orgs")
    assert blocked.status_code == 403
    assert blocked.json()["code"] == "mfa_enrollment_required"

    secret = (await client.post("/api/v2/auth/mfa/enroll")).json()["secret"]
    wrong = await client.post("/api/v2/auth/mfa/confirm", json={"code": "000000"})
    assert wrong.json()["code"] == "invalid_mfa_code"
    confirmed = await client.post("/api/v2/auth/mfa/confirm", json={"code": Codes.now(secret)})
    assert confirmed.status_code == 200
    assert len(set(confirmed.json()["recovery_codes"])) == 10

    assert (await client.get("/api/v2/auth/session")).json()["second_factor"] == "done"
    assert (await client.get("/api/v2/orgs")).status_code == 200


async def test_a_sign_in_waits_for_its_code(app: FastAPI, client: AsyncClient, factory: Factory) -> None:
    user = await user_with_password(app, factory, "ana@example.com")
    secret = await factory.enroll(user)
    assert (await login(client, user.email))["second_factor"] == "pending"

    pending = await client.get("/api/v2/users/me")
    assert pending.json()["code"] == "mfa_challenge_pending"
    assert (await client.post("/api/v2/auth/mfa/enroll")).json()["code"] == "mfa_challenge_pending"
    assert (await client.post("/api/v2/auth/mfa/verify", json={"code": "123456"})).status_code == 400

    code = Codes.now(secret)
    verified = await client.post("/api/v2/auth/mfa/verify", json={"code": code})
    assert verified.json()["second_factor"] == "done"
    assert (await client.get("/api/v2/orgs")).status_code == 200

    replayed = await client.post("/api/v2/auth/mfa/unlock", json={"code": code})
    assert replayed.json()["code"] == "invalid_mfa_code"


async def test_a_recovery_code_works_once(app: FastAPI, client: AsyncClient, factory: Factory) -> None:
    user = await user_with_password(app, factory, "ana@example.com")
    await login(client, user.email)
    secret = (await client.post("/api/v2/auth/mfa/enroll")).json()["secret"]
    codes = (await client.post("/api/v2/auth/mfa/confirm", json={"code": Codes.now(secret)})).json()["recovery_codes"]

    await login(client, user.email)
    assert (await client.post("/api/v2/auth/mfa/verify", json={"code": codes[0].upper()})).status_code == 200
    await login(client, user.email)
    assert (await client.post("/api/v2/auth/mfa/verify", json={"code": codes[0]})).status_code == 400


async def test_only_the_second_factor_itself_asks_for_a_code_again(client: AsyncClient, factory: Factory) -> None:
    owner = await factory.user("owner@example.com")
    secret = await factory.enroll(owner)
    await factory.sign_in(owner, unlocked=False)
    organization = await factory.org(owner)
    member = await factory.user("member@example.com")
    await factory.org_member(organization, member)

    assert (await client.delete(f"/api/v2/orgs/{organization.id}/members/{member.id}")).status_code == 200
    assert (await client.post("/api/v2/auth/mfa/recovery-codes")).json()["code"] == "mfa_unlock_required"

    assert (await client.post("/api/v2/auth/mfa/unlock", json={"code": Codes.now(secret)})).status_code == 200
    assert len((await client.post("/api/v2/auth/mfa/recovery-codes")).json()["recovery_codes"]) == 10


async def test_wrong_codes_are_counted_in_the_database(app: FastAPI, client: AsyncClient, factory: Factory) -> None:
    user = await user_with_password(app, factory, "ana@example.com")
    await factory.enroll(user)
    await login(client, user.email)
    for _ in range(10):
        assert (await client.post("/api/v2/auth/mfa/verify", json={"code": "000000"})).status_code == 400

    locked = await client.post("/api/v2/auth/mfa/verify", json={"code": "000000"})

    assert locked.status_code == 429
    assert await AuthFailureModel.filter(action="second_factor").count() == 10


async def test_sessions_are_listed_and_closed(client: AsyncClient, factory: Factory) -> None:
    user = await factory.signed_in_user("ana@example.com")
    other, _ = await factory.sessions.create(user.id, ttl_seconds=3600, second_factor_done=True)
    await factory.sessions.create(user.id, ttl_seconds=3600, second_factor_done=True)
    await factory.sign_in(user)

    listed = (await client.get("/api/v2/auth/sessions")).json()
    assert len(listed) == 4
    assert sum(entry["current"] for entry in listed) == 1

    assert (await client.delete(f"/api/v2/auth/sessions/{other.id}")).status_code == 204
    assert (await client.post("/api/v2/auth/sessions/revoke-others")).json() == {"revoked": 2}
    assert len((await client.get("/api/v2/auth/sessions")).json()) == 1


async def test_an_idle_session_ends(client: AsyncClient, factory: Factory) -> None:
    await factory.signed_in_user("ana@example.com")
    idle_since = datetime.now(UTC) - timedelta(seconds=SESSION_IDLE_TIMEOUT_SECONDS + 60)
    await SessionModel.all().update(last_seen_at=idle_since)

    assert (await client.get("/api/v2/orgs")).json()["code"] == "session_expired"


async def test_changing_the_password_closes_the_other_sessions(
    app: FastAPI, client: AsyncClient, factory: Factory
) -> None:
    user = await user_with_password(app, factory, "ana@example.com")
    await factory.sessions.create(user.id, ttl_seconds=3600, second_factor_done=True)
    await factory.sign_in(user)

    wrong = await client.post(
        "/api/v2/auth/password/change", json={"current_password": "nope", "new_password": "an0ther!pw"}
    )
    assert wrong.json()["code"] == "wrong_current_password"
    changed = await client.post(
        "/api/v2/auth/password/change", json={"current_password": PASSWORD, "new_password": "an0ther!pw"}
    )

    assert changed.status_code == 200
    assert await SessionModel.filter(user_id=user.id).count() == 1
    assert (await client.get("/api/v2/orgs")).status_code == 200
