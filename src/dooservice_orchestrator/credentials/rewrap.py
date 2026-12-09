"""Sealing every stored credential again under the master key.

Run once after a master key is configured: until then the `v1:` values still depend on
the session secret, and rotating it would make them unreadable.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from tortoise import Tortoise
from tortoise.models import Model

from .tokens import TokenCipher


@dataclass
class Rewrapped:
    moved: dict[str, int] = field(default_factory=dict)
    already: dict[str, int] = field(default_factory=dict)


class Rewrap:
    """Every column a model names in `sealed_columns`, in every app the database holds, so a
    module installed apart has its credentials sealed again too."""

    @staticmethod
    def sealed_columns() -> list[tuple[type[Model], str]]:
        models = [model for app in Tortoise.apps.values() for model in app.values()]
        return [(model, column) for model in models for column in getattr(model, "sealed_columns", ())]

    def __init__(self, cipher: TokenCipher) -> None:
        if cipher.master is None:
            raise ValueError("configure [keys] master first")
        self.cipher = cipher

    async def run(self, apply: bool) -> Rewrapped:
        outcome = Rewrapped()
        for model, column in self.sealed_columns():
            label = f"{model._meta.db_table}.{column}"
            moved = already = 0
            for row in await model.all():
                value = getattr(row, column)
                rewrapped = self.cipher.rewrapped(value)
                if rewrapped == value:
                    already += 1
                    continue
                moved += 1
                if apply:
                    setattr(row, column, rewrapped)
                    await row.save(update_fields=[column])
            outcome.moved[label] = moved
            outcome.already[label] = already
        return outcome
