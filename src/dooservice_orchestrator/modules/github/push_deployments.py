from __future__ import annotations

import logging

from dooservice_orchestrator.modules.jobs.api import JobDispatcher, JobRepository
from dooservice_orchestrator.modules.jobs.constants import CREATES_ENVIRONMENT
from dooservice_orchestrator.modules.projects.domain import ProjectAccess
from dooservice_protocol.jobs import JobKind

from .live_environments import LiveEnvironments
from .repository import GitHubLinkRepository

log = logging.getLogger(__name__)


class PushDeployments:
    """One `git.pull` per environment following the pushed branch, never the same commit twice.

    An environment its server no longer has stops following the branch, or every push would
    fail on it. One still being created is not on its server yet, and is not gone: it is left
    alone, since its creation checks the branch out itself.
    """

    def __init__(self, links: GitHubLinkRepository, dispatcher: JobDispatcher, live: LiveEnvironments) -> None:
        self.links = links
        self.dispatcher = dispatcher
        self.live = live
        self.jobs = JobRepository()

    async def send(self, access: ProjectAccess, branch: str, commit: str, reading: dict) -> list[dict]:
        project_id = access.project_id
        following = await self.links.environments_for_branch(project_id, branch)
        present = await self.live.of(access) if following else None
        dispatched: list[dict] = []
        for environment_id in following:
            if present is not None and environment_id not in present:
                if await self.jobs.busy_on(environment_id, list(CREATES_ENVIRONMENT)) is not None:
                    log.info("webhook: env %s is still being created, nothing to deploy yet", environment_id)
                    continue
                log.info("webhook: env %s is gone, it stops following %s", environment_id, branch)
                await self.links.forget_environment(project_id, environment_id)
                continue
            if await self.jobs.sent_for(environment_id, str(JobKind.GIT_PULL), commit):
                log.info("webhook: %s was already sent to env %s, nothing deployed twice", commit, environment_id)
                continue
            job_id = await self.dispatcher.dispatch(
                access.agent_pk,
                access.agent_id,
                str(JobKind.GIT_PULL),
                {"environment_id": environment_id, "branch": branch, "commit": commit, **reading},
                None,
                environment_id=environment_id,
                commit=commit,
            )
            dispatched.append({"environment_id": environment_id, "job_id": str(job_id)})
            log.info("dispatched git.pull %s for env %s (%s)", job_id, environment_id, branch)
        return dispatched
