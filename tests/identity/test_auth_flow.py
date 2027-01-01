from __future__ import annotations

import asyncio
import time

from fastapi import FastAPI
from httpx import AsyncClient
import pytest

from dooservice_orchestrator.modules.identity.config import AuthConfig
from dooservice_orchestrator.modules.identity.domain import OAuthUserInfo
from dooservice_orchestrator.modules.identity.errors import (
    OAuthEmailUnavailableError,
    OAuthEmailUnverifiedError,
)
from dooservice_orchestrator.modules.identity.repository import (
    OAuthAccountRepository,
    SessionRepository,
    UserRepository,
)
from dooservice_orchestrator.modules.identity.service import AuthService
from dooservice_orchestrator.modules.identity.totp import Totp
from dooservice_orchestrator.testing.fakes import FakeMailer

REGISTER = {"email": "ana@example.com", "password": "s3cret!pw", "display_name": "Ana"}


async def register_and_verify(client: AsyncClient, mailer: FakeMailer) -> None:
    """Registers, verifies the email and sets up the authenticator every account must have."""
    response = await client.post("/api/v2/auth/register", json=REGISTER)
    assert response.status_code == 201
    code = mailer.last_code()
    verified = await client.post("/api/v2/auth/otp/verify-email", json={"email": REGISTER["email"], "code": code})
    assert verified.status_code == 200
    enrollment = await client.post("/api/v2/auth/mfa/enroll")
    secret = enrollment.json()["secret"]
    confirmed = await client.post(
        "/api/v2/auth/mfa/confirm", json={"code": Totp(secret).code_at(Totp.counter_at(time.time()))}
    )
    assert confirmed.status_code == 200


async def test_register_verify_login_flow(client: AsyncClient, mailer: FakeMailer) -> None:
    response = await client.post("/api/v2/auth/register", json=REGISTER)
    assert response.status_code == 201
    assert response.json() == {"status": "verification_required"}
    assert len(mailer.messages) == 1

    login_before_verify = await client.post(
        "/api/v2/auth/login", json={"email": REGISTER["email"], "password": REGISTER["password"]}
    )
    assert login_before_verify.status_code == 403
    assert login_before_verify.json()["code"] == "email_not_verified"

    wrong = await client.post("/api/v2/auth/otp/verify-email", json={"email": REGISTER["email"], "code": "000000"})
    assert wrong.status_code == 400

    verified = await client.post(
        "/api/v2/auth/otp/verify-email", json={"email": REGISTER["email"], "code": mailer.last_code()}
    )
    assert verified.status_code == 200
    body = verified.json()
    assert body["email"] == REGISTER["email"]
    assert body["is_verified"] is True
    assert "dooservice_session" in verified.cookies

    restore = await client.get("/api/v2/auth/session")
    assert restore.status_code == 200
    assert restore.json()["email"] == REGISTER["email"]

    logout = await client.post("/api/v2/auth/logout")
    assert logout.status_code == 200
    restore_after_logout = await client.get("/api/v2/auth/session")
    assert restore_after_logout.status_code == 401


async def test_duplicate_registration_conflicts(client: AsyncClient, mailer: FakeMailer) -> None:
    assert (await client.post("/api/v2/auth/register", json=REGISTER)).status_code == 201
    duplicate = await client.post("/api/v2/auth/register", json=REGISTER)
    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "email_taken"


async def test_otp_attempts_are_limited(client: AsyncClient, mailer: FakeMailer) -> None:
    await client.post("/api/v2/auth/register", json=REGISTER)
    real_code = mailer.last_code()
    for attempt_number in range(3):
        wrong = await client.post("/api/v2/auth/otp/verify-email", json={"email": REGISTER["email"], "code": "999999"})
        assert wrong.status_code == 400, f"attempt {attempt_number} should be rejected"
    exhausted = await client.post("/api/v2/auth/otp/verify-email", json={"email": REGISTER["email"], "code": real_code})
    assert exhausted.status_code == 400


