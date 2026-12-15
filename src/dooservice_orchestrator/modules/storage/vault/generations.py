"""The generations of a vault that keeps filestore files.

A bucket lock and an expiry count from each object's upload, so a copy can only name files
that outlive it. Each environment's files go to a folder of their generation, which begins
every `VAULT_GENERATION_WEEKS` weeks: the first copy of a generation sends every file, the
next ones only those added since. Its files were all uploaded since it began, and the
bucket keeps them `VAULT_GENERATION_SPAN` days longer than a copy, so none is gone before
a copy made on its last day.

Environments begin theirs in different weeks, by their id, so the full uploads of a fleet
spread over every week instead of falling on one.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
import uuid

from ..constants import (
    GENERATION_DATE_FORMAT,
    VAULT_COPIES_FOLDER,
    VAULT_FILES_FOLDER,
    VAULT_GENERATION_WEEKS,
)
from ..domain import Destination


class VaultGenerations:
    @staticmethod
    def began(environment_id: str, day: date) -> date:
        """The Monday the generation of `day` began for this environment."""
        week = (day.toordinal() - 1) // 7
        offset = uuid.UUID(environment_id).int % VAULT_GENERATION_WEEKS
        first = week - (week - offset) % VAULT_GENERATION_WEEKS
        return date.fromordinal(first * 7 + 1)

    @classmethod
    def of(cls, environment_id: str, day: date) -> str:
        return cls.began(environment_id, day).strftime(GENERATION_DATE_FORMAT)

    @classmethod
    def writable(cls, environment_id: str, generation: str, now: datetime) -> bool:
        """Today's, or yesterday's for a backup that crossed midnight as a generation began."""
        today = now.date()
        return generation in (cls.of(environment_id, today), cls.of(environment_id, today - timedelta(days=1)))

    @staticmethod
    def valid(generation: str) -> str:
        """An empty one, or the day one began."""
        if not generation:
            return generation
        if datetime.strptime(generation, GENERATION_DATE_FORMAT).strftime(GENERATION_DATE_FORMAT) != generation:
            raise ValueError("not the day a generation began")
        return generation


class VaultFolders:
    """Where a vault that keeps files puts each object: copies and files in folders of their own,
    each with its lock and expiry rule in the bucket."""

    @staticmethod
    def copy_key(destination: Destination, object_key: str) -> str:
        return f"{VAULT_COPIES_FOLDER}{object_key}" if destination.generations else object_key

    @staticmethod
    def unfoldered(object_key: str) -> str:
        """The key as any other destination has it, starting with the organization."""
        return object_key.removeprefix(VAULT_COPIES_FOLDER)

    @staticmethod
    def files_prefix(org_id: uuid.UUID, project_name: str, environment_name: str, generation: str) -> str:
        return f"{VAULT_FILES_FOLDER}{org_id}/{project_name}/{environment_name}/g{generation}/"

    @staticmethod
    def expirations(destination: Destination) -> dict[str, int]:
        """The days each folder's objects must expire after, by the bucket's lifecycle rules."""
        if destination.generations:
            return {VAULT_COPIES_FOLDER: destination.kept_days, VAULT_FILES_FOLDER: destination.files_kept_days}
        return {"": destination.kept_days}
