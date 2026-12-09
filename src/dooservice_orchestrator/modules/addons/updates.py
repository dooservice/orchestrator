"""Updating submodules to the tip of their branches in one commit, then deploying it.

Only what the branch on GitHub declares is moved. With nothing to move, an environment behind
its branch is still deployed. Nothing starts while a deployment or synchronization runs on it.
"""

from __future__ import annotations

import uuid

from dooservice_git import Repo
import httpx

from dooservice_orchestrator.modules.github.api import NoAccountHere
from dooservice_orchestrator.modules.jobs.api import JobRepository
from dooservice_orchestrator.modules.jobs.domain import Job
from dooservice_orchestrator.modules.projects.domain import ProjectAccess

from .constants import BUSY_KINDS, DEPLOY
from .domain import SubmoduleChange, SubmoduleId, UpdatePlan, UpdateStarted
from .drift import GitHubDrift
from .errors import DeployInProgressError, NoGitHubAccountError, SubmoduleNotDeclaredError, SubmoduleNotFoundError
from .service import SubmoduleService


class SubmoduleUpdates:
    def __init__(self, service: SubmoduleService, jobs: JobRepository) -> None:
        self.service = service
        self.jobs = jobs

    async def busy(self, access: ProjectAccess, environment_id: str) -> Job | None:
        """Ownership first: whether another project's environment is busy is not this caller's to learn."""
        await self.service.mine(access, environment_id)
        return await self.jobs.busy_on(environment_id, BUSY_KINDS)

    async def ensure_free(self, access: ProjectAccess, environment_id: str) -> None:
        job = await self.busy(access, environment_id)
        if job is not None:
            raise DeployInProgressError(str(job.id))

    async def plan(self, access: ProjectAccess, environment_id: str, only: SubmoduleId | None = None) -> UpdatePlan:
        await self.service.mine(access, environment_id)
        on_disk = await self.service.submodules.of_environment(environment_id)
        drift = await GitHubDrift.read(self.service.github, access, environment_id, on_disk)
        held = [one for one in drift.kept() if one.repo is not None]
        if only is not None:
            held = [one for one in held if one.id == only]
            if not held:
                raise SubmoduleNotFoundError(str(only))
        try:
            head, pinned = await self.service.github.pinned(access, environment_id, [one.path for one in held])
        except NoAccountHere as error:
            raise NoGitHubAccountError(access.mapping.project_name) from error
        changes = []
        for one in held:
            tip = await self.tip(access, one.repo, one.branch)
            fixed = pinned.get(one.path) or one.commit
            if not self.same(tip, fixed):
                changes.append(SubmoduleChange(one.id, one.name, one.path, one.branch, fixed, tip))
        behind = (only is None and drift.apart) or any(
            not self.same(one.commit, pinned.get(one.path) or one.commit) for one in held
        )
        return UpdatePlan(head=head, changes=changes, behind=behind)

    async def apply(self, access: ProjectAccess, environment_id: str, only: SubmoduleId | None = None) -> UpdateStarted:
        await self.ensure_free(access, environment_id)
        plan = await self.plan(access, environment_id, only)
        commit = plan.head
        if plan.changes:
            moves = {change.path: change.tip for change in plan.changes}
            message = "Update submodules: " + ", ".join(change.name.split("/")[-1] for change in plan.changes)
            try:
                commit = await self.service.github.point(access, environment_id, moves, message)
            except NoAccountHere as error:
                raise NoGitHubAccountError(access.mapping.project_name) from error
            except httpx.HTTPError as error:
                raise SubmoduleNotDeclaredError(plan.changes[0].name, str(error)) from error
        elif not plan.behind:
            return UpdateStarted(job_id="", commit="", changes=[])
        job_id = await self.deploy(access, environment_id, commit)
        return UpdateStarted(job_id=str(job_id), commit=commit, changes=plan.changes)

    async def deploy(self, access: ProjectAccess, environment_id: str, commit: str) -> uuid.UUID:
        branch = await self.service.github.branch_for(access, environment_id)
        reading = await self.service.reading.for_branch(access, branch)
        args = {"environment_id": environment_id, "branch": branch, "commit": commit, **reading}
        return await self.service.dispatcher.dispatch(
            access.agent_pk, access.agent_id, DEPLOY, args, access.user_id, environment_id=environment_id, commit=commit
        )

    async def tip(self, access: ProjectAccess, repo: Repo | None, branch: str) -> str:
        if repo is None:
            return ""
        return await self.service.tip_of(access, repo, branch or (await self.service.branches(access, repo.ssh)).head)

    @staticmethod
    def same(one: str, other: str) -> bool:
        return bool(one) and bool(other) and one[:12] == other[:12]