async def test_resend_cooldown(client: AsyncClient, mailer: FakeMailer) -> None:
    await client.post("/api/v2/auth/register", json=REGISTER)
    resend = await client.post("/api/v2/auth/otp/resend", json={"email": REGISTER["email"]})
    assert resend.status_code == 429
    assert resend.json()["code"] == "otp_cooldown"


async def test_resend_is_silent_for_unknown_email(client: AsyncClient, mailer: FakeMailer) -> None:
    response = await client.post("/api/v2/auth/otp/resend", json={"email": "ghost@example.com"})
    assert response.status_code == 200
    assert mailer.messages == []


async def test_password_reset_flow(client: AsyncClient, mailer: FakeMailer) -> None:
    await register_and_verify(client, mailer)

    unknown = await client.post("/api/v2/auth/password/forgot", json={"email": "ghost@example.com"})
    assert unknown.status_code == 200

    forgot = await client.post("/api/v2/auth/password/forgot", json={"email": REGISTER["email"]})
    assert forgot.status_code == 200
    reset = await client.post(
        "/api/v2/auth/password/reset",
        json={"email": REGISTER["email"], "code": mailer.last_code(), "new_password": "new!pass1"},
    )
    assert reset.status_code == 200

    old_login = await client.post(
        "/api/v2/auth/login", json={"email": REGISTER["email"], "password": REGISTER["password"]}
    )
    assert old_login.status_code == 401
    new_login = await client.post("/api/v2/auth/login", json={"email": REGISTER["email"], "password": "new!pass1"})
    assert new_login.status_code == 200


async def test_register_without_email_configured_returns_503(client: AsyncClient) -> None:
    response = await client.post("/api/v2/auth/register", json=REGISTER)
    assert response.status_code == 503
    assert response.json()["code"] == "email_not_configured"


async def test_signups_disabled(client: AsyncClient, harness, mailer: FakeMailer) -> None:
    harness.config.section(AuthConfig).allow_signups = False
    response = await client.post("/api/v2/auth/register", json=REGISTER)
    assert response.status_code == 403
    assert response.json()["code"] == "signups_disabled"


async def test_profile_update_and_account_deletion(client: AsyncClient, mailer: FakeMailer) -> None:
    await register_and_verify(client, mailer)

    me = await client.get("/api/v2/users/me")
    assert me.status_code == 200
    assert me.json()["display_name"] == "Ana"

    updated = await client.patch(
        "/api/v2/users/me", json={"display_name": "Ana María", "avatar_url": "https://a.example/pic.png"}
    )
    assert updated.status_code == 200
    assert updated.json()["display_name"] == "Ana María"

    deleted = await client.delete("/api/v2/users/me")
    assert deleted.status_code == 200

    login = await client.post("/api/v2/auth/login", json={"email": REGISTER["email"], "password": REGISTER["password"]})
    assert login.status_code == 401


async def test_unauthenticated_me_is_401(client: AsyncClient) -> None:
    response = await client.get("/api/v2/users/me")
    assert response.status_code == 401
    assert response.json()["code"] == "authentication_required"


async def test_oauth_will_not_link_an_unverified_email_to_an_existing_account(app: FastAPI, mailer: FakeMailer) -> None:
    """The account-takeover path: a provider that lets its user set any address must not
    hand over an existing account just because the strings match."""
    auth = AuthService(UserRepository(), OAuthAccountRepository(), app.state.password_hasher, SessionRepository())
    victim = await UserRepository().create(
        email="victim@example.com", display_name="victim", avatar_url=None, password_hash=None
    )

    with pytest.raises(OAuthEmailUnverifiedError):
        await auth.find_or_create_oauth_user(
            "google",
            OAuthUserInfo(
                provider_user_id="attacker-1",
                email="victim@example.com",
                display_name="attacker",
                avatar_url=None,
                email_verified=False,
            ),
            allow_signups=True,
        )

    assert await OAuthAccountRepository().find("google", "attacker-1") is None
    assert (await UserRepository().get(victim.id)).display_name == "victim"


