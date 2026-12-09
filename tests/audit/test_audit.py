from __future__ import annotations

from fastapi import FastAPI
from httpx import AsyncClient

from dooservice_orchestrator.modules.audit.chain import AuditLink
from dooservice_orchestrator.modules.audit.constants import (
    PROBLEM_BEYOND_HEAD,
    PROBLEM_ENTRY_ALTERED,
    PROBLEM_HEAD_MISMATCH,
    PROBLEM_MISSING_ENTRY,
)
from dooservice_orchestrator.modules.audit.domain import Actor, AuditAction, AuditScope, Subject, SubjectKind
from dooservice_orchestrator.modules.audit.models import AuditEventModel
from dooservice_orchestrator.modules.audit.repository import AuditAnchorRepository, AuditRepository
from dooservice_orchestrator.modules.audit.service import AuditAnchoring, ChainedAuditTrail
from dooservice_orchestrator.modules.audit.verification import AuditVerifier
from dooservice_orchestrator.modules.identity.repository import UserRepository
from dooservice_orchestrator.modules.orgs.domain import OrgRole
from dooservice_orchestrator.modules.storage.vault.audit_anchors import RemoteAnchors
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeMailer


class Trail:
    @staticmethod
    async def written(count: int) -> ChainedAuditTrail:
        trail = ChainedAuditTrail(AuditRepository(), UserRepository())
        for number in range(count):
            await trail.append(
                Actor.system(), AuditAction.PROJECT_LOCKED, Subject(SubjectKind.PROJECT, str(number)), AuditScope(), {}
            )
        return trail

    @staticmethod
    def verifier() -> AuditVerifier:
        return AuditVerifier(AuditRepository(), AuditAnchorRepository(), RemoteAnchors([]))


async def test_entries_chain_and_verify_intact(app: FastAPI) -> None:
    await Trail.written(3)
    await AuditAnchoring(AuditRepository(), AuditAnchorRepository(), RemoteAnchors([])).anchor()

    entries = [entry async for entry in AuditRepository().walk()]
    report = await Trail.verifier().verify()

    assert [entry.sequence for entry in entries] == [1, 2, 3]
    assert entries[1].prev_hash == entries[0].hash
    assert report.intact
    assert report.chain.head_hash == entries[-1].hash
    assert report.anchors_checked == 1


async def test_verify_reports_the_first_broken_link(app: FastAPI) -> None:
    await Trail.written(4)
    await AuditEventModel.filter(sequence=2).update(data={"forged": True})
    await AuditEventModel.filter(sequence=3).update(action="org.deleted")

    report = await Trail.verifier().verify()

    assert not report.intact
    assert (report.chain.broken_at, report.chain.problem) == (2, PROBLEM_ENTRY_ALTERED)


async def test_verify_sees_a_removed_entry(app: FastAPI) -> None:
    await Trail.written(3)
    await AuditEventModel.filter(sequence=2).delete()

    report = await Trail.verifier().verify()

    assert (report.chain.broken_at, report.chain.problem) == (2, PROBLEM_MISSING_ENTRY)


async def test_an_anchor_catches_a_rewritten_or_shortened_chain(app: FastAPI) -> None:
    await Trail.written(3)
    await AuditAnchoring(AuditRepository(), AuditAnchorRepository(), RemoteAnchors([])).anchor()
    last = await AuditEventModel.get(sequence=3)
    last.data = {"forged": True}
    last.hash = AuditLink.digest(last.to_struct())
    await last.save()

    rewritten = await Trail.verifier().verify()
    await AuditEventModel.filter(sequence=3).delete()
    shortened = await Trail.verifier().verify()

    assert rewritten.chain.intact
    assert [problem.problem for problem in rewritten.problems] == [PROBLEM_HEAD_MISMATCH]
    assert shortened.chain.intact
    assert [problem.problem for problem in shortened.problems] == [PROBLEM_BEYOND_HEAD]


async def test_only_owners_read_the_trail_and_member_changes_land_in_it(
    client: AsyncClient, factory: Factory, mailer: FakeMailer
) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    admin = await factory.user("admin@example.com")
    await factory.org_member(organization, admin, OrgRole.ADMIN)

    invited = await client.post(
        f"/api/v2/orgs/{organization.id}/invitations", json={"email": "dev@example.com", "role": "viewer"}
    )
    page = await client.get(f"/api/v2/orgs/{organization.id}/audit", params={"action": "invitation.sent"})
    await factory.sign_in(admin)
    refused = await client.get(f"/api/v2/orgs/{organization.id}/audit")

    assert invited.status_code == 201
    assert page.status_code == 200
    [entry] = page.json()["entries"]
    assert (entry["action"], entry["actor"]) == ("invitation.sent", "owner@example.com")
    assert entry["data"] == {"role": "viewer", "scope": "all", "resent": False}
    assert page.json()["next_before"] is None
    assert refused.status_code == 403
