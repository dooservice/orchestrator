"""Every code the API answers with, and every one it fails a job with, has its text.

The panel words a refusal from its code, in the reader's language, from dooservice/locales.
A code without a text there reached people as the server's English detail. These read the
locales this repository carries; `tools/check.py --strict` in dooservice/locales keeps the
other languages complete.
"""

from __future__ import annotations

import importlib
import json
from pathlib import Path
import pkgutil

from spica.errors.errors import DomainError
from spica.http.constants import BODY_TOO_LARGE, ORIGIN_NOT_ALLOWED

import dooservice_orchestrator
from dooservice_orchestrator.modules.bus.constants import AGENT_ERROR, AGENT_OFFLINE
from dooservice_orchestrator.modules.jobs.domain import JobFailureCode

PACKAGE = Path(dooservice_orchestrator.__file__).parent
ERROR_TEXTS = PACKAGE / "locales" / "en" / "panel" / "errors.json"
NOT_CODE = frozenset({"locales", "migrations", "__main__"})
SPICA_RENDERED = frozenset({"validation_error"})
SHIPPED = ("dooservice_orchestrator.", "spica.")
NOT_SERVED = ("spica.testing.", "spica.tools.", "spica.accounts.")


class ApiCodes:
    """The codes the API can answer with: every `DomainError` the orchestrator or Spica
    defines, once all modules are loaded, and the few rendered outside one. Errors other tests
    and Spica's test helpers define are not the API's, nor those of Spica's tools and accounts,
    which the orchestrator does not serve."""

    @staticmethod
    def load_every_module() -> None:
        for module in pkgutil.walk_packages([str(PACKAGE)], "dooservice_orchestrator."):
            if NOT_CODE.isdisjoint(module.name.split(".")):
                importlib.import_module(module.name)

    @classmethod
    def subclasses(cls, base: type[DomainError]) -> set[type[DomainError]]:
        found = set(base.__subclasses__())
        for child in list(found):
            found |= cls.subclasses(child)
        return found

    @classmethod
    def all(cls) -> set[str]:
        cls.load_every_module()
        shipped = {
            error
            for error in cls.subclasses(DomainError)
            if error.__module__.startswith(SHIPPED) and not error.__module__.startswith(NOT_SERVED)
        }
        domain = {error.code for error in shipped | {DomainError}}
        rendered = {AGENT_ERROR, AGENT_OFFLINE, ORIGIN_NOT_ALLOWED, BODY_TOO_LARGE} | SPICA_RENDERED
        return domain | rendered


def test_every_code_the_api_answers_with_has_a_text() -> None:
    texts = json.loads(ERROR_TEXTS.read_text(encoding="utf-8"))
    assert sorted(code for code in ApiCodes.all() if code not in texts) == []


def test_every_code_a_job_is_failed_with_has_a_text() -> None:
    texts = json.loads(ERROR_TEXTS.read_text(encoding="utf-8"))
    assert sorted(code for code in JobFailureCode if code not in texts) == []
