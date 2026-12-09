from __future__ import annotations

import hmac
import logging
import secrets
from typing import Annotated

from dooservice_kernel.dependencies import AppConfig
from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
import httpx

from dooservice_orchestrator.constants import API_PREFIX
from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.audit.domain import Actor, AuditAction, Subject, SubjectKind
from dooservice_orchestrator.modules.audit.ports import AuditTrailDep
from dooservice_orchestrator.modules.bus.api import AppTransport
from dooservice_orchestrator.modules.identity.api import CurrentUserId
from dooservice_orchestrator.modules.projects.api import ProjectGuard
from dooservice_orchestrator.modules.projects.domain import ProjectAccess
from dooservice_protocol.jobs import JobKind

from .constants import GITHUB_CONNECT_SCOPES, OAUTH_STATE_SESSION_KEY, OAUTH_VERIFIER_SESSION_KEY
from .dependencies import (
    GitHubClientDep,
    GitHubIntegrationServiceDep,
    GitHubLinkRepositoryDep,
    GitHubTokenRepositoryDep,
)
from .domain import GitHubToken
from .errors import (
    GitHubApiError,
    GitHubNotConnectedError,
    RepoAlreadyExistsError,
    RepoCreationForbiddenError,
)
from .schemas import (
    CreatedRepoResponse,
    CreateRepoRequest,
    DeployKeyResponse,
    GitHubConnectionResponse,
    OwnerResponse,
    RepoResponse,
    StatusReply,
)

SubmoduleReadAccess = Annotated[ProjectAccess, Depends(ProjectGuard.require(Permission.SUBMODULE_READ))]
SubmoduleManageAccess = Annotated[ProjectAccess, Depends(ProjectGuard.require(Permission.SUBMODULE_MANAGE))]
EnvReadAccess = Annotated[ProjectAccess, Depends(ProjectGuard.require(Permission.ENVIRONMENT_READ))]
EnvOperateAccess = Annotated[ProjectAccess, Depends(ProjectGuard.require(Permission.ENVIRONMENT_OPERATE))]


log = logging.getLogger(__name__)


