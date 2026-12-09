from __future__ import annotations

import secrets
import uuid

from .constants import MAX_TITLE_LENGTH, SLUG_BYTES
from .models import StatusPageModel


class StatusPages:
    async def of_agent(self, agent_pk: uuid.UUID) -> StatusPageModel | None:
        return await StatusPageModel.get_or_none(agent_pk=agent_pk)

    async def by_slug(self, slug: str) -> StatusPageModel | None:
        return await StatusPageModel.get_or_none(slug=slug)

    async def turn_on(self, agent_pk: uuid.UUID, title: str) -> StatusPageModel:
        title = title.strip()[:MAX_TITLE_LENGTH]
        page = await self.of_agent(agent_pk)
        if page is None:
            return await StatusPageModel.create(agent_pk=agent_pk, slug=self.new_slug(), title=title)
        page.title = title
        await page.save()
        return page

    async def rotate(self, page: StatusPageModel) -> StatusPageModel:
        page.slug = self.new_slug()
        await page.save()
        return page

    async def turn_off(self, agent_pk: uuid.UUID) -> None:
        await StatusPageModel.filter(agent_pk=agent_pk).delete()

    @staticmethod
    def new_slug() -> str:
        return secrets.token_urlsafe(SLUG_BYTES)
