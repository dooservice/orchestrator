from __future__ import annotations

from authlib.integrations.starlette_client import OAuth
from dooservice_kernel.config import Config

from dooservice_orchestrator.modules.github.constants import GITHUB_API_URL, GITHUB_OAUTH_URL

from .config import AuthConfig
from .constants import GOOGLE_OPENID_CONFIG_URL


class SignInOAuth:
    @staticmethod
    def create_signin_oauth(config: Config) -> OAuth:
        oauth = OAuth()
        auth = config.section(AuthConfig)
        if auth.google is not None:
            oauth.register(
                name="google",
                client_id=auth.google.client_id,
                client_secret=auth.google.client_secret,
                server_metadata_url=GOOGLE_OPENID_CONFIG_URL,
                client_kwargs={"scope": "openid email profile"},
            )
        if auth.github is not None:
            oauth.register(
                name="github",
                client_id=auth.github.client_id,
                client_secret=auth.github.client_secret,
                access_token_url=f"{GITHUB_OAUTH_URL}/access_token",
                authorize_url=f"{GITHUB_OAUTH_URL}/authorize",
                api_base_url=f"{GITHUB_API_URL}/",
                client_kwargs={"scope": "user:email"},
            )
        return oauth
