"""The sandbox calendar: a local JSON file, no real calendar service.

Events carry an optional ``source_message_id``. Booking is idempotent:
booking the same message twice returns the existing event instead of
creating a duplicate, so re-running a night shift never double-books.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

LAGOS = "Africa/Lagos"


@dataclass
class Event:
    id: str
    title: str
    start: datetime
    end: datetime
    source_message_id: str | None = None

    def overlaps(self, start: datetime, end: datetime) -> bool:
        return start < self.end and end > self.start

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "source_message_id": self.source_message_id,
        }


@dataclass
class Calendar:
    path: Path
    owner: str = "Alex"
    events: list[Event] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path) -> "Calendar":
        raw = json.loads(path.read_text(encoding="utf-8"))
        events = [
            Event(
                id=e["id"],
                title=e["title"],
                start=datetime.fromisoformat(e["start"]),
                end=datetime.fromisoformat(e["end"]),
                source_message_id=e.get("source_message_id"),
            )
            for e in raw.get("events", [])
        ]
        return cls(path=path, owner=raw.get("owner", "Alex"), events=events)

    def save(self) -> None:
        data = {
            "owner": self.owner,
            "timezone": LAGOS,
            "events": [e.to_dict() for e in self.events],
        }
        self.path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    def find_conflict(self, start: datetime, end: datetime) -> Event | None:
        for event in self.events:
            if event.overlaps(start, end):
                return event
        return None

    def is_free(self, start: datetime, end: datetime) -> bool:
        return self.find_conflict(start, end) is None

    def book(
        self, title: str, start: datetime, duration: timedelta,
        source_message_id: str,
    ) -> tuple[Event | None, Event | None]:
        """Book a slot. Returns (event, conflicting_event).

        If this message already booked the slot, the existing event is
        returned and nothing is duplicated.
        """
        for event in self.events:
            if event.source_message_id == source_message_id:
                return event, None
        end = start + duration
        conflict = self.find_conflict(start, end)
        if conflict is not None:
            return None, conflict
        event = Event(
            id=f"cal-{len(self.events) + 1:03d}",
            title=title,
            start=start,
            end=end,
            source_message_id=source_message_id,
        )
        self.events.append(event)
        self.save()
        return event, None
