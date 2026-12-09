"""A short-lived token that reads exactly the repositories a job names.

The connected account's token opens everything that account can reach, so a compromised
server would carry all of it away. Where the GitHub App is installed, a server gets instead
a read-only token for those repositories that expires within the hour. Where it is not, the
answer is empty and the caller goes on as before.
"""

from __future__ import annotations

import logging
from pathlib import Path
import time

from dooservice_git import Repo
import httpx
import jwt

from .config import GitHubConfig
from .constants import (
    APP_JWT_BACKDATED_SECONDS,
    APP_JWT_SECONDS,
    APP_READ_PERMISSIONS,
    APP_TIMEOUT_SECONDS,
    GITHUB_API_URL,
)

log = logging.getLogger(__name__)


class GitHubAppTokens:
    def __init__(self, config: GitHubConfig, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.app_id = config.app_id
        self.key_file = config.app_private_key_file
        self.transport = transport

    @property
    def configured(self) -> bool:
        return bool(self.app_id and self.key_file)

    def signed(self) -> str:
        now = int(time.time())
        claims = {"iat": now - APP_JWT_BACKDATED_SECONDS, "exp": now + APP_JWT_SECONDS, "iss": self.app_id}
        return jwt.encode(claims, Path(self.key_file).read_text(), algorithm="RS256")

    async def reading(self, repos: list[Repo]) -> str:
        """One token covers one installation, so repositories of several owners get none."""
        owners = {repo.owner for repo in repos}
        if not self.configured or len(owners) != 1 or any(repo.host != "github.com" for repo in repos):
            return ""
        headers = {"Authorization": f"Bearer {self.signed()}", "Accept": "application/vnd.github+json"}
        try:
            async with httpx.AsyncClient(
                base_url=GITHUB_API_URL, headers=headers, timeout=APP_TIMEOUT_SECONDS, transport=self.transport
            ) as client:
                found = await client.get(f"/repos/{repos[0].path}/installation")
                if found.status_code != httpx.codes.OK:
                    return ""
                issued = await client.post(
                    f"/app/installations/{found.json()['id']}/access_tokens",
                    json={"repositories": sorted({repo.name for repo in repos}), "permissions": APP_READ_PERMISSIONS},
                )
                return str(issued.json().get("token", "")) if issued.status_code == httpx.codes.CREATED else ""
        except (httpx.HTTPError, KeyError, ValueError):
            log.warning("GitHub App gave no token for %s", sorted(repo.path for repo in repos), exc_info=True)
            return ""
