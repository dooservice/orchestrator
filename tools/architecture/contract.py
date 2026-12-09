"""Import-linter contracts for the feature modules: what another module may see of one."""

from __future__ import annotations

from dataclasses import dataclass

import grimp
from importlinter import Contract, ContractCheck, fields, output
from importlinter.application import contract_utils


@dataclass(frozen=True)
class IllegalImport:
    importer: str
    imported: str
    line_numbers: tuple[int, ...]


class ModuleName:
    """Where a dotted name sits under the container: its feature module and the file in it."""

    def __init__(self, graph: grimp.ImportGraph, container: str, name: str) -> None:
        inside = name.startswith(container + ".")
        parts = name.removeprefix(container + ".").split(".") if inside else []
        self.module = parts[0] if parts else ""
        self.file = parts[1] if len(parts) > 1 else ""
        self.feature = inside and graph.find_children(f"{container}.{self.module}") != set()


class ModuleImportsContract(Contract):
    """Shared by the contracts below: judge every import from one feature module into another."""

    container = fields.StringField()
    ignore_imports = fields.SetField(subfield=fields.ImportExpressionField(), required=False)
    unmatched_ignore_imports_alerting = fields.EnumField(
        contract_utils.AlertLevel, default=contract_utils.AlertLevel.ERROR
    )
    heading = ""

    @classmethod
    def _get_field_names(cls) -> list[str]:
        """Import-linter reads only the class's own fields; these are shared with subclasses."""
        names = [name for kind in reversed(cls.__mro__) for name, value in vars(kind).items()]
        return [name for name in dict.fromkeys(names) if isinstance(getattr(cls, name), fields.Field)]

    def check(self, graph: grimp.ImportGraph, verbose: bool) -> ContractCheck:
        removal = contract_utils.remove_ignored_imports_and_report(
            graph=graph,
            ignore_imports=self.ignore_imports,  # pyright: ignore[reportArgumentType]
            unmatched_alerting=self.unmatched_ignore_imports_alerting,  # pyright: ignore[reportArgumentType]
        )
        container: str = self.container  # pyright: ignore[reportAssignmentType]
        illegal: list[IllegalImport] = []
        for importer in sorted(graph.modules):
            source = ModuleName(graph, container, importer)
            if not source.feature:
                continue
            for imported in sorted(graph.find_modules_directly_imported_by(importer)):
                target = ModuleName(graph, container, imported)
                if target.feature and not self.allowed(source, target):
                    details = graph.get_import_details(importer=importer, imported=imported)
                    lines = tuple(detail["line_number"] for detail in details)
                    illegal.append(IllegalImport(importer, imported, lines))
        return ContractCheck(
            kept=not illegal,
            warnings=list(removal.warnings),
            ignored_import_count=removal.ignored_import_count,
            metadata={"illegal_imports": illegal},
        )

    def allowed(self, source: ModuleName, target: ModuleName) -> bool:
        raise NotImplementedError

    def render_broken_contract(self, check: ContractCheck) -> None:
        illegal: list[IllegalImport] = check.metadata["illegal_imports"]
        output.print_error(f"{len(illegal)} {self.heading}:", bold=False)
        output.new_line()
        for found in illegal:
            lines = ", ".join(str(number) for number in found.line_numbers)
            output.print_error(f"- {found.importer} -> {found.imported} (l.{lines})", bold=False)
        output.new_line()


class PublicSurfaceContract(ModuleImportsContract):
    """A package under `container` may import another one only through its `public` files.

    Code outside the container (the application, the command line) and the container's own
    loose modules (the registry) are the wiring and stay free.
    """

    type_name = "public_surface"

    public = fields.SetField(subfield=fields.StringField())
    heading = "imports reach past another module's public files"

    def allowed(self, source: ModuleName, target: ModuleName) -> bool:
        public: set[str] = self.public  # pyright: ignore[reportAssignmentType]
        return target.module == source.module or target.file in public


class VocabularyContract(ModuleImportsContract):
    """The `files` of every package under `container` are its vocabulary: values, errors,
    events, constants and port protocols. They import from the container nothing but
    vocabulary, so depending on a module's vocabulary never pulls its behaviour and never
    closes an import cycle.
    """

    type_name = "vocabulary"

    files = fields.SetField(subfield=fields.StringField())
    heading = "vocabulary files import behaviour"

    def allowed(self, source: ModuleName, target: ModuleName) -> bool:
        vocabulary: set[str] = self.files  # pyright: ignore[reportAssignmentType]
        return source.file not in vocabulary or target.file in vocabulary
