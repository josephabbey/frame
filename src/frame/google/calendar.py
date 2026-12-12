"""Google Calendar implementation of :class:`frame.data.CalendarAPI`."""

import asyncio
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

from frame.cache import DATA_CACHE
from frame.cache.data import provider_cache_key
from frame.data.calendar import Calendar, CalendarAPI, CalendarEvent

from .account import ALL_SCOPES
from .client import GOOGLE_CLIENT

BASE_URL = "https://www.googleapis.com/calendar/v3"
SCOPES = {"https://www.googleapis.com/auth/calendar.readonly"}
ALL_SCOPES.update(SCOPES)


def _timestamp(value: str) -> datetime:
  return datetime.fromisoformat(value)


def _rfc3339(value: datetime) -> str:
  """Google requires an RFC 3339 offset on query boundaries."""
  if value.tzinfo is None or value.utcoffset() is None:
    value = value.replace(tzinfo=UTC)
  return value.isoformat()


def _event_time(value: Mapping[str, Any]) -> tuple[datetime, bool]:
  if date_time := value.get("dateTime"):
    return _timestamp(str(date_time)), False
  return datetime.fromisoformat(str(value["date"])).replace(tzinfo=UTC), True


class GoogleCalendarAPI(CalendarAPI):
  @DATA_CACHE.cached(
    key=lambda self: provider_cache_key("google.calendar", "list_calendars"),
    ttl=3600.0,
    stale_ttl=86400.0,
    refresh_timeout=35.0,
  )
  async def list_calendars(self) -> Sequence[Calendar]:
    payload = await GOOGLE_CLIENT.request_json(
      "GET", f"{BASE_URL}/users/me/calendarList"
    )
    return tuple(
      Calendar(
        id=str(item["id"]),
        name=str(item.get("summary", "")),
        color=item.get("backgroundColor"),
        is_primary=bool(item.get("primary", False)),
      )
      for item in payload.get("items", [])
    )

  @DATA_CACHE.cached(
    key=lambda self, starts_at, ends_at, *, calendar_ids=None: provider_cache_key(
      "google.calendar",
      "list_events",
      _rfc3339(starts_at),
      _rfc3339(ends_at),
      calendar_ids=sorted(calendar_ids) if calendar_ids is not None else None,
    ),
    ttl=300.0,
    stale_ttl=86400.0,
    refresh_timeout=35.0,
  )
  async def list_events(
    self,
    starts_at: datetime,
    ends_at: datetime,
    *,
    calendar_ids: Sequence[str] | None = None,
  ) -> Sequence[CalendarEvent]:
    ids = calendar_ids or ("primary",)

    async def fetch(calendar_id: str) -> tuple[CalendarEvent, ...]:
      payload = await GOOGLE_CLIENT.request_json(
        "GET",
        f"{BASE_URL}/calendars/{quote(calendar_id, safe='')}/events",
        params={
          "timeMin": _rfc3339(starts_at),
          "timeMax": _rfc3339(ends_at),
          "singleEvents": "true",
          "orderBy": "startTime",
        },
      )
      return tuple(
        self._event_from_payload(item, calendar_id)
        for item in payload.get("items", [])
        if isinstance(item, Mapping) and item.get("status") != "cancelled"
      )

    events: list[CalendarEvent] = []
    for fetched in await asyncio.gather(*(fetch(calendar_id) for calendar_id in ids)):
      events.extend(fetched)
    return tuple(events)

  @staticmethod
  def _event_from_payload(
    payload: Mapping[str, Any], calendar_id: str
  ) -> CalendarEvent:
    starts_at, all_day = _event_time(payload["start"])
    ends_at, _ = _event_time(payload["end"])
    return CalendarEvent(
      id=str(payload["id"]),
      calendar_id=calendar_id,
      title=str(payload.get("summary", "")),
      starts_at=starts_at,
      ends_at=ends_at,
      all_day=all_day,
      location=payload.get("location"),
      description=payload.get("description"),
      url=payload.get("htmlLink"),
      attendees=tuple(
        attendee["email"]
        for attendee in payload.get("attendees", [])
        if attendee.get("email")
      ),
    )


GOOGLE_CALENDAR_API = GoogleCalendarAPI()
