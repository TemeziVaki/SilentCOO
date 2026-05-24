"""Compile the daily morning briefing.

Pulls:
  - Today's Google Calendar events.
  - Email log entries from the last 24h (split by category and action).

Renders an HTML email via Jinja2, sends via Resend, persists a BriefingLog.
"""
from __future__ import annotations

import datetime as dt
import logging
from pathlib import Path
from typing import Any, Dict, List
from zoneinfo import ZoneInfo

from jinja2 import Environment, FileSystemLoader, select_autoescape
from sqlalchemy.orm import Session

from app.briefing.sender import send_briefing_email
from app.calendar.client import CalendarClient
from app.config import get_settings
from app.db import BriefingLog, EmailLog

log = logging.getLogger("app.briefing.generator")

TEMPLATE_DIR = Path(__file__).parent / "templates"
_env = Environment(
    loader=FileSystemLoader(TEMPLATE_DIR),
    autoescape=select_autoescape(["html", "xml", "j2"]),
)


FINNISH_WEEKDAYS = [
    "maanantai", "tiistai", "keskiviikko", "torstai",
    "perjantai", "lauantai", "sunnuntai",
]
FINNISH_MONTHS = [
    "", "tammikuuta", "helmikuuta", "maaliskuuta", "huhtikuuta",
    "toukokuuta", "kesäkuuta", "heinäkuuta", "elokuuta",
    "syyskuuta", "lokakuuta", "marraskuuta", "joulukuuta",
]


def _fi_date_long(d: dt.date) -> str:
    weekday = FINNISH_WEEKDAYS[d.weekday()]
    return f"{weekday} {d.day}. {FINNISH_MONTHS[d.month]} {d.year}"


def _fmt_received(ts: dt.datetime | None, tz: ZoneInfo) -> str:
    if ts is None:
        return ""
    local = ts.astimezone(tz)
    return f"{local:%H:%M} · {local:%d.%m.}"


def _email_to_item(row: EmailLog, tz: ZoneInfo) -> Dict[str, Any]:
    return {
        "subject": row.subject or "(ei aihetta)",
        "from_addr": row.from_addr or "",
        "received_str": _fmt_received(row.received_at, tz),
        "category": row.category or "",
        "classification_reason": row.classification_reason or "",
        "owner_notes": row.owner_notes or "",
        "draft_id": row.draft_id or "",
    }


def _fetch_recent_emails(
    db: Session, user_email: str, since: dt.datetime
) -> List[EmailLog]:
    return (
        db.query(EmailLog)
        .filter(
            EmailLog.user_email == user_email,
            EmailLog.created_at >= since,
        )
        .order_by(EmailLog.received_at.desc().nullslast())
        .all()
    )


def build_briefing_context(
    db: Session, user_email: str
) -> Dict[str, Any]:
    settings = get_settings()
    tz = ZoneInfo(settings.timezone)
    now_local = dt.datetime.now(tz)
    since = now_local - dt.timedelta(hours=24)

    # 1. Calendar
    cal_events: List[Dict[str, Any]] = []
    try:
        cal = CalendarClient(db, user_email)
        for ev in cal.list_events_today(now_local.date()):
            cal_events.append(
                {
                    "summary": ev.summary,
                    "time_range": ev.time_range_str(settings.timezone),
                    "location": ev.location or "",
                    "attendees": ev.attendees[:6],
                }
            )
    except Exception:  # noqa: BLE001
        log.exception("Failed to load calendar events; continuing without them.")

    # 2. Emails
    rows = _fetch_recent_emails(db, user_email, since.astimezone(dt.timezone.utc))

    attention: List[Dict[str, Any]] = []
    handled: List[Dict[str, Any]] = []
    new_important: List[Dict[str, Any]] = []

    for row in rows:
        item = _email_to_item(row, tz)
        cat = row.category or ""
        if cat in ("TARKEA", "KYSELY"):
            if row.draft_id:
                attention.append(item)
            else:
                new_important.append(item)
        elif cat == "KALENTERI":
            attention.append(item)
        elif cat in ("RUTIINI", "ROSKAPOSTI"):
            handled.append(item)
        else:
            # Unclassified — treat as needing attention
            attention.append(item)

    return {
        "owner_name": settings.owner_name,
        "date_str": f"{now_local:%Y-%m-%d}",
        "date_long": _fi_date_long(now_local.date()),
        "events": cal_events,
        "attention": attention,
        "handled": handled,
        "new_important": new_important,
        "dashboard_url": f"{settings.app_base_url}/dashboard",
    }


def render_briefing_html(context: Dict[str, Any]) -> str:
    template = _env.get_template("briefing.html.j2")
    return template.render(**context)


def generate_and_send_briefing(db: Session, user_email: str) -> Dict[str, Any]:
    settings = get_settings()
    context = build_briefing_context(db, user_email)
    html = render_briefing_html(context)

    subject = f"☕ Aamukatsauksesi · {context['date_long']}"
    target = user_email or settings.owner_email

    provider_id = send_briefing_email(to_email=target, subject=subject, html=html)

    row = BriefingLog(
        user_email=target,
        subject=subject,
        html=html,
        emails_attention=len(context["attention"]),
        emails_handled=len(context["handled"]),
        calendar_events=len(context["events"]),
        provider_message_id=provider_id,
    )
    db.add(row)
    db.commit()

    return {
        "user": target,
        "subject": subject,
        "sent": provider_id is not None,
        "provider_message_id": provider_id,
        "attention_count": len(context["attention"]),
        "handled_count": len(context["handled"]),
        "calendar_count": len(context["events"]),
    }
