from __future__ import annotations

from typing import Annotated
import uuid

from fastapi import APIRouter, Depends, Response
import msgspec

from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.projects.api import ProjectGuard
from dooservice_orchestrator.modules.projects.domain import ProjectAccess

from .dependencies import SubmoduleServiceDep, SubmoduleUpdatesDep
from .schemas import (
    ActivityResponse,
    AddSubmoduleRequest,
    BranchesRequest,
    BranchesResponse,
    CandidateResponse,
    JobStarted,
    KeysResyncedResponse,
    SubmoduleResponse,
    SyncRequest,
    UpdatePlanResponse,
    UpdateStartedResponse,
)

ReadAccess = Annotated[ProjectAccess, Depends(ProjectGuard.require(Permission.SUBMODULE_READ))]
ManageAccess = Annotated[ProjectAccess, Depends(ProjectGuard.require_unlocked(Permission.SUBMODULE_MANAGE))]


class SubmodulesController:
    def __init__(self) -> None:
        self.router = APIRouter(
            prefix="/projects/{project_id}/environments/{environment_id}/submodules", tags=["submodules"]
        )
        self.router.add_api_route("", self.listed, methods=["GET"], response_model=list[SubmoduleResponse])
        self.router.add_api_route("", self.add, methods=["POST"], status_code=202, response_model=JobStarted)
        self.router.add_api_route("/sync", self.sync, methods=["POST"], status_code=202, response_model=JobStarted)
        self.router.add_api_route("/activity", self.activity, methods=["GET"], response_model=ActivityResponse)
        self.router.add_api_route("/updates", self.planned, methods=["GET"], response_model=UpdatePlanResponse)
        self.router.add_api_route(
            "/update", self.update_all, methods=["POST"], status_code=202, response_model=UpdateStartedResponse
        )
        self.router.add_api_route("/branches", self.branches, methods=["POST"], response_model=BranchesResponse)
        self.router.add_api_route(
            "/install-key", self.install_repo_key, methods=["POST"], response_model=BranchesResponse
        )
        self.router.add_api_route(
            "/resync-keys", self.resync_keys, methods=["POST"], response_model=KeysResyncedResponse
        )
        self.router.add_api_route(
            "/candidates", self.candidates, methods=["GET"], response_model=list[CandidateResponse]
        )
        self.router.add_api_route(
            "/{submodule_id}", self.remove, methods=["DELETE"], status_code=202, response_model=JobStarted
        )
        self.router.add_api_route(
            "/{submodule_id}/update",
            self.update_one,
            methods=["POST"],
            status_code=202,
            response_model=UpdateStartedResponse,
        )
        self.router.add_api_route("/{submodule_id}/key", self.key, methods=["POST"], status_code=204)

    async def listed(
        self, environment_id: str, access: ReadAccess, submodules: SubmoduleServiceDep
    ) -> list[SubmoduleResponse]:
        return [SubmoduleResponse.of(view) for view in await submodules.listed(access, environment_id)]

    async def add(
        self,
        environment_id: str,
        data: AddSubmoduleRequest,
        access: ManageAccess,
        submodules: SubmoduleServiceDep,
        updates: SubmoduleUpdatesDep,
    ) -> JobStarted:
        await updates.ensure_free(access, environment_id)
        job_id = await submodules.add(access, environment_id, data.repo_url, data.branch, data.path)
        return JobStarted(job_id=job_id)

    async def sync(
        self,
        environment_id: str,
        access: ManageAccess,
        submodules: SubmoduleServiceDep,
        updates: SubmoduleUpdatesDep,
        data: SyncRequest | None = None,
    ) -> JobStarted:
        await updates.ensure_free(access, environment_id)
        only = submodules.named(data.repo_url) if data and data.repo_url else None
        return JobStarted(job_id=await submodules.sync(access, environment_id, only=only))

    async def branches(
        self, data: BranchesRequest, access: ManageAccess, submodules: SubmoduleServiceDep
    ) -> BranchesResponse:
        return self.answered(await submodules.branches(access, data.repo_url))

    async def resync_keys(self, access: ManageAccess, submodules: SubmoduleServiceDep) -> KeysResyncedResponse:
        found = await submodules.resync_keys(access)
        return KeysResyncedResponse(
            checked=found.checked, renewed=found.renewed, failed=found.failed, pruned=found.pruned
        )

    async def install_repo_key(
        self, data: BranchesRequest, access: ManageAccess, submodules: SubmoduleServiceDep
    ) -> BranchesResponse:
        return self.answered(await submodules.install_repo_key(access, data.repo_url))

    @staticmethod
    def answered(found) -> BranchesResponse:
        return BranchesResponse(
            branches=found.branches,
            head=found.head,
            public_key=found.public_key,
            key_title=found.key_title,
            key_installed=found.key_installed,
            detail=found.detail,
            failure_code=found.failure_code,
        )

    async def candidates(
        self, access: ManageAccess, submodules: SubmoduleServiceDep, query: str = ""
    ) -> list[CandidateResponse]:
        found = await submodules.candidates.matching(access, query)
        return [CandidateResponse.model_validate(msgspec.structs.asdict(one)) for one in found]

    async def remove(
        self,
        environment_id: str,
        submodule_id: uuid.UUID,
        access: ManageAccess,
        submodules: SubmoduleServiceDep,
        updates: SubmoduleUpdatesDep,
    ) -> JobStarted:
        await updates.ensure_free(access, environment_id)
        return JobStarted(job_id=await submodules.remove(access, environment_id, submodule_id))

    async def activity(self, environment_id: str, access: ReadAccess, updates: SubmoduleUpdatesDep) -> ActivityResponse:
        job = await updates.busy(access, environment_id)
        if job is None:
            return ActivityResponse(job_id=None)
        return ActivityResponse(job_id=str(job.id), kind=job.kind, started_at=job.created_at)

    async def planned(
        self,
        environment_id: str,
        access: ManageAccess,
        updates: SubmoduleUpdatesDep,
        submodule_id: uuid.UUID | None = None,
    ) -> UpdatePlanResponse:
        plan = await updates.plan(access, environment_id, submodule_id)
        return UpdatePlanResponse.model_validate(msgspec.to_builtins(plan))

    async def update_all(
        self, environment_id: str, access: ManageAccess, updates: SubmoduleUpdatesDep
    ) -> UpdateStartedResponse:
        return UpdateStartedResponse.model_validate(msgspec.to_builtins(await updates.apply(access, environment_id)))

    async def update_one(
        self, environment_id: str, submodule_id: uuid.UUID, access: ManageAccess, updates: SubmoduleUpdatesDep
    ) -> UpdateStartedResponse:
        started = await updates.apply(access, environment_id, submodule_id)
        return UpdateStartedResponse.model_validate(msgspec.to_builtins(started))

    async def key(
        self, environment_id: str, submodule_id: uuid.UUID, access: ManageAccess, submodules: SubmoduleServiceDep
    ) -> Response:
        await submodules.install_key(access, environment_id, submodule_id)
        return Response(status_code=204)
