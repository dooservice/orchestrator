"""The schema guarantee: the migrations build exactly the schema the models describe, with
the indexes written by hand that the models cannot declare."""

from __future__ import annotations

from pathlib import Path
import re

from dooservice_kernel.constants import MIGRATIONS_TABLE
from tortoise import Tortoise, connections

from dooservice_orchestrator.database.engine import OrchestratorDatabase


def normalize(sql: str) -> str:
    """Compares the set of column definitions, not their punctuation spacing or their
    physical order: `ALTER TABLE ADD COLUMN` appends and spaces its output differently
    from a freshly created table, and `generate_schemas` always emits foreign-key
    columns last. Neither difference says anything about the schema — a missing column,
    a changed type or a dropped constraint still fails."""
    collapsed = re.sub(r"\s+", " ", sql).replace('"', "").strip()
    collapsed = re.sub(r"\s+([,)])", r"\1", collapsed)
    match = re.fullmatch(r"(CREATE TABLE \S+) \((.*)\)", collapsed, flags=re.DOTALL)
    if match is None:
        return collapsed
    return f"{match.group(1)} ({', '.join(sorted(split_definitions(match.group(2))))})"


def split_definitions(body: str) -> list[str]:
    """Splits on the commas that separate column definitions, ignoring those nested in
    a type or a REFERENCES clause."""
    definitions: list[str] = []
    depth = 0
    current = ""
    for character in body:
        match character:
            case "(":
                depth += 1
            case ")":
                depth -= 1
            case "," if depth == 0:
                definitions.append(current.strip())
                current = ""
                continue
        current += character
    definitions.append(current.strip())
    return definitions


async def read_schema() -> dict[str, str]:
    connection = connections.get("default")
    rows = await connection.execute_query_dict(
        "SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL "
        "AND name NOT LIKE 'sqlite_%' AND name != ? ORDER BY name",
        [MIGRATIONS_TABLE],
    )
    return {row["name"]: normalize(row["sql"]) for row in rows}


async def test_a_schema_built_from_the_models_matches_the_migrations(tmp_path: Path) -> None:
    """Tests and a new Postgres database get their schema from the models plus the
    hand-written indexes, never from the migrations; it has to be the same schema."""
    built = OrchestratorDatabase.engine(f"sqlite://{tmp_path}/built.db")
    await built.init()
    await built.create_schemas()
    from_models = await read_schema()
    await built.close()

    migrated_url = f"sqlite://{tmp_path}/migrated.db"
    await OrchestratorDatabase.migrations(migrated_url).upgrade()
    await Tortoise.init(config=OrchestratorDatabase.engine(migrated_url).tortoise_config())
    migrated = await read_schema()
    await connections.close_all()

    assert from_models == migrated
