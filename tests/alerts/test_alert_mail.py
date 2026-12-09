"""An alert's mail: tagged in the reader's language, with where, when and what to do."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import json

from dooservice_orchestrator.modules.alerts.domain import AlertArea, AlertKind, AlertSeverity
from dooservice_orchestrator.modules.alerts.mail import AlertMail
from dooservice_orchestrator.modules.alerts.mail_writer import AlertMailWriter
from dooservice_orchestrator.modules.notifications.config import BrandConfig
from dooservice_orchestrator.modules.notifications.templates import EmailTemplates

SINCE = datetime(2026, 10, 11, 22, 42, tzinfo=UTC)


def writer() -> AlertMailWriter:
    return AlertMailWriter(EmailTemplates(BrandConfig()))


def mail(kind: AlertKind = AlertKind.AGENT_OFFLINE, **values) -> AlertMail:
    values.setdefault("resolved", False)
    return AlertMail(
        kind=kind,
        server="geo-1",
        subject="geo-1",
        since=SINCE,
        zone="America/Lima",
        link="https://panel.test/servers/a1",
        detail=json.dumps({"minutes": 5}),
        **values,
    )


def test_each_kind_has_a_severity_and_an_area() -> None:
    assert AlertKind.AGENT_OFFLINE.severity is AlertSeverity.CRITICAL
    assert AlertKind.AGENT_OFFLINE.area is AlertArea.SERVER
    assert AlertKind.PLATFORM_BEHIND.severity is AlertSeverity.WARNING
    assert AlertKind.PLATFORM_BEHIND.area is AlertArea.UPDATE
    assert AlertKind.RESTORE_TEST_FAILED.area is AlertArea.BACKUP
    assert AlertKind.ENVIRONMENT_DOWN.area is AlertArea.ENVIRONMENT


def test_the_subject_is_tagged_in_the_readers_language() -> None:
    assert writer().write(mail(), "es")[0] == "[CRÍTICO][SERVIDOR] geo-1 — El servidor dejó de reportar"
    assert writer().write(mail(), "en")[0] == "[CRITICAL][SERVER] geo-1 — The server stopped reporting"
    assert writer().write(mail(), "pt")[0] == "[CRÍTICO][SERVIDOR] geo-1 — O servidor parou de reportar"


def test_the_body_says_when_in_the_servers_zone_and_links_to_the_panel() -> None:
    _, html = writer().write(mail(), "es")

    assert "11 oct 2026, 17:42 (America/Lima)" in html
    assert "Sin señal hace 5 min" in html
    assert "Qué hacer" in html
    assert 'href="https://panel.test/servers/a1"' in html


def test_a_resolution_says_how_long_it_lasted_and_drops_the_advice() -> None:
    closed = mail(resolved=True, ended=SINCE + timedelta(hours=1, minutes=12))

    subject, html = writer().write(closed, "es")

    assert subject == "[RESUELTO][SERVIDOR] geo-1 — El servidor vuelve a reportar"
    assert "1 h 12 min" in html
    assert "Qué hacer" not in html


def test_an_environment_alert_names_its_project_and_environment() -> None:
    down = mail(AlertKind.ENVIRONMENT_DOWN, project="acme", environment="production")
    down.subject, down.detail = "acme/production", json.dumps({"state": "failed"})

    subject, html = writer().write(down, "en")

    assert subject == "[CRITICAL][ENVIRONMENT] acme/production — Production is not running"
    assert "State: failed" in html
    assert "acme" in html
    assert "production" in html


def test_a_failed_restore_test_says_why() -> None:
    failed = mail(AlertKind.RESTORE_TEST_FAILED)
    failed.detail = json.dumps({"reason": "connection"})

    assert writer().detail("es", "restore_test_failed", failed.detail) == "no se pudo conectar a la base de datos"


def test_other_mails_carry_the_tag_of_what_they_are_about() -> None:
    templates = EmailTemplates(BrandConfig())

    assert templates.verification("123456", "es")[0].startswith("[CUENTA] ")
