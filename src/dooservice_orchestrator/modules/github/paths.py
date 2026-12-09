"""Validation of the names that go into GitHub API paths.

A branch, repository or file path ends up in the URL the owner's token is sent to; an
unchecked `../`, `?` or `#` would steer that request to another API endpoint.
"""

from __future__ import annotations

from urllib.parse import quote

from .constants import BRANCH_FORBIDDEN_CHARACTERS, REPO_NAME_CHARACTERS
from .errors import InvalidGitHubNameError


class GitHubPath:
    @staticmethod
    def repo(name: str) -> str:
        owner, slash, repository = name.partition("/")
        valid = (
            slash
            and owner
            and repository
            and set(owner) <= REPO_NAME_CHARACTERS
            and set(repository) <= REPO_NAME_CHARACTERS
            and owner not in {".", ".."}
            and repository not in {".", ".."}
        )
        if not valid:
            raise InvalidGitHubNameError("repository", name)
        return f"{owner}/{repository}"

    @staticmethod
    def branch(name: str) -> str:
        parts = name.split("/")
        valid = (
            name
            and not set(name) & BRANCH_FORBIDDEN_CHARACTERS
            and all(ord(character) > 32 and ord(character) != 127 for character in name)
            and ".." not in name
            and "@{" not in name
            and name != "@"
            and not name.endswith((".lock", "."))
            and all(part and not part.startswith(".") for part in parts)
        )
        if not valid:
            raise InvalidGitHubNameError("branch", name)
        return quote(name, safe="/")

    @staticmethod
    def file(path: str) -> str:
        parts = path.split("/")
        if not path or path.startswith("/") or any(part in {"", ".", ".."} for part in parts):
            raise InvalidGitHubNameError("path", path)
        return quote(path, safe="/")
