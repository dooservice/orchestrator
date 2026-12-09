from __future__ import annotations

from datetime import datetime
import json
from zoneinfo import ZoneInfo

from dooservice_orchestrator.modules.notifications.api import EmailTemplates

from .constants import TONE_COLORS
from .mail import AlertMail


class AlertMailWriter:
    def __init__(self, templates: EmailTemplates) -> None:
        self.templates = templates

    def write(self, mail: AlertMail, language: str, leave: str = "") -> tuple[str, str]:
        def text(key: str, **values: object) -> str:
            return self.templates.text(language, key, **values)

        tone = "resolved" if mail.resolved else str(mail.kind.severity)
        severity, area = text(f"tags.{tone}"), text(f"tags.{mail.kind.area}")
        headline = text(f"alert.kinds.{mail.kind}.{'resolved' if mail.resolved else 'headline'}")
        rows = [(text("alert.rows.server"), mail.server)]
        if mail.environment:
            rows.append((text("alert.rows.project"), mail.project or "—"))
            rows.append((text("alert.rows.environment"), mail.environment))
        rows.append((text("alert.rows.since"), self.moment(language, mail.since, mail.zone)))
        if mail.ended is not None:
            rows.append((text("alert.rows.lasted"), self.lasted(language, mail.ended - mail.since)))
        detail = "" if mail.resolved else self.detail(language, str(mail.kind), mail.detail)
        if detail:
            rows.append((text("alert.rows.detail"), detail))
        html = self.templates.render(
            "alert.html",
            language,
            label=f"{severity} · {area}",
            label_color=TONE_COLORS[tone],
            headline=headline,
            rows=rows,
            advice="" if mail.resolved else text(f"alert.kinds.{mail.kind}.advice"),
            link=mail.link,
            resolved=mail.resolved,
            leave=leave,
        )
        return f"[{severity}][{area}] {mail.subject} — {headline}", html

    def detail(self, language: str, kind: str, detail: str) -> str:
        """A non-JSON detail is a legacy sentence and is shown as is."""
        try:
            figures = json.loads(detail) if detail else {}
        except ValueError:
            return detail
        if not isinstance(figures, dict) or not figures:
            return ""
        for field in ("state", "reason"):
            if field in figures:
                figures[field] = self.templates.text(language, f"alert.{field}s.{figures[field]}")
        return self.templates.text(language, f"alert.details.{kind}", **figures)

    def moment(self, language: str, moment: datetime, zone: str) -> str:
        try:
            local = moment.astimezone(ZoneInfo(zone))
        except (KeyError, ValueError):
            local, zone = moment, "UTC"
        month = self.templates.text(language, "months").split(",")[local.month - 1]
        return f"{local.day} {month} {local.year}, {local:%H:%M} ({zone})"

    def lasted(self, language: str, span) -> str:
        minutes = max(int(span.total_seconds() // 60), 0)
        days, hours, minutes = minutes // 1440, minutes % 1440 // 60, minutes % 60
        if days:
            return self.templates.text(language, "alert.span.days", days=days, hours=hours)
        if hours:
            return self.templates.text(language, "alert.span.hours", hours=hours, minutes=minutes)
        return self.templates.text(language, "alert.span.minutes", minutes=max(minutes, 1))
