"""The OAuth authorization server agents sign in through, as the MCP SDK asks for it.

A grant is what a person allowed on the panel's consent page; every code and token names
its grant as the token's subject, so revoking a grant ends all of them at once. A client's
secret is kept sealed, and a token with no resource of its own is for this server.
"""

from __future__ import annotations

from typing import Any
import uuid

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    IdentityAssertionParams,
    RefreshToken,
    TokenError,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

from dooservice_orchestrator.credentials.tokens import TokenCipher

from .constants import (
    ACCESS_PREFIX,
    ACCESS_TOKEN_SECONDS,
    CONSENT_PATH,
    REFRESH_PREFIX,
    REFRESH_TOKEN_SECONDS,
    REQUEST_SECONDS,
)
from .models import McpSecretModel
from .repository import ClientRepository, GrantRepository, RequestRepository, SecretRepository
from .secrets import SecretKind

#: What a client is called when it registers without a name.
UNNAMED_CLIENT = "MCP client"


class DooserviceAuthorization:
    def __init__(self, panel_url: str, cipher: TokenCipher, resource_url: str) -> None:
        self.panel_url = panel_url.rstrip("/")
        self.cipher = cipher
        self.resource_url = resource_url
        self.clients = ClientRepository()
        self.requests = RequestRepository()
        self.grants = GrantRepository()
        self.secrets = SecretRepository()

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        information = await self.clients.get(client_id)
        if not information:
            return None
        stored = information.get("client_secret") or ""
        secret = self.cipher.decrypt(stored)
        if secret and secret == stored:
            await self.clients.replace(client_id, {**information, "client_secret": self.cipher.encrypt(secret)})
        return OAuthClientInformationFull.model_validate({**information, "client_secret": secret or None})

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        """A secret registered before it was sealed is sealed the first time it is read."""
        information = client_info.model_dump(mode="json")
        if information.get("client_secret"):
            information["client_secret"] = self.cipher.encrypt(information["client_secret"])
        await self.clients.add(str(client_info.client_id), client_info.client_name or UNNAMED_CLIENT, information)

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        """The person decides on the panel, signed in as always; the client waits for the redirect."""
        request_id = await self.requests.open(str(client.client_id), params.model_dump(mode="json"), REQUEST_SECONDS)
        return f"{self.panel_url}{CONSENT_PATH}?request={request_id}"

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        row = await self.secrets.find(SecretKind.CODE, authorization_code)
        if row is None or row.details.get("client_id") != client.client_id:
            return None
        return AuthorizationCode(
            code=authorization_code,
            scopes=row.details["scopes"],
            expires_at=row.expires_at.timestamp(),
            client_id=row.details["client_id"],
            code_challenge=row.details["code_challenge"],
            redirect_uri=row.details["redirect_uri"],
            redirect_uri_provided_explicitly=row.details["redirect_uri_provided_explicitly"],
            resource=row.details.get("resource"),
            subject=str(row.grant_id),
        )

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        await self.secrets.spend(authorization_code.code)
        grant_id = uuid.UUID(str(authorization_code.subject))
        await self.replace_earlier(grant_id)
        return await self.tokens(
            grant_id,
            {
                "client_id": authorization_code.client_id,
                "scopes": authorization_code.scopes,
                "resource": authorization_code.resource,
            },
        )

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str) -> RefreshToken | None:
        row = await self.live(SecretKind.REFRESH, refresh_token)
        if row is None or row.details.get("client_id") != client.client_id:
            return None
        return RefreshToken(
            token=refresh_token,
            client_id=row.details["client_id"],
            scopes=row.details["scopes"],
            expires_at=int(row.expires_at.timestamp()),
            resource=row.details.get("resource"),
            subject=str(row.grant_id),
        )

    async def exchange_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes: list[str]
    ) -> OAuthToken:
        """A refresh token is used once, and the access tokens it renews stop with it: the answer
        carries the next pair."""
        await self.secrets.spend(refresh_token.token)
        grant_id = uuid.UUID(str(refresh_token.subject))
        await self.secrets.end(grant_id, SecretKind.ACCESS)
        return await self.tokens(
            grant_id,
            {
                "client_id": refresh_token.client_id,
                "scopes": scopes or refresh_token.scopes,
                "resource": refresh_token.resource,
            },
        )

    async def load_access_token(self, token: str) -> AccessToken | None:
        row = await self.live(SecretKind.ACCESS, token)
        if row is None:
            return None
        return AccessToken(
            token=token,
            client_id=row.details["client_id"],
            scopes=row.details["scopes"],
            expires_at=int(row.expires_at.timestamp()),
            resource=row.details.get("resource") or self.resource_url,
            subject=str(row.grant_id),
        )

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        """Revoking either token ends the grant, as disconnecting a client means to."""
        if token.subject:
            await self.grants.revoke(uuid.UUID(token.subject))

    async def exchange_identity_assertion(
        self, client: OAuthClientInformationFull, params: IdentityAssertionParams
    ) -> OAuthToken:
        """No enterprise identity provider signs people in here: a person consents on the panel."""
        raise TokenError("unsupported_grant_type", "sign in through the panel's consent page")

    async def replace_earlier(self, grant_id: uuid.UUID) -> None:
        """The agent's earlier connection ends once the new one has its tokens, not when the person
        approves: a sign-in that never comes back leaves the working connection as it was."""
        grant = await self.grants.get(grant_id)
        if grant is not None:
            await self.grants.supersede(grant.id, grant.user_id, grant.org_id, grant.client_name)

    async def live(self, kind: SecretKind, secret: str) -> McpSecretModel | None:
        """A secret that has not expired, of a grant nobody revoked."""
        row = await self.secrets.find(kind, secret)
        if row is None:
            return None
        grant = await self.grants.get(row.grant_id)
        return row if grant is not None and grant.live else None

    async def tokens(self, grant_id: uuid.UUID, details: dict[str, Any]) -> OAuthToken:
        access, _ = await self.secrets.issue(SecretKind.ACCESS, grant_id, ACCESS_TOKEN_SECONDS, ACCESS_PREFIX, details)
        refresh, _ = await self.secrets.issue(
            SecretKind.REFRESH, grant_id, REFRESH_TOKEN_SECONDS, REFRESH_PREFIX, details
        )
        return OAuthToken(
            access_token=access,
            token_type="Bearer",
            expires_in=ACCESS_TOKEN_SECONDS,
            scope=" ".join(details["scopes"]),
            refresh_token=refresh,
        )
