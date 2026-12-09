from __future__ import annotations

from typing import Annotated

from dooservice_kernel.validated import DnsLabel
from pydantic import AfterValidator, Field, TypeAdapter, ValidationError
from pydantic_core import PydanticCustomError

from dooservice_orchestrator.modules.domains.constants import RESERVED_LABELS

from .constants import HEX_DIGITS


class ProjectNames:
    @staticmethod
    def reserved(name: str) -> bool:
        """Platform names, and names shaped like `<project>-development-<four hex>`, which
        would land on another project's development address."""
        head, _, suffix = name.rpartition("-")
        development = head.endswith("-development") and len(suffix) == 4 and set(suffix) <= HEX_DIGITS
        return name in RESERVED_LABELS or development

    @staticmethod
    def not_reserved(value: str) -> str:
        if ProjectNames.reserved(value):
            raise PydanticCustomError("reserved_name", "this name belongs to the platform")
        return value

    @staticmethod
    def usable(name: str) -> bool:
        try:
            TypeAdapter(ProjectName).validate_python(name)
        except ValidationError:
            return False
        return True


ProjectName = Annotated[DnsLabel, Field(min_length=3, max_length=40), AfterValidator(ProjectNames.not_reserved)]
