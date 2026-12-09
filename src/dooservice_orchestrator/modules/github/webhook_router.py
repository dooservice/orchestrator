from __future__ import annotations

from fastapi import APIRouter, Request

from .dependencies import WebhookServiceDep
from .schemas import WebhookReply


class WebhookController:
    """Unversioned and unauthenticated on purpose: the path is GitHub's contract, the HMAC signature the auth."""

    def __init__(self) -> None:
        self.router = APIRouter(prefix="/webhooks", tags=["webhooks"])
        self.router.add_api_route("/github", self.github_push, methods=["POST"], response_model=WebhookReply)

    async def github_push(self, request: Request, service: WebhookServiceDep) -> WebhookReply:
        body = await request.body()
        service.verify_signature(body, request.headers.get("X-Hub-Signature-256", ""))
        if request.headers.get("X-GitHub-Event", "") != "push":
            return WebhookReply(ignored=True)
        dispatched = await service.process_push(body)
        return WebhookReply(dispatched=dispatched)