class GitHubController:
    def __init__(self) -> None:
        self.router = APIRouter(prefix="/github", tags=["github"])
        self.router.add_api_route(
            "/connection", self.connection_status, methods=["GET"], response_model=GitHubConnectionResponse
        )
        self.router.add_api_route("/connection", self.disconnect, methods=["DELETE"], response_model=StatusReply)
        self.router.add_api_route("/oauth/start", self.oauth_start, methods=["GET"])
        self.router.add_api_route("/oauth/callback", self.oauth_callback, methods=["GET"])
        self.router.add_api_route("/orgs", self.list_orgs, methods=["GET"], response_model=list[OwnerResponse])
        self.router.add_api_route("/repos", self.list_repos, methods=["GET"], response_model=list[RepoResponse])
        self.router.add_api_route(
            "/repos", self.create_repo, methods=["POST"], status_code=201, response_model=CreatedRepoResponse
        )
        self.router.add_api_route("/branches", self.list_branches, methods=["GET"], response_model=list[str])

    def callback_url(self, config) -> str:
        return f"{config.server.public_url.rstrip('/')}{API_PREFIX}/github/oauth/callback"

    async def require_token(self, tokens: GitHubTokenRepositoryDep, user_id) -> GitHubToken:
        token = await tokens.find(user_id)
        if token is None:
            raise GitHubNotConnectedError()
        return token

    async def connection_status(
        self, user_id: CurrentUserId, tokens: GitHubTokenRepositoryDep
    ) -> GitHubConnectionResponse:
        token = await tokens.find(user_id)
        if token is None:
            return GitHubConnectionResponse(connected=False)
        return GitHubConnectionResponse(
            connected=True, login=token.github_login, avatar_url=token.avatar_url, scopes=token.scope_list()
        )

    async def disconnect(
        self,
        user_id: CurrentUserId,
        tokens: GitHubTokenRepositoryDep,
        client: GitHubClientDep,
        audit: AuditTrailDep,
    ) -> StatusReply:
        """The account is a person's, not an organization's: its entries belong to no organization."""
        token = await tokens.find(user_id)
        if token is not None:
            await client.revoke_token(token.access_token)
        await tokens.delete(user_id)
        if token is not None:
            await audit.record(
                Actor.user(user_id),
                AuditAction.GITHUB_ACCOUNT_UNLINKED,
                Subject(SubjectKind.GITHUB_ACCOUNT, str(token.github_user_id)),
            )
        return StatusReply()

    async def oauth_start(
        self, request: Request, user_id: CurrentUserId, config: AppConfig, client: GitHubClientDep
    ) -> RedirectResponse:
        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(64)
        request.session[OAUTH_STATE_SESSION_KEY] = state
        request.session[OAUTH_VERIFIER_SESSION_KEY] = verifier
        url = client.authorize_url(
            redirect_uri=self.callback_url(config), scope=GITHUB_CONNECT_SCOPES, state=state, verifier=verifier
        )
        return RedirectResponse(url=url, status_code=302)

    async def oauth_callback(
        self,
        request: Request,
        user_id: CurrentUserId,
        config: AppConfig,
        client: GitHubClientDep,
        tokens: GitHubTokenRepositoryDep,
        audit: AuditTrailDep,
    ) -> RedirectResponse:
        frontend = config.server.frontend_url.rstrip("/")
        code = request.query_params.get("code", "")
        state = request.query_params.get("state", "")
        expected_state = str(request.session.pop(OAUTH_STATE_SESSION_KEY, None) or "")
        verifier = str(request.session.pop(OAUTH_VERIFIER_SESSION_KEY, None) or "")

        if not code:
            return RedirectResponse(url=f"{frontend}?github_error=missing_code")
        if not state or not expected_state or not hmac.compare_digest(state, expected_state):
            return RedirectResponse(url=f"{frontend}?github_error=invalid_state")

        try:
            token_data = await client.exchange_code(code, self.callback_url(config), verifier)
        except httpx.HTTPStatusError as error:
            log.warning("GitHub refused to exchange a code: %s", error.response.text[:500])
            return RedirectResponse(url=f"{frontend}?github_error=exchange_failed")

        access_token = token_data.get("access_token", "")
        scope = token_data.get("scope", "")
        if not access_token:
            log.warning("GitHub answered a code with no token: %s", token_data.get("error") or "")
            return RedirectResponse(url=f"{frontend}?github_error=no_access_token")

        try:
            user_data = await client.get_user(access_token)
        except httpx.HTTPStatusError as error:
            log.warning("GitHub refused to name the connected user: %s", error.response.text[:500])
            return RedirectResponse(url=f"{frontend}?github_error=user_fetch_failed")

        await tokens.save(
            user_id=user_id,
            access_token=access_token,
            scopes=scope,
            github_user_id=int(user_data["id"]),
            github_login=user_data["login"],
            avatar_url=user_data.get("avatar_url", ""),
        )
        await audit.record(
            Actor.user(user_id),
            AuditAction.GITHUB_ACCOUNT_LINKED,
            Subject(SubjectKind.GITHUB_ACCOUNT, str(user_data["id"])),
        )
        return RedirectResponse(url=f"{frontend}?github_connected=1", status_code=302)

    async def list_orgs(
        self, user_id: CurrentUserId, tokens: GitHubTokenRepositoryDep, client: GitHubClientDep
    ) -> list[OwnerResponse]:
        token = await self.require_token(tokens, user_id)
        try:
            orgs = await client.list_orgs(token.access_token)
        except httpx.HTTPStatusError as error:
            raise GitHubApiError(error.response.text) from error
        owners = [OwnerResponse(login=token.github_login, type="user", avatar_url=token.avatar_url)]
        owners.extend(
            OwnerResponse(login=org["login"], type="org", avatar_url=org.get("avatar_url", "")) for org in orgs
        )
        return owners

    async def list_repos(
        self,
        user_id: CurrentUserId,
        tokens: GitHubTokenRepositoryDep,
        client: GitHubClientDep,
        owner: str | None = None,
    ) -> list[RepoResponse]:
        token = await self.require_token(tokens, user_id)
        try:
            repos = await client.list_repos(token.access_token, owner=owner)
        except httpx.HTTPStatusError as error:
            raise GitHubApiError(error.response.text) from error
        return [
            RepoResponse(
                id=repo["id"],
                full_name=repo["full_name"],
                name=repo["name"],
                private=repo["private"],
                html_url=repo["html_url"],
                default_branch=repo.get("default_branch", "main"),
            )
            for repo in repos
        ]

    async def create_repo(
        self,
        data: CreateRepoRequest,
        user_id: CurrentUserId,
        tokens: GitHubTokenRepositoryDep,
        client: GitHubClientDep,
    ) -> CreatedRepoResponse:
        token = await self.require_token(tokens, user_id)
        target_owner = None if (not data.owner or data.owner == token.github_login) else data.owner
        try:
            repo = await client.create_repo(
                token.access_token,
                name=data.name,
                owner=target_owner,
                private=data.private,
                description=data.description,
            )
        except httpx.HTTPStatusError as error:
            match error.response.status_code:
                case 422:
                    raise RepoAlreadyExistsError(data.name) from error
                case 403:
                    raise RepoCreationForbiddenError() from error
                case _:
                    raise GitHubApiError(error.response.text) from error
        return CreatedRepoResponse(
            id=repo["id"],
            full_name=repo["full_name"],
            clone_url=repo["clone_url"],
            ssh_url=repo.get("ssh_url", f"git@github.com:{repo['full_name']}.git"),
            html_url=repo["html_url"],
            default_branch=repo.get("default_branch", "main"),
        )

    async def list_branches(
        self,
        repo_full_name: str,
        user_id: CurrentUserId,
        tokens: GitHubTokenRepositoryDep,
        client: GitHubClientDep,
    ) -> list[str]:
        token = await self.require_token(tokens, user_id)
        try:
            return await client.list_branches(token.access_token, repo_full_name)
        except httpx.HTTPStatusError as error:
            raise GitHubApiError(error.response.text) from error


