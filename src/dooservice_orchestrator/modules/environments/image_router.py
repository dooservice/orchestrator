"""Moving an environment to the platform's pinned Odoo image now rather than at its next deploy.

The agent backs up first and restores the old image if the new one does not come up.
Production needs an admin, and a request while one runs is refused.
"""

from __future__ import annotations

from fastapi import APIRouter, Request

from dooservice_orchestrator.modules.bus.api import AppTransport
from dooservice_orchestrator.modules.nats_identity.api import CredentialServiceDep

from .actions import EnvironmentActions
from .router import EnvironmentsController, OwnedEnvOperate
from .schemas import JobDispatched


class EnvironmentImageController:
    def __init__(self) -> None:
        self.router = APIRouter(prefix="/projects/{project_id}/environments", tags=["environments"])
        self.router.add_api_route(
            "/{environment_id}/actions/renew-image",
            self.renew_image,
            methods=["POST"],
            status_code=202,
            response_model=JobDispatched,
        )

    async def renew_image(
        self,
        environment_id: str,
        access: OwnedEnvOperate,
        request: Request,
        transport: AppTransport,
        credentials: CredentialServiceDep,
    ) -> JobDispatched:
        job_id = await EnvironmentActions.of(request.app).renew_image(access, environment_id)
        return EnvironmentsController.dispatched(job_id, transport, credentials)
