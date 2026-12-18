"""Read-only Google Calendar integration package."""

from app.integrations.calendar.client import GoogleCalendarClient, GoogleCalendarClientError
from app.integrations.calendar.normalizers import (
    NormalizedCalendarEvent,
    detect_event_conflicts,
    normalize_calendar_event,
)

__all__ = [
    "GoogleCalendarClient",
    "GoogleCalendarClientError",
    "NormalizedCalendarEvent",
    "detect_event_conflicts",
    "normalize_calendar_event",
]
