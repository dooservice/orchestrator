from __future__ import annotations

from collections.abc import Sequence

from authlib.integrations.starlette_client import OAuth
from dooservice_kernel.config import Config
from dooservice_kernel.network import NetworkConfig
from dooservice_kernel.ports import Ports
from dooservice_kernel.registry import Listener, Module
from dooservice_kernel.security import CookieSigner
from fastapi import FastAPI

from dooservice_orchestrator.database.pruning import TablePruning

from .config import AuthConfig
from .oauth import SignInOAuth
from .ports import AttemptLimits
from .repository import AttemptRepository, AuthFailureRepository, SessionRepository
from .router import AuthController, MfaController, OAuthSignInController, SessionsController, UsersController
from .sessions import SessionService


class IdentityModule(Module):
    name = "identity"
    provides = (
        OAuth,
        AttemptLimits,
        SessionService,
    )
    config_sections = (AuthConfig, NetworkConfig)
    orm_model_modules = ("dooservice_orchestrator.modules.identity.models",)

    def __init__(self) -> None:
        self.routers = (
            AuthController().router,
            MfaController().router,
            SessionsController().router,
            OAuthSignInController().router,
            UsersController().router,
        )

    def listeners(self, app: FastAPI) -> Sequence[Listener]:
        return (
            TablePruning("expired sessions", SessionRepository().prune),
            TablePruning("old failed sign-in attempts", AuthFailureRepository().prune),
            TablePruning("old limited attempts", AttemptRepository().prune),
        )

    async def on_startup(self, app: FastAPI) -> None:
        ports = Ports.of(app)
        config = ports.get(Config)
        ports.provide(OAuth, SignInOAuth.create_signin_oauth(config))
        ports.provide(AttemptLimits, AttemptRepository())
        ports.provide(
            SessionService,
            SessionService(
                config.session,
                CookieSigner(config.session.secret),
                SessionRepository(),
            ),
        )
