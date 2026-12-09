from __future__ import annotations

from datetime import datetime
from importlib import resources
import json

import jinja2

from .config import BrandConfig
from .constants import EMAILS_LOCALE


class EmailTemplates:
    """Every email the platform sends, in the recipient's language.

    The words live only in dooservice/locales as `<language>/emails.json`, never in code or templates.
    A missing key or a missing language falls back to English, so a language can be added gradually.
    """

    fallback = "en"

    def __init__(self, brand: BrandConfig) -> None:
        self.brand = brand
        self.loader: jinja2.BaseLoader = jinja2.PackageLoader(
            "dooservice_orchestrator.modules.notifications", "templates"
        )
        self.environment = jinja2.Environment(loader=self.loader, autoescape=jinja2.select_autoescape(["html"]))
        folder = resources.files("dooservice_orchestrator").joinpath("locales")
        self.catalogs: dict[str, dict] = {
            entry.name: json.loads(entry.joinpath(EMAILS_LOCALE).read_text(encoding="utf-8"))
            for entry in folder.iterdir()
            if entry.is_dir() and entry.joinpath(EMAILS_LOCALE).is_file()
        }

    def text(self, language: str, key: str, **values: object) -> str:
        for catalog in (self.catalogs.get(language, {}), self.catalogs[self.fallback]):
            found: object = catalog
            for part in key.split("."):
                found = found.get(part) if isinstance(found, dict) else None
            if isinstance(found, str):
                return found.format(**values)
        return key

    def render(self, template_name: str, language: str, **context: object) -> str:
        return self.environment.get_template(template_name).render(
            product_name=self.brand.product_name,
            primary_color=self.brand.primary_color,
            logo_url=self.brand.logo_url,
            owner_name=self.brand.owner_name,
            owner_url=self.brand.owner_url,
            language=language if language in self.catalogs else self.fallback,
            t=lambda key, **values: self.text(language, key, **values),
            **context,
        )

    def tagged(self, language: str, tag: str, subject: str) -> str:
        return f"[{self.text(language, f'tags.{tag}')}] {subject}"

    def verification(self, code: str, language: str) -> tuple[str, str]:
        headline = self.text(language, "verification.subject", product=self.brand.product_name)
        label = self.text(language, "tags.account")
        return self.tagged(language, "account", headline), self.render(
            "verification.html", language, code=code, label=label
        )

    def password_reset(self, code: str, language: str) -> tuple[str, str]:
        headline = self.text(language, "reset.subject", product=self.brand.product_name)
        label = self.text(language, "tags.account")
        return self.tagged(language, "account", headline), self.render("reset.html", language, code=code, label=label)

    def extended(self, package: str) -> EmailTemplates:
        """The same words and brand, with the templates in `package`'s `templates` folder found
        first: how a module installed apart writes its own emails on the platform's base."""
        templates = EmailTemplates.__new__(EmailTemplates)
        templates.brand = self.brand
        templates.catalogs = self.catalogs
        templates.loader = jinja2.ChoiceLoader([jinja2.PackageLoader(package, "templates"), self.loader])
        templates.environment = jinja2.Environment(
            loader=templates.loader, autoescape=jinja2.select_autoescape(["html"])
        )
        return templates

    def date(self, language: str, value: datetime) -> str:
        return value.strftime("%m/%d/%Y" if language == self.fallback else "%d/%m/%Y")