class DeployKeyController:
    def __init__(self) -> None:
        self.router = APIRouter(prefix="/projects/{project_id}", tags=["deploy-key"])
        self.router.add_api_route("/deploy-key", self.get_deploy_key, methods=["GET"], response_model=DeployKeyResponse)
        self.router.add_api_route(
            "/deploy-key/verify",
            self.verify_deploy_key,
            methods=["POST"],
            response_model=DeployKeyResponse,
        )
        self.router.add_api_route(
            "/deploy-key", self.setup_deploy_key, methods=["POST"], response_model=DeployKeyResponse
        )

    async def get_deploy_key(self, access: SubmoduleReadAccess, links: GitHubLinkRepositoryDep) -> DeployKeyResponse:
        link = await links.find(access.project_id)
        public_key = link.project_deploy_key_public_key if link else None
        return DeployKeyResponse(
            public_key=public_key,
            exists=public_key is not None,
            installed=bool(link and link.project_deploy_key_id),
            checked_at=link.project_deploy_key_checked_at if link else None,
        )

    async def verify_deploy_key(
        self,
        access: SubmoduleManageAccess,
        links: GitHubLinkRepositoryDep,
        tokens: GitHubTokenRepositoryDep,
        integration: GitHubIntegrationServiceDep,
    ) -> DeployKeyResponse:
        """Asked of GitHub: the stored state misses keys pasted or removed by hand."""
        link = await links.find(access.project_id)
        public_key = link.project_deploy_key_public_key if link else None
        if not public_key:
            return DeployKeyResponse(public_key=None, exists=False, installed=False)
        key_id = await integration.is_project_key_installed(access, public_key, tokens)
        await links.save_deploy_key(access.project_id, key_id, public_key, checked=True)
        link = await links.find(access.project_id)
        return DeployKeyResponse(
            public_key=public_key,
            exists=True,
            installed=bool(key_id),
            checked_at=link.project_deploy_key_checked_at if link else None,
        )

    async def setup_deploy_key(
        self,
        access: SubmoduleManageAccess,
        links: GitHubLinkRepositoryDep,
        transport: AppTransport,
        tokens: GitHubTokenRepositoryDep,
        integration: GitHubIntegrationServiceDep,
    ) -> DeployKeyResponse:
        """A key generated but not installed leaves the project unable to clone, so it is installed now."""
        reply = await transport.request_agent(
            access.agent_id, str(JobKind.PROJECT_KEY_SETUP), {"project_name": access.mapping.project_name}, timeout=15
        )
        public_key = reply["public_key"]
        key_id = await integration.install_project_key(access, public_key, tokens)
        await links.save_deploy_key(access.project_id, key_id, public_key, checked=True)
        link = await links.find(access.project_id)
        return DeployKeyResponse(
            public_key=public_key,
            exists=True,
            installed=bool(key_id),
            checked_at=link.project_deploy_key_checked_at if link else None,
        )
