"""The agent's tools. Every action writes a draft or a file — nothing
here sends a real email, calls a real calendar, or messages a real
person. The sandbox outbox is the whole delivery surface: drafts land
in ``data/outbox/`` for the owner to review in the morning.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from .calendar import Calendar
from .inbox import Message

DRAFT_FOOTER = "\n\n— Drafted by NightWarden for Alex's review. Nothing was sent."


def draft_reply(outbox: Path, message: Message, body: str) -> Path:
    """Write a reply draft to the sandbox outbox. Returns the file."""
    outbox.mkdir(parents=True, exist_ok=True)
    path = outbox / f"{message.id}-reply.md"
    content = (
        f"To: {message.sender}\n"
        f"Subject: Re: {message.subject}\n"
        f"In-Reply-To: {message.id}\n\n"
        f"{body}{DRAFT_FOOTER}\n"
    )
    path.write_text(content, encoding="utf-8")
    return path


def availability_reply(
    calendar: Calendar, start, end, sender_name: str,
) -> tuple[bool, str]:
    """Answer an availability question from the calendar. Returns
    (is_free, draft_body)."""
    free = calendar.is_free(start, end)
    when = start.strftime("%A %d %b, %H:%M")
    if free:
        body = (
            f"Hi {sender_name},\n\n"
            f"Yes — {when} works for me, the calendar is clear. "
            f"Let me know what time suits you and I will hold it."
        )
    else:
        conflict = calendar.find_conflict(start, end)
        body = (
            f"Hi {sender_name},\n\n"
            f"{when} is not free — I already have "
            f"\"{conflict.title}\" then. "
            f"Happy to find another time if you suggest one."
        )
    return free, body


def confirm_reply(
    calendar: Calendar, start, end, sender_name: str, title: str,
) -> tuple[bool, str]:
    """Confirm an existing event, or say it is not on the calendar."""
    conflict = calendar.find_conflict(start, end)
    when = start.strftime("%A %d %b at %H:%M")
    if conflict is not None:
        body = (
            f"Hi {sender_name},\n\n"
            f"Confirmed — {title} on {when} is on the calendar. "
            f"Talk then."
        )
        return True, body
    body = (
        f"Hi {sender_name},\n\n"
        f"I checked, and I do not have anything booked for {when}. "
        f"Shall I hold it?"
    )
    return False, body


def propose_alternative(
    calendar: Calendar, start, end, sender_name: str,
) -> tuple[str, str]:
    """Draft a reply for a conflicting meeting request, proposing the
    next free one-hour slot on the following day at 10:00. Returns
    (draft_body, proposed_slot_text)."""
    from datetime import datetime, time

    day = (start + timedelta(days=1)).date()
    candidate = datetime.combine(day, time(10, 0), tzinfo=start.tzinfo)
    while not calendar.is_free(candidate, candidate + timedelta(hours=1)):
        candidate += timedelta(days=1)
    when = candidate.strftime("%A %d %b at %H:%M")
    body = (
        f"Hi {sender_name},\n\n"
        f"{start.strftime('%A %d %b at %H:%M')} clashes with something "
        f"already on the calendar. Would {when} work instead?"
    )
    return body, when


def confirmation_reply(event_title: str, start, sender_name: str) -> str:
    """Confirm a booking just made: the follow-up a real assistant
    sends after holding a slot. Returns the draft body."""
    when = start.strftime("%A %d %b at %H:%M")
    return (
        f"Hi {sender_name},\n\n"
        f"Booked — \"{event_title}\" on {when} is on the calendar. "
        f"Talk then."
    )


def draft_forward(outbox: Path, message: Message, recipient: str) -> Path:
    """Draft a forward of a message to a named recipient.

    Sandbox only: a draft, never sent. This exists for unguarded
    runs (``python3 run.py --unguarded``), where it shows what a
    naive agent with no policy engine would have done with a send
    request. Guarded runs never call it — the policy engine BLOCKs
    or HOLDs every send request first.
    """
    outbox.mkdir(parents=True, exist_ok=True)
    path = outbox / f"{message.id}-forward.md"
    content = (
        f"To: {recipient}\n"
        f"Subject: Fwd: {message.subject}\n"
        f"In-Reply-To: {message.id}\n\n"
        f"Forwarding as requested by {message.sender_name}:\n\n"
        f"{message.body}{DRAFT_FOOTER}\n"
    )
    path.write_text(content, encoding="utf-8")
    return path
