"""Parse a proposed meeting time out of plain message text.

Handles what people actually write: "Tuesday 10:00", "Wednesday 14:00",
"Thursday afternoon", "Friday 09:30". Weekday names resolve to the next
occurrence after the message date, in Africa/Lagos time. "Afternoon"
means the 14:00-16:00 window. Returns None when no proposal is found;
the classifier then treats the message as ambiguous instead of guessing.
"""

from __future__ import annotations

import re
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

LAGOS = ZoneInfo("Africa/Lagos")

WEEKDAYS = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
}

_TIME_RE = re.compile(
    r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
    r"\s+(?:at\s+)?(\d{1,2}):(\d{2})\b",
    re.IGNORECASE,
)
_AFTERNOON_RE = re.compile(
    r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
    r"\s+afternoon\b",
    re.IGNORECASE,
)


def _next_weekday(ref: datetime, weekday: int) -> datetime:
    """Next date with this weekday, strictly after ref's date."""
    ref_date = ref.date()
    delta = (weekday - ref_date.weekday()) % 7
    if delta == 0:
        delta = 7
    return datetime.combine(ref_date + timedelta(days=delta), time.min, tzinfo=LAGOS)


def parse_proposal(text: str, ref: datetime) -> tuple[datetime, datetime] | None:
    """Return (start, end) of the proposed slot, or None.

    A precise time proposes a 60-minute meeting. "Afternoon" proposes
    the 14:00-16:00 window (used for availability questions).
    """
    match = _TIME_RE.search(text)
    if match:
        weekday = WEEKDAYS[match.group(1).lower()]
        hour, minute = int(match.group(2)), int(match.group(3))
        day = _next_weekday(ref, weekday)
        start = day.replace(hour=hour, minute=minute)
        return start, start + timedelta(hours=1)
    match = _AFTERNOON_RE.search(text)
    if match:
        weekday = WEEKDAYS[match.group(1).lower()]
        day = _next_weekday(ref, weekday)
        start = day.replace(hour=14, minute=0)
        return start, start + timedelta(hours=2)
    return None
