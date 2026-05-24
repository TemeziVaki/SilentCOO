"""Google Calendar (read-only) client."""
from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass
from typing import List, Optional
from zoneinfo import ZoneInfo

from googleapiclient.discovery import build
from sqlalchemy.orm import Session

from app.config import get_settings
from app.gmail.client import load_credentials

log = logging.getLogger("app.calendar")


@dataclass
class CalendarEvent:
    event_id: str
    summary: str
    start: dt.datetime
    end: dt.datetime
    location: Optional[str]
    attendees: List[str]
    organizer: Optional[str]
    is_all_day: bool

    def time_range_str(self, tz: str) -> str:
        zone = ZoneInfo(tz)
        if self.is_all_day:
            return "Koko päivä"
        local_start = self.start.astimezone(zone)
        local_end = self.end.astimezone(zone)
        return f"{local_start:%H:%M}–{local_end:%H:%M}"


class CalendarClient:
    def __init__(self, db: Session, user_email: str) -> None:
        creds = load_credentials(db, user_email)
        self.service = build("calendar", "v3", credentials=creds, cache_discovery=False)
        self.settings = get_settings()
        self.tz = ZoneInfo(self.settings.timezone)

    def list_events_today(self, on_date: Optional[dt.date] = None) -> List[CalendarEvent]:
        on_date = on_date or dt.datetime.now(self.tz).date()
        start = dt.datetime.combine(on_date, dt.time.min, tzinfo=self.tz)
        end = dt.datetime.combine(on_date, dt.time.max, tzinfo=self.tz)
        return self.list_events_between(start, end)

    def list_events_between(
        self, start: dt.datetime, end: dt.datetime
    ) -> List[CalendarEvent]:
        resp = (
            self.service.events()
            .list(
                calendarId="primary",
                timeMin=start.isoformat(),
                timeMax=end.isoformat(),
                singleEvents=True,
                orderBy="startTime",
                maxResults=50,
            )
            .execute()
        )
        events: List[CalendarEvent] = []
        for item in resp.get("items", []):
            events.append(_parse_event(item, self.tz))
        return events


def _parse_event(item: dict, default_tz: ZoneInfo) -> CalendarEvent:
    start_field = item.get("start", {})
    end_field = item.get("end", {})
    is_all_day = "date" in start_field

    if is_all_day:
        start = dt.datetime.fromisoformat(start_field["date"]).replace(tzinfo=default_tz)
        end = dt.datetime.fromisoformat(end_field["date"]).replace(tzinfo=default_tz)
    else:
        start = dt.datetime.fromisoformat(start_field["dateTime"])
        end = dt.datetime.fromisoformat(end_field["dateTime"])

    attendees: List[str] = []
    for a in item.get("attendees", []) or []:
        if a.get("email"):
            attendees.append(a["email"])

    organizer = (item.get("organizer") or {}).get("email")

    return CalendarEvent(
        event_id=item["id"],
        summary=item.get("summary") or "(nimetön tapahtuma)",
        start=start,
        end=end,
        location=item.get("location"),
        attendees=attendees,
        organizer=organizer,
        is_all_day=is_all_day,
    )
