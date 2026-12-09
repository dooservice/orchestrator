"""The interface every cloud provider is reduced to.

Nothing here deletes a machine: the account belongs to the customer, and so does that decision.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import ClassVar

import httpx

from ..domain import CloudCatalog, CloudName, CloudServer, Machine
from ..errors import CloudRejectedError
from .constants import MINIMUM_MEMORY_GB, REQUEST_TIMEOUT


class Cloud(ABC):
    """One HTTP client per call rather than a pooled one, which would keep using a key after it is replaced."""

    name: ClassVar[CloudName]
    base_url: ClassVar[str]

    def __init__(self, token: str) -> None:
        self.token = token

    @abstractmethod
    async def catalog(self) -> CloudCatalog: ...

    @abstractmethod
    async def create(self, name: str, region: str, size: str, user_data: str) -> Machine: ...

    @abstractmethod
    async def fetch(self, provider_id: str) -> Machine | None: ...

    @abstractmethod
    async def servers(self) -> list[CloudServer]: ...

    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}", "Accept": "application/json"}

    async def request(self, method: str, path: str, payload: dict | None = None) -> dict:
        async with httpx.AsyncClient(base_url=self.base_url, headers=self.headers(), timeout=REQUEST_TIMEOUT) as client:
            try:
                response = await client.request(method, path, json=payload)
            except httpx.HTTPError as error:
                raise CloudRejectedError(self.name, str(error)) from error
        if response.status_code >= 400:
            raise CloudRejectedError(self.name, self.reason(response))
        if not response.content:
            return {}
        return response.json()

    def reason(self, response: httpx.Response) -> str:
        """Providers wrap messages differently and some answer in plain text, so the raw body is the fallback."""
        try:
            body = response.json()
        except ValueError:
            return response.text[:200] or f"HTTP {response.status_code}"
        if isinstance(body, dict):
            error = body.get("error")
            if isinstance(error, dict):
                return str(error.get("message", error))
            if isinstance(error, str):
                return error
            if "message" in body:
                return str(body["message"])
        return str(body)[:200]

    @staticmethod
    def usable(memory_gb: float) -> bool:
        return memory_gb >= MINIMUM_MEMORY_GB
