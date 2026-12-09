from __future__ import annotations

from datetime import UTC, datetime
import uuid

from dooservice_git import Repo
from tortoise.transactions import in_transaction

from .domain import ProjectRepo, Submodule, SubmoduleId, SubmoduleState
from .errors import SubmoduleNotFoundError
from .models import RepoKeyModel, SubmoduleModel


class SubmoduleRepository:
    @staticmethod
    async def of_environment(environment_id: str) -> list[Submodule]:
        models = await SubmoduleModel.filter(environment_id=environment_id).order_by("path")
        return [model.to_struct() for model in models]

    @staticmethod
    async def get(environment_id: str, submodule_id: SubmoduleId) -> Submodule:
        model = await SubmoduleModel.get_or_none(id=submodule_id, environment_id=environment_id)
        if model is None:
            raise SubmoduleNotFoundError(str(submodule_id))
        return model.to_struct()

    @staticmethod
    async def replace(project_id: uuid.UUID, environment_id: str, reported: list[dict]) -> None:
        now = datetime.now(UTC)
        async with in_transaction():
            await SubmoduleModel.filter(environment_id=environment_id).delete()
            for entry in reported:
                repo = Repo.of(str(entry.get("url", "")))
                if repo is None or not entry.get("path"):
                    continue
                await SubmoduleModel.create(
                    project_id=project_id,
                    environment_id=environment_id,
                    repo_url=repo.https,
                    path=entry["path"],
                    branch=entry.get("branch", ""),
                    commit_sha=entry.get("commit", ""),
                    state=SubmoduleState.LOADED if entry.get("checked_out") else SubmoduleState.MISSING,
                    synced_at=now,
                )

    @staticmethod
    async def forget_environment(environment_id: str) -> None:
        await SubmoduleModel.filter(environment_id=environment_id).delete()

    @staticmethod
    async def forget_project(project_id: uuid.UUID) -> None:
        await SubmoduleModel.filter(project_id=project_id).delete()

    @staticmethod
    async def forget_projects_except(existing: frozenset[uuid.UUID]) -> None:
        await SubmoduleModel.exclude(project_id__in=list(existing)).delete()


class ProjectRepoRepository:
    @staticmethod
    async def find(project_id: uuid.UUID, repo: Repo) -> ProjectRepo | None:
        model = await RepoKeyModel.get_or_none(project_id=project_id, repo_url=repo.https)
        return model.to_struct() if model else None

    @staticmethod
    async def of_project(project_id: uuid.UUID) -> dict[str, ProjectRepo]:
        models = await RepoKeyModel.filter(project_id=project_id)
        return {model.repo_url: model.to_struct() for model in models}

    @staticmethod
    async def seen(project_id: uuid.UUID, repo: Repo, private: bool, admin: bool) -> ProjectRepo:
        model, _ = await RepoKeyModel.update_or_create(
            project_id=project_id,
            repo_url=repo.https,
            defaults={"private": private, "admin": admin, "checked_at": datetime.now(UTC)},
        )
        return model.to_struct()

    @staticmethod
    async def keyed(project_id: uuid.UUID, repo: Repo, public_key: str, deploy_key_id: int | None) -> None:
        changes: dict = {"public_key": public_key}
        if deploy_key_id is not None:
            changes |= {"deploy_key_id": deploy_key_id, "authorized_at": datetime.now(UTC)}
        await RepoKeyModel.update_or_create(project_id=project_id, repo_url=repo.https, defaults=changes)

    @staticmethod
    async def authorized(project_id: uuid.UUID, repo: Repo) -> None:
        """The repository opened with its key, so it is in place whoever installed it."""
        await (
            RepoKeyModel.filter(project_id=project_id, repo_url=repo.https, authorized_at__isnull=True)
            .exclude(public_key="")
            .update(authorized_at=datetime.now(UTC))
        )

    @staticmethod
    async def forget(project_id: uuid.UUID, repo: Repo) -> None:
        await RepoKeyModel.filter(project_id=project_id, repo_url=repo.https).delete()

    @staticmethod
    async def gone(project_id: uuid.UUID, repo: Repo) -> None:
        await RepoKeyModel.filter(project_id=project_id, repo_url=repo.https).update(
            authorized_at=None, deploy_key_id=0
        )

    @staticmethod
    async def forget_project(project_id: uuid.UUID) -> None:
        await RepoKeyModel.filter(project_id=project_id).delete()

    @staticmethod
    async def forget_projects_except(existing: frozenset[uuid.UUID]) -> None:
        await RepoKeyModel.exclude(project_id__in=list(existing)).delete()
