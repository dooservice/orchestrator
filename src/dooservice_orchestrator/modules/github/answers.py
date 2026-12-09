"""GitHub's answers about a repository's history.

A failed answer is None, never an error. What GitHub did not have is not asked again for
an hour, so a list showing a vanished commit does not wait on GitHub every time.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
import logging
import time

import httpx

from .constants import UNANSWERED_SECONDS

log = logging.getLogger(__name__)


class GitHubAnswers:
    def __init__(self) -> None:
        self.unanswered: dict[str, float] = {}

    async def asked(self, key: str, call: Callable[[], Awaitable[dict | None]]) -> dict | None:
        if time.monotonic() - self.unanswered.get(key, float("-inf")) < UNANSWERED_SECONDS:
            return None
        try:
            answer = await call()
        except httpx.HTTPError as error:
            log.warning("GitHub did not describe a commit: %s", error)
            answer = None
        if answer is None:
            self.unanswered[key] = time.monotonic()
        return answer
