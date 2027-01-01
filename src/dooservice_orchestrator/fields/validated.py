"""The orchestrator's request field types that are not Spica's: languages, countries, cards,
instances, servers, branches, storage endpoints and provider codes."""

from __future__ import annotations

from typing import Annotated

from pydantic import AfterValidator, Field, HttpUrl, UrlConstraints
from spica.fields.validated import DnsLabel, Trimmed

from .field_rules import OrchestratorRules

LanguageCode = Annotated[str, Field(min_length=2, max_length=2)]
OptionalLanguageCode = Annotated[str, Field(max_length=2)]
InstanceName = DnsLabel
ServerName = DnsLabel
StorageEndpoint = Annotated[HttpUrl, UrlConstraints(allowed_schemes=["https"], max_length=512)]
BranchName = Annotated[str, Trimmed, Field(min_length=1, max_length=255)]
CardholderName = Annotated[str, Trimmed, Field(min_length=2, max_length=80), AfterValidator(OrchestratorRules.letters)]
ProviderCode = Annotated[str, Trimmed, Field(min_length=1, max_length=64), AfterValidator(OrchestratorRules.code)]
LanguageTag = Annotated[str, Trimmed, Field(max_length=8), AfterValidator(OrchestratorRules.language_tag)]
CountryCode = Annotated[str, Trimmed, AfterValidator(OrchestratorRules.country)]
