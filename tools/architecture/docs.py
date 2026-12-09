"""docs/MODULES.md and the generated part of docs/ARCHITECTURE.md, rendered from the code.

The module registry gives the modules in boot order with their ports, events, sections and
tables; the import graph gives what each one imports of the others; the import-linter
contracts in pyproject.toml say what that may be. A test fails when the committed files
differ from what this renders, so the documents cannot drift from the code.
"""

from __future__ import annotations

from dataclasses import dataclass
import importlib
import importlib.util
import inspect
from pathlib import Path
import tomllib
from typing import Any

from dooservice_kernel.registry import Module, ModuleRegistry
import grimp
from tortoise.models import Model

from dooservice_orchestrator.modules.registry import OrchestratorModules

from .constants import (
    API_FILE,
    ARCHITECTURE_DOC,
    BEGIN_MARK,
    CONTAINER,
    END_MARK,
    EVENTS_FILE,
    MODULES_DOC,
    NOTHING,
    PUBLIC_SURFACE_TYPE,
    REPOSITORY,
    ROOT_PACKAGE,
    VOCABULARY_TYPE,
)


class Contracts:
    """The import-linter settings in pyproject.toml."""

    def __init__(self) -> None:
        with (REPOSITORY / "pyproject.toml").open("rb") as file:
            self.listed: list[dict[str, Any]] = tomllib.load(file)["tool"]["importlinter"]["contracts"]

    def of_type(self, kind: str) -> dict[str, Any]:
        return next(contract for contract in self.listed if contract["type"] == kind)

    @property
    def public(self) -> list[str]:
        return sorted(self.of_type(PUBLIC_SURFACE_TYPE)["public"])

    @property
    def vocabulary(self) -> list[str]:
        return sorted(self.of_type(VOCABULARY_TYPE)["files"])

    def exceptions(self, contract: dict[str, Any]) -> list[str]:
        """The ignored imports a contract still lists, without the acyclic contract's
        standing rule that vocabulary closes no cycle."""
        vocabulary = {f"{CONTAINER}.*.{name}" for name in self.vocabulary}
        ignored = contract.get("ignore_imports", [])
        return [line for line in ignored if line.split(" -> ")[-1] not in vocabulary]


@dataclass(frozen=True)
class ModuleFacts:
    name: str
    summary: str
    api: list[str]
    provides: list[str]
    requires: list[str]
    publishes: list[str]
    consumes: list[str]
    sections: list[str]
    tables: list[str]
    uses: list[str]
    names: list[str]


class ModuleReader:
    """What one registered module is made of, read from its code."""

    def __init__(self, graph: grimp.ImportGraph, vocabulary: list[str]) -> None:
        self.graph = graph
        self.vocabulary = set(vocabulary)

    def read(self, module: Module) -> ModuleFacts:
        package = f"{CONTAINER}.{module.name}"
        uses, names = self.dependencies(package)
        return ModuleFacts(
            name=module.name,
            summary=self.summary(package),
            api=sorted(getattr(self.loaded(f"{package}.{API_FILE}"), "__all__", [])),
            provides=sorted(kind.__name__ for kind in module.provides),
            requires=sorted(kind.__name__ for kind in module.requires),
            publishes=self.events(package),
            consumes=sorted(kind.__name__ for kind in module.subscriptions()),
            sections=sorted(getattr(kind, "section", kind.__name__) for kind in module.config_sections),
            tables=sorted(table for path in module.orm_model_modules for table in self.tables(path)),
            uses=uses,
            names=names,
        )

    @staticmethod
    def loaded(path: str) -> object | None:
        return importlib.import_module(path) if importlib.util.find_spec(path) is not None else None

    @staticmethod
    def summary(package: str) -> str:
        text = inspect.cleandoc(importlib.import_module(package).__doc__ or "")
        return " ".join(text.split("\n\n")[0].split())

    def events(self, package: str) -> list[str]:
        declared = self.loaded(f"{package}.{EVENTS_FILE}")
        if declared is None:
            return []
        return sorted(
            name
            for name, value in vars(declared).items()
            if inspect.isclass(value) and value.__module__ == f"{package}.{EVENTS_FILE}"
        )

    @staticmethod
    def tables(path: str) -> list[str]:
        loaded = importlib.import_module(path)
        return [
            value._meta.db_table
            for value in vars(loaded).values()
            if inspect.isclass(value) and issubclass(value, Model) and value.__module__ == path
        ]

    def dependencies(self, package: str) -> tuple[list[str], list[str]]:
        """The modules whose behaviour this one imports, and those it only names through
        their vocabulary."""
        behaviour: set[str] = set()
        vocabulary: set[str] = set()
        for importer in self.graph.find_descendants(package) | {package}:
            for imported in self.graph.find_modules_directly_imported_by(importer):
                parts = imported.removeprefix(f"{CONTAINER}.").split(".")
                if not imported.startswith(f"{CONTAINER}.") or len(parts) < 2 or imported.startswith(f"{package}."):
                    continue
                (vocabulary if parts[1] in self.vocabulary else behaviour).add(parts[0])
        return sorted(behaviour), sorted(vocabulary - behaviour)


