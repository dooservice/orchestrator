"""Nothing a module offers another is read off `app.state` by name.

A port is asked for by its type, so a provider that moves is a type error. Read by name
—`app.state.x` or `getattr(app.state, "x")`— it is silence: 24.56.0 shipped one, and the
alerts module stopped seeing the backups of every server.
"""

from __future__ import annotations

import ast
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[2] / "src" / "dooservice_orchestrator"
#: What the kernel itself keeps on `app.state` and modules may still read there.
KERNEL_STATE = frozenset({"registry", "ports", "cookie_signer", "password_hasher"})
#: The application hands the kernel's event bus over as a port; nothing else reads it by name.
HANDED_OVER = {"application.py": frozenset({"events"})}
BY_NAME = frozenset({"getattr", "hasattr", "setattr"})


class StateReads:
    @staticmethod
    def is_app_state(node: ast.expr) -> bool:
        """`app.state`, `request.app.state` or `self.app.state`, not a domain object's `state`."""
        if not isinstance(node, ast.Attribute) or node.attr != "state":
            return False
        owner = node.value
        return (isinstance(owner, ast.Name) and owner.id == "app") or (
            isinstance(owner, ast.Attribute) and owner.attr == "app"
        )

    @classmethod
    def of(cls, tree: ast.Module) -> list[str]:
        found: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and cls.is_app_state(node.value) and node.attr not in KERNEL_STATE:
                found.append(node.attr)
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in BY_NAME
                and node.args
                and cls.is_app_state(node.args[0])
            ):
                found.append(f"{node.func.id}(…state…)")
        return found


def test_no_module_reads_a_port_off_app_state() -> None:
    reads = {
        str(path.relative_to(SOURCE)): StateReads.of(ast.parse(path.read_text()))
        for path in SOURCE.rglob("*.py")
        if "migrations" not in path.parts
    }

    unexpected = {
        path: [name for name in names if name not in HANDED_OVER.get(path, ())] for path, names in reads.items()
    }

    assert {path: names for path, names in unexpected.items() if names} == {}
