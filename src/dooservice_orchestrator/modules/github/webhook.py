from __future__ import annotations

import hashlib
import hmac
import json
import logging

from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.jobs.api import JobDispatcher
from dooservice_orchestrator.modules.projects.api import ProjectRepository
from dooservice_orchestrator.modules.projects.domain import ProjectAccess
from dooservice_orchestrator.modules.projects.ports import CodeReadingPort, ProjectHoldPort

from .commits import CommitHistory
from .errors import WebhookNotConfiguredError, WebhookSignatureError
from .live_environments import LiveEnvironments
from .push_deployments import PushDeployments
from .repository import GitHubLinkRepository

log = logging.getLogger(__name__)


class WebhookService:
    """A held project deploys nothing on push: autodeploy is one of the things a hold stops."""

    def __init__(
        self,
        webhook_secret: str,
        links: GitHubLinkRepository,
        agents: AgentRepository,
        dispatcher: JobDispatcher,
        holds: ProjectHoldPort,
        code_reading: CodeReadingPort,
        history: CommitHistory,
        transport: JobTransport,
    ) -> None:
        self.webhook_secret = webhook_secret
        self.links = links
        self.agents = agents
        self.dispatcher = dispatcher
        self.holds = holds
        self.code_reading = code_reading
        self.history = history
        self.deployments = PushDeployments(links, dispatcher, LiveEnvironments(transport))

    def verify_signature(self, body: bytes, signature: str) -> None:
        if not self.webhook_secret:
            raise WebhookNotConfiguredError()
        expected = "sha256=" + hmac.new(self.webhook_secret.encode(), body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise WebhookSignatureError()

    async def process_push(self, body: bytes) -> list[dict]:
        payload = json.loads(body)
        ref = payload.get("ref", "")
        repo_full_name = payload.get("repository", {}).get("full_name", "")
        after_commit = payload.get("after", "")

        if not ref.startswith("refs/heads/"):
            return []
        branch = ref.removeprefix("refs/heads/")

        link = await self.links.find_by_repo_full_name(repo_full_name)
        if link is None:
            log.debug("webhook: no project linked to repo %s", repo_full_name)
            return []

        await self.history.keep_push(repo_full_name, payload)
        mapping = await ProjectRepository().find(link.project_id)
        if mapping is None:
            return []
        if mapping.org_id is not None and await self.holds.stage_of(mapping.org_id, link.project_id):
            log.info("webhook: %s is held, nothing deployed", link.project_id)
            return []
        agent = await self.agents.get(mapping.agent_id)
        access = ProjectAccess.of_owner(mapping, agent.id, agent.agent_id)
        reading = await self.code_reading.for_branch(access, branch)

        return await self.deployments.send(access, branch, after_commit, reading)
