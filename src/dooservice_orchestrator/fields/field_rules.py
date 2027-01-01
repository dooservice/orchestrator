"""The orchestrator's own checks, beside Spica's generic ones, each refusing with its own code."""

from __future__ import annotations

from pydantic_core import PydanticCustomError

from .constants import CODE_CHARACTERS


class OrchestratorRules:
    @staticmethod
    def letters(value: str) -> str:
        if not all(word.isalpha() for word in value.split()):
            raise PydanticCustomError("invalid_cardholder", "letters and spaces only")
        return value

    @staticmethod
    def code(value: str) -> str:
        """What a provider names a region or a size with: letters, digits, `-`, `_`, `.`."""
        if not set(value) <= CODE_CHARACTERS:
            raise PydanticCustomError("invalid_option", "letters, digits, '-', '_' and '.' only")
        return value

    @staticmethod
    def language_tag(value: str) -> str:
        """`es`, `pt`, `es-PE`, `pt_BR` or `ar_001` (a UN M.49 area); empty means the default."""
        language, _, region = value.replace("_", "-").partition("-")
        if value and not (
            2 <= len(language) <= 3
            and language.isascii()
            and language.isalpha()
            and language.islower()
            and (not region or OrchestratorRules.region(region))
        ):
            raise PydanticCustomError("invalid_language", "not a language")
        return value

    @staticmethod
    def region(value: str) -> bool:
        """Two letters (ISO 3166) or three digits (UN M.49), as BCP 47 allows."""
        if not value.isascii():
            return False
        return (len(value) == 2 and value.isalpha()) or (len(value) == 3 and value.isdigit())

    @staticmethod
    def country(value: str) -> str:
        """Two letters, ISO 3166, in capitals."""
        upper = value.upper()
        if len(upper) != 2 or not upper.isascii() or not upper.isalpha():
            raise PydanticCustomError("invalid_country", "not a country code")
        return upper
