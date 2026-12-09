"""The orchestrator checking its own identity before it needs it.

This exists because of a real afternoon: the credentials file granted the console events
and not the case events, the NATS server refused that one subscription, and the process
reported itself healthy while no case reached a screen. Nothing said which subject, and
nothing said where to fix it.
"""

from __future__ import annotations

import asyncio
import logging
import os

import nkeys

from dooservice_orchestrator.modules.nats_identity import profiles
from dooservice_orchestrator.modules.nats_identity.minter import CredentialMinter
from dooservice_orchestrator.modules.nats_identity.selfcheck import CredentialGrants, IdentitySelfCheck


def creds_granting(subjects: list[str]) -> str:
    """A real credentials file for a throwaway account, so the reading is the real reading."""
    signing = nkeys.encode_seed(os.urandom(32), nkeys.PREFIX_BYTE_ACCOUNT).decode()
    account = nkeys.from_seed(nkeys.encode_seed(os.urandom(32), nkeys.PREFIX_BYTE_ACCOUNT)).public_key.decode()
    permissions = {"sub": {"allow": subjects}, "pub": {"allow": ["jobs.>"]}}
    return CredentialMinter(signing, account).issue("orchestrator", permissions, 300).to_creds_file()


def test_what_a_credentials_file_grants_is_read_from_the_file_itself() -> None:
    creds = creds_granting(["results.>", "console.*.*.evt"])

    assert CredentialGrants.subscribed(creds) == {"results.>", "console.*.*.evt"}


def test_an_identity_short_of_a_subject_names_the_one_that_is_missing() -> None:
    creds = creds_granting([s for s in profiles.NatsProfiles.orchestrator()["sub"]["allow"] if s != "console.*.*.evt"])

    assert CredentialGrants.missing(creds) == ["console.*.*.evt"]


def test_an_identity_that_grants_the_profile_is_missing_nothing() -> None:
    creds = creds_granting(profiles.NatsProfiles.orchestrator()["sub"]["allow"])

    assert CredentialGrants.missing(creds) == []


def test_an_unreadable_file_is_not_a_reason_to_refuse_to_start(caplog) -> None:
    """Most of the platform works without one subscription; refusing to boot helps nobody."""
    check = IdentitySelfCheck("/nowhere/orchestrator.creds")

    with caplog.at_level(logging.WARNING):
        asyncio.run(check.start())

    assert "could not read" in caplog.text


def test_the_complaint_says_which_subject_and_where_to_fix_it(tmp_path, caplog) -> None:
    path = tmp_path / "orchestrator.creds"
    path.write_text(creds_granting(["results.>"]))
    check = IdentitySelfCheck(str(path))

    with caplog.at_level(logging.ERROR):
        asyncio.run(check.start())

    assert "console.*.*.evt" in caplog.text
    assert "nats-self" in caplog.text