class Layers:
    """Modules grouped so that each one's behaviour imports come only from earlier groups;
    the acyclic contract is what makes this possible."""

    def __init__(self, facts: list[ModuleFacts]) -> None:
        self.facts = facts

    def ordered(self) -> list[list[str]]:
        uses = {fact.name: set(fact.uses) for fact in self.facts}
        placed: set[str] = set()
        layers: list[list[str]] = []
        while len(placed) < len(uses):
            ready = sorted(name for name, needs in uses.items() if name not in placed and needs <= placed)
            if not ready:
                raise ValueError("the modules' imports form a cycle; run lint-imports")
            layers.append(ready)
            placed |= set(ready)
        return layers


class Markdown:
    @staticmethod
    def names(items: list[str]) -> str:
        return ", ".join(f"`{item}`" for item in items) if items else NOTHING

    @staticmethod
    def plain(items: list[str]) -> str:
        return ", ".join(items) if items else NOTHING


class ArchitectureDocs:
    def __init__(self) -> None:
        self.contracts = Contracts()
        graph = grimp.build_graph(ROOT_PACKAGE, cache_dir=None)
        reader = ModuleReader(graph, self.contracts.vocabulary)
        modules = ModuleRegistry(OrchestratorModules.enabled_modules()).modules
        self.facts = [reader.read(module) for module in modules]

    def modules_document(self) -> str:
        lines = [
            "# Modules",
            "",
            "Generated by `uv run python -m tools.architecture` from the module registry and the",
            "import graph; change the code, not this file. In boot order.",
            "",
            "| Module | Responsibility | Tables |",
            "|---|---|---|",
        ]
        lines += [
            f"| [{fact.name}](#{fact.name}) | {fact.summary} | {Markdown.plain(fact.tables)} |" for fact in self.facts
        ]
        for fact in self.facts:
            lines += [
                "",
                f"## {fact.name}",
                "",
                f"- **api.py**: {Markdown.names(fact.api)}",
                f"- **Provides**: {Markdown.names(fact.provides)}",
                f"- **Requires**: {Markdown.names(fact.requires)}",
                f"- **Publishes**: {Markdown.names(fact.publishes)}",
                f"- **Consumes**: {Markdown.names(fact.consumes)}",
                f"- **Config**: {Markdown.names([f'[{section}]' for section in fact.sections])}",
                f"- **Uses the api of**: {Markdown.plain(fact.uses)}",
                f"- **Names only the vocabulary of**: {Markdown.plain(fact.names)}",
            ]
        return "\n".join(lines) + "\n"

    def boundaries(self) -> str:
        public = Markdown.names(self.contracts.public)
        vocabulary = Markdown.names(self.contracts.vocabulary)
        lines = [
            BEGIN_MARK,
            "",
            "## Boundaries between modules",
            "",
            "`make imports` (part of `make check`) runs the import-linter contracts in `pyproject.toml`:",
            "",
        ]
        for contract in self.contracts.listed:
            lines.append(f"- **{contract['name']}** (`{contract['type']}`)")
        lines += [
            "",
            f"Another module may import only a module's {public}.",
            f"Of those, {vocabulary} are its vocabulary: values, errors, events, constants and port",
            "protocols, which import no behaviour, so naming them never closes an import cycle.",
            "",
        ]
        exceptions = [line for contract in self.contracts.listed for line in self.contracts.exceptions(contract)]
        lines.append("Imports the contracts still excuse:")
        lines.append("")
        lines += [f"- `{line}`" for line in exceptions] or ["- none"]
        lines += [
            "",
            "### Layers",
            "",
            "Each module uses the api of modules in earlier layers only:",
            "",
        ]
        lines += [f"{number}. {', '.join(layer)}" for number, layer in enumerate(Layers(self.facts).ordered(), start=1)]
        lines += ["", END_MARK]
        return "\n".join(lines)

    def architecture_document(self) -> str:
        current = ARCHITECTURE_DOC.read_text()
        before, _, rest = current.partition(BEGIN_MARK)
        _, _, after = rest.partition(END_MARK)
        return before + self.boundaries() + after

    def rendered(self) -> dict[Path, str]:
        return {MODULES_DOC: self.modules_document(), ARCHITECTURE_DOC: self.architecture_document()}

    def stale(self) -> list[Path]:
        """The documents whose committed text differs from what the code renders."""
        return [path for path, text in self.rendered().items() if path.read_text() != text]

    def write(self) -> None:
        for path, text in self.rendered().items():
            path.write_text(text)
