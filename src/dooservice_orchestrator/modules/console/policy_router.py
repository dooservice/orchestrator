from __future__ import annotations

import uuid

from fastapi import APIRouter

from dooservice_orchestrator.modules.audit.domain import Actor, AuditAction, AuditScope, Subject, SubjectKind
from dooservice_orchestrator.modules.audit.ports import AuditTrailDep
from dooservice_orchestrator.modules.identity.api import CurrentUserId
from dooservice_orchestrator.modules.orgs.api import OrgServiceDep
from dooservice_orchestrator.modules.orgs.domain import OrgRole

from .policy import ConsolePolicies, ConsolePolicy, ConsolePolicySchema


class ConsolePolicyController:
    def __init__(self) -> None:
        self.router = APIRouter(prefix="/console/policy", tags=["console"])
        self.router.add_api_route("", self.show, methods=["GET"], response_model=ConsolePolicySchema)
        self.router.add_api_route("", self.change, methods=["PUT"], response_model=ConsolePolicySchema)

    async def show(self, user_id: CurrentUserId, orgs: OrgServiceDep, org_id: uuid.UUID) -> ConsolePolicySchema:
        access = await orgs.resolve(org_id, user_id, OrgRole.ADMIN)
        policy = await ConsolePolicies().of(access.org_id)
        return ConsolePolicySchema(production_ai=policy.production_ai)

    async def change(
        self,
        user_id: CurrentUserId,
        orgs: OrgServiceDep,
        org_id: uuid.UUID,
        data: ConsolePolicySchema,
        audit: AuditTrailDep,
    ) -> ConsolePolicySchema:
        access = await orgs.resolve(org_id, user_id, OrgRole.OWNER)
        kept = await ConsolePolicies().set(access.org_id, ConsolePolicy(data.production_ai), user_id)
        await audit.record(
            Actor.user(user_id),
            AuditAction.CONSOLE_POLICY_CHANGED,
            Subject(SubjectKind.ORG, str(access.org_id)),
            AuditScope(access.org_id),
            {"production_ai": kept.production_ai},
        )
        return ConsolePolicySchema(production_ai=kept.production_ai)
