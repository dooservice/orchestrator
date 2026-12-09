from __future__ import annotations

from dooservice_orchestrator.modules.projects.domain import RepoCommit

from .models import GitHubCommitModel


class CommitShapes:
    @staticmethod
    def from_push(pushed: dict) -> RepoCommit:
        author = pushed.get("author") or {}
        login = author.get("username", "")
        return RepoCommit(
            sha=pushed.get("id", ""),
            message=pushed.get("message", ""),
            author_name=author.get("name", ""),
            author_login=login,
            avatar_url=f"https://github.com/{login}.png?size=64" if login else "",
            url=pushed.get("url", ""),
            committed_at=pushed.get("timestamp", ""),
        )

    @staticmethod
    def from_api(described: dict) -> RepoCommit:
        commit = described.get("commit") or {}
        author = described.get("author") or {}
        return RepoCommit(
            sha=described.get("sha", ""),
            message=commit.get("message", ""),
            author_name=(commit.get("author") or {}).get("name", ""),
            author_login=author.get("login", ""),
            avatar_url=author.get("avatar_url", ""),
            url=described.get("html_url", ""),
            committed_at=(commit.get("author") or {}).get("date", ""),
        )

    @staticmethod
    def struct(row: GitHubCommitModel) -> RepoCommit:
        return RepoCommit(
            sha=row.sha,
            message=row.message,
            author_name=row.author_name,
            author_login=row.author_login,
            avatar_url=row.avatar_url,
            url=row.url,
            committed_at=row.committed_at,
        )

    @staticmethod
    async def keep(repo_full_name: str, commit: RepoCommit) -> GitHubCommitModel:
        """The first description of a commit stays, whatever comes later."""
        row, _ = await GitHubCommitModel.get_or_create(
            repo_full_name=repo_full_name,
            sha=commit.sha,
            defaults={
                "message": commit.message,
                "author_name": commit.author_name,
                "author_login": commit.author_login,
                "avatar_url": commit.avatar_url,
                "url": commit.url,
                "committed_at": commit.committed_at,
            },
        )
        return row
