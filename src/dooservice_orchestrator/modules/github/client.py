from __future__ import annotations

import base64
import hashlib
from typing import Any
from urllib.parse import urlencode

import httpx

from .constants import GITHUB_API_URL, GITHUB_OAUTH_URL
from .paths import GitHubPath


class GitHubApiClient:
    def __init__(self, client_id: str, client_secret: str) -> None:
        self.client_id = client_id
        self.client_secret = client_secret

    def authorize_url(self, redirect_uri: str, scope: str, state: str, verifier: str) -> str:
        """With a PKCE challenge, so a code stolen on its way back is worth nothing alone."""
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        params = {
            "client_id": self.client_id,
            "redirect_uri": redirect_uri,
            "scope": scope,
            "state": state,
            "allow_signup": "true",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        return f"{GITHUB_OAUTH_URL}/authorize?{urlencode(params)}"

    async def exchange_code(self, code: str, redirect_uri: str, verifier: str) -> dict:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{GITHUB_OAUTH_URL}/access_token",
                headers={"Accept": "application/json"},
                data={
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "code": code,
                    "redirect_uri": redirect_uri,
                    "code_verifier": verifier,
                },
                timeout=10.0,
            )
            response.raise_for_status()
            return response.json()

    async def revoke_token(self, access_token: str) -> None:
        try:
            async with httpx.AsyncClient() as client:
                await client.request(
                    "DELETE",
                    f"{GITHUB_API_URL}/applications/{self.client_id}/grant",
                    auth=(self.client_id, self.client_secret),
                    headers={"Accept": "application/vnd.github+json"},
                    json={"access_token": access_token},
                    timeout=10.0,
                )
        except httpx.HTTPError:
            return

    async def get_user(self, token: str) -> dict:
        return await self.get_json(token, "/user")

    async def list_orgs(self, token: str) -> list[dict]:
        return await self.get_json(token, "/user/orgs", params={"per_page": 100})

    async def list_repos(self, token: str, owner: str | None = None, pages: int = 10) -> list[dict]:
        """Most recently updated first, up to `pages` pages of 100."""
        repos: list[dict] = []
        for page in range(1, pages + 1):
            listed: list[dict] = await self.get_json(
                token,
                "/user/repos",
                params={
                    "per_page": 100,
                    "page": page,
                    "affiliation": "owner,collaborator,organization_member",
                    "sort": "updated",
                },
            )
            repos.extend(listed)
            if len(listed) < 100:
                break
        if owner:
            repos = [repo for repo in repos if repo.get("owner", {}).get("login", "").lower() == owner.lower()]
        return repos

    async def search_repos(self, token: str, words: str, owners: list[str]) -> list[dict]:
        """Search reaches what `/user/repos` leaves out, such as forks and repositories beyond its limit."""
        query = " ".join([words, "in:name", "fork:true", *(f"user:{owner}" for owner in owners)])
        found = await self.get_json(token, "/search/repositories", params={"q": query, "per_page": 50})
        return list(found.get("items", []))

    async def find_repo(self, token: str, repo_full_name: str) -> dict | None:
        """An empty token asks anonymously; None when GitHub does not show the repository."""
        headers = self.headers(token) if token else {"Accept": "application/vnd.github+json"}
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{GITHUB_API_URL}/repos/{GitHubPath.repo(repo_full_name)}", headers=headers, timeout=10.0
            )
        return response.json() if response.status_code == httpx.codes.OK else None

    async def list_branches(self, token: str, repo_full_name: str) -> list[str]:
        data = await self.get_json(
            token, f"/repos/{GitHubPath.repo(repo_full_name)}/branches", params={"per_page": 100}
        )
        return [branch["name"] for branch in data]

    async def read_gitmodules(self, token: str, repo_full_name: str, ref: str) -> str:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{GITHUB_API_URL}/repos/{GitHubPath.repo(repo_full_name)}/contents/.gitmodules",
                headers=self.headers(token),
                params={"ref": ref} if ref else None,
                timeout=10.0,
            )
            if response.status_code == 404:
                return ""
            response.raise_for_status()
            return base64.b64decode(response.json()["content"]).decode()

    async def create_repo(self, token: str, name: str, owner: str | None, private: bool, description: str) -> dict:
        url = f"{GITHUB_API_URL}/user/repos" if not owner else f"{GITHUB_API_URL}/orgs/{owner}/repos"
        async with httpx.AsyncClient() as client:
            response = await client.post(
                url,
                headers=self.headers(token),
                json={"name": name, "private": private, "auto_init": True, "description": description},
                timeout=15.0,
            )
            response.raise_for_status()
            return response.json()

    async def gitlink(self, token: str, repo_full_name: str, branch: str, path: str) -> str:
        try:
            found = await self.get_json(
                token, f"/repos/{GitHubPath.repo(repo_full_name)}/contents/{GitHubPath.file(path)}", {"ref": branch}
            )
        except httpx.HTTPStatusError as error:
            if error.response.status_code == httpx.codes.NOT_FOUND:
                return ""
            raise
        return found.get("sha", "") if isinstance(found, dict) and found.get("type") == "submodule" else ""

    async def get_branch_sha(self, token: str, repo_full_name: str, branch: str) -> str:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{GITHUB_API_URL}/repos/{GitHubPath.repo(repo_full_name)}/git/refs/heads/{GitHubPath.branch(branch)}",
                headers=self.headers(token),
                timeout=10.0,
            )
            response.raise_for_status()
            return response.json()["object"]["sha"]

    async def create_branch_from(self, token: str, repo_full_name: str, new_branch: str, source_branch: str) -> None:
        sha = await self.get_branch_sha(token, repo_full_name, source_branch)
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{GITHUB_API_URL}/repos/{GitHubPath.repo(repo_full_name)}/git/refs",
                headers=self.headers(token),
                json={"ref": f"refs/heads/{GitHubPath.branch(new_branch)}", "sha": sha},
                timeout=10.0,
            )
            if response.status_code == 422 and "already exists" in response.text.lower():
                return
            response.raise_for_status()

    async def declare_submodule(
        self,
        token: str,
        repo_full_name: str,
        branch: str,
        path: str,
        submodule_url: str,
        submodule_sha: str,
        gitmodules: str,
    ) -> str:
        """Add a submodule in one commit, as `git submodule add` does.

        A submodule is a `.gitmodules` entry plus a mode-160000 gitlink; both are written
        through the API, without cloning or pushing from a server.
        """
        head = await self.get_branch_sha(token, repo_full_name, branch)
        commit = await self.get_json(token, f"/repos/{GitHubPath.repo(repo_full_name)}/git/commits/{head}")
        blob = await self.post_json(
            token, f"/repos/{GitHubPath.repo(repo_full_name)}/git/blobs", {"content": gitmodules, "encoding": "utf-8"}
        )
        tree = await self.post_json(
            token,
            f"/repos/{GitHubPath.repo(repo_full_name)}/git/trees",
            {
                "base_tree": commit["tree"]["sha"],
                "tree": [
                    {"path": ".gitmodules", "mode": "100644", "type": "blob", "sha": blob["sha"]},
                    {"path": path, "mode": "160000", "type": "commit", "sha": submodule_sha},
                ],
            },
        )
        made = await self.post_json(
            token,
            f"/repos/{GitHubPath.repo(repo_full_name)}/git/commits",
            {"message": f"Add submodule {path}\n\n{submodule_url}", "tree": tree["sha"], "parents": [head]},
        )
        await self.patch_json(
            token,
            f"/repos/{GitHubPath.repo(repo_full_name)}/git/refs/heads/{GitHubPath.branch(branch)}",
            {"sha": made["sha"]},
        )
        return made["sha"]

    async def point_submodules(
        self, token: str, repo_full_name: str, branch: str, moves: dict[str, str], message: str
    ) -> str:
        head = await self.get_branch_sha(token, repo_full_name, branch)
        commit = await self.get_json(token, f"/repos/{GitHubPath.repo(repo_full_name)}/git/commits/{head}")
        tree = await self.post_json(
            token,
            f"/repos/{GitHubPath.repo(repo_full_name)}/git/trees",
            {
                "base_tree": commit["tree"]["sha"],
                "tree": [{"path": path, "mode": "160000", "type": "commit", "sha": sha} for path, sha in moves.items()],
            },
        )
        made = await self.post_json(
            token,
            f"/repos/{GitHubPath.repo(repo_full_name)}/git/commits",
            {"message": message, "tree": tree["sha"], "parents": [head]},
        )
        await self.patch_json(
            token,
            f"/repos/{GitHubPath.repo(repo_full_name)}/git/refs/heads/{GitHubPath.branch(branch)}",
            {"sha": made["sha"]},
        )
        return made["sha"]

    async def undeclare_submodule(
        self, token: str, repo_full_name: str, branch: str, path: str, gitmodules: str
    ) -> str:
        """`.gitmodules` is rewritten, or deleted when empty; the gitlink is removed by naming it with no sha."""
        head = await self.get_branch_sha(token, repo_full_name, branch)
        commit = await self.get_json(token, f"/repos/{GitHubPath.repo(repo_full_name)}/git/commits/{head}")
        entries: list[dict] = [{"path": path, "mode": "160000", "type": "commit", "sha": None}]
        if gitmodules:
            blob = await self.post_json(
                token,
                f"/repos/{GitHubPath.repo(repo_full_name)}/git/blobs",
                {"content": gitmodules, "encoding": "utf-8"},
            )
            entries.append({"path": ".gitmodules", "mode": "100644", "type": "blob", "sha": blob["sha"]})
        else:
            entries.append({"path": ".gitmodules", "mode": "100644", "type": "blob", "sha": None})
        tree = await self.post_json(
            token,
            f"/repos/{GitHubPath.repo(repo_full_name)}/git/trees",
            {"base_tree": commit["tree"]["sha"], "tree": entries},
        )
        made = await self.post_json(
            token,
            f"/repos/{GitHubPath.repo(repo_full_name)}/git/commits",
            {"message": f"Remove submodule {path}", "tree": tree["sha"], "parents": [head]},
        )
        await self.patch_json(
            token,
            f"/repos/{GitHubPath.repo(repo_full_name)}/git/refs/heads/{GitHubPath.branch(branch)}",
            {"sha": made["sha"]},
        )
        return made["sha"]

    async def add_deploy_key(
        self, token: str, repo_full_name: str, title: str, public_key: str, read_only: bool = True
    ) -> int:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{GITHUB_API_URL}/repos/{GitHubPath.repo(repo_full_name)}/keys",
                headers=self.headers(token),
                json={"title": title, "key": public_key, "read_only": read_only},
                timeout=10.0,
            )
            response.raise_for_status()
            return response.json()["id"]

    async def find_deploy_key(self, token: str, repo_full_name: str, public_key: str) -> int:
        """Matched by type and key material, not by title, which whoever pastes the key chooses."""
        wanted = " ".join(public_key.split()[:2])
        if not wanted:
            return 0
        keys = await self.get_json(token, f"/repos/{GitHubPath.repo(repo_full_name)}/keys", params={"per_page": 100})
        for key in keys:
            if " ".join(str(key.get("key", "")).split()[:2]) == wanted:
                return int(key["id"])
        return 0

    async def delete_deploy_key(self, token: str, repo_full_name: str, key_id: int) -> None:
        async with httpx.AsyncClient() as client:
            await client.delete(
                f"{GITHUB_API_URL}/repos/{GitHubPath.repo(repo_full_name)}/keys/{key_id}",
                headers=self.headers(token),
                timeout=10.0,
            )

    async def create_webhook(self, token: str, repo_full_name: str, webhook_url: str, secret: str) -> int:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{GITHUB_API_URL}/repos/{GitHubPath.repo(repo_full_name)}/hooks",
                headers=self.headers(token),
                json={
                    "name": "web",
                    "active": True,
                    "events": ["push"],
                    "config": {
                        "url": webhook_url,
                        "content_type": "json",
                        "secret": secret,
                        "insecure_ssl": "0",
                    },
                },
                timeout=10.0,
            )
            response.raise_for_status()
            return response.json()["id"]

    async def delete_webhook(self, token: str, repo_full_name: str, hook_id: int) -> None:
        async with httpx.AsyncClient() as client:
            await client.delete(
                f"{GITHUB_API_URL}/repos/{GitHubPath.repo(repo_full_name)}/hooks/{hook_id}",
                headers=self.headers(token),
                timeout=10.0,
            )

    async def find_commit(self, token: str, repo_full_name: str, sha: str) -> dict | None:
        return await self.found(token, f"/repos/{GitHubPath.repo(repo_full_name)}/commits/{sha}")

    async def compare(self, token: str, repo_full_name: str, base: str, head: str) -> dict | None:
        """Oldest commit first; None when either commit is gone."""
        return await self.found(token, f"/repos/{GitHubPath.repo(repo_full_name)}/compare/{base}...{head}")

    async def found(self, token: str, path: str) -> dict | None:
        async with httpx.AsyncClient() as client:
            response = await client.get(f"{GITHUB_API_URL}{path}", headers=self.headers(token), timeout=10.0)
        if response.status_code in (httpx.codes.NOT_FOUND, httpx.codes.UNPROCESSABLE_ENTITY):
            return None
        response.raise_for_status()
        return response.json()

    def headers(self, token: str) -> dict:
        return {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    async def post_json(self, token: str, path: str, payload: dict) -> Any:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{GITHUB_API_URL}{path}", headers=self.headers(token), json=payload, timeout=15.0
            )
            response.raise_for_status()
            return response.json()

    async def patch_json(self, token: str, path: str, payload: dict) -> Any:
        async with httpx.AsyncClient() as client:
            response = await client.patch(
                f"{GITHUB_API_URL}{path}", headers=self.headers(token), json=payload, timeout=15.0
            )
            response.raise_for_status()
            return response.json()

    async def get_json(self, token: str, path: str, params: dict | None = None) -> Any:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{GITHUB_API_URL}{path}", headers=self.headers(token), params=params, timeout=10.0
            )
            response.raise_for_status()
            return response.json()