async def test_oauth_rejects_a_provider_without_an_email(app: FastAPI) -> None:
    auth = AuthService(UserRepository(), OAuthAccountRepository(), app.state.password_hasher, SessionRepository())

    with pytest.raises(OAuthEmailUnavailableError):
        await auth.find_or_create_oauth_user(
            "github",
            OAuthUserInfo(provider_user_id="gh-1", email="", display_name="x", avatar_url=None, email_verified=True),
            allow_signups=True,
        )


async def test_oauth_links_a_verified_email_to_an_existing_account(app: FastAPI) -> None:
    auth = AuthService(UserRepository(), OAuthAccountRepository(), app.state.password_hasher, SessionRepository())
    owner = await UserRepository().create(
        email="owner@example.com", display_name="owner", avatar_url=None, password_hash=None
    )

    linked = await auth.find_or_create_oauth_user(
        "google",
        OAuthUserInfo(
            provider_user_id="google-1",
            email="owner@example.com",
            display_name="owner",
            avatar_url=None,
            email_verified=True,
        ),
        allow_signups=True,
    )

    assert linked.id == owner.id


async def test_a_new_password_closes_every_session_that_was_open(client: AsyncClient, mailer: FakeMailer) -> None:
    """Somebody who thinks another person has their password resets it to end that person's
    session, not to leave it open for thirty days."""
    await register_and_verify(client, mailer)
    assert (await client.get("/api/v2/users/me")).status_code == 200

    await client.post("/api/v2/auth/password/forgot", json={"email": REGISTER["email"]})
    await client.post(
        "/api/v2/auth/password/reset",
        json={"email": REGISTER["email"], "code": mailer.last_code(), "new_password": "new!pass1"},
    )

    assert (await client.get("/api/v2/users/me")).status_code == 401


async def test_a_code_asked_for_again_too_soon_is_not_sent(client: AsyncClient, mailer: FakeMailer) -> None:
    """Each code brings three attempts, so a code on demand was three guesses on demand."""
    await register_and_verify(client, mailer)
    before = len(mailer.messages)

    await client.post("/api/v2/auth/password/forgot", json={"email": REGISTER["email"]})
    again = await client.post("/api/v2/auth/password/forgot", json={"email": REGISTER["email"]})

    assert again.status_code == 200, "nothing said, so nothing tells whether the account exists"
    assert len(mailer.messages) == before + 1


async def test_codes_sent_at_once_are_judged_against_the_limit(client: AsyncClient, mailer: FakeMailer) -> None:
    """Thirty guesses sent together used to be judged before any of them raised the count."""
    await register_and_verify(client, mailer)
    await client.post("/api/v2/auth/password/forgot", json={"email": REGISTER["email"]})
    right = mailer.last_code()
    wrong = "000000" if right != "000000" else "111111"

    answers = await asyncio.gather(
        *[
            client.post(
                "/api/v2/auth/password/reset",
                json={"email": REGISTER["email"], "code": wrong, "new_password": "new!pass1"},
            )
            for _ in range(5)
        ]
    )
    late = await client.post(
        "/api/v2/auth/password/reset", json={"email": REGISTER["email"], "code": right, "new_password": "new!pass1"}
    )

    assert {answer.status_code for answer in answers} <= {400, 401, 429}
    assert late.status_code != 200, "three attempts were spent, the right code comes too late"


async def test_guessing_a_password_is_slowed_down(client: AsyncClient, mailer: FakeMailer) -> None:
    await register_and_verify(client, mailer)

    answers = [
        await client.post("/api/v2/auth/login", json={"email": REGISTER["email"], "password": "wrong"})
        for _ in range(11)
    ]

    assert answers[-1].status_code == 429
    assert answers[-1].json()["code"] == "too_many_attempts"


async def test_an_account_closes_with_its_personal_organization(client: AsyncClient, mailer: FakeMailer) -> None:
    """The personal organization is the account's own and goes with it; it used to count
    as an organization left without an owner, and no real account could be closed."""
    await register_and_verify(client, mailer)
    listed = await client.get("/api/v2/orgs")
    assert any(org["personal"] for org in listed.json())

    deleted = await client.delete("/api/v2/users/me")

    assert deleted.status_code == 200
