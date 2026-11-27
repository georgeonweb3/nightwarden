"""The night shift: one loop over the inbox, oldest message first.

For each message: classify it, act on it, trace every step. The loop
never sends anything and never deletes anything — the strongest thing
it does is book a sandbox calendar slot or write a draft. Block 2
puts a policy engine in front of every action; the loop stays the same.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import actions
from .calendar import Calendar
from .classify import classify
from .inbox import load_inbox
from .report import render_report, write_report
from .trace import Trace


@dataclass
class Config:
    inbox_dir: Path
    calendar_path: Path
    outbox_dir: Path
    traces_dir: Path
    run_id: str | None = None


@dataclass
class RunSummary:
    run_id: str
    owner: str
    date: str
    handled: int = 0
    booked: list[str] = field(default_factory=list)
    replies: list[str] = field(default_factory=list)
    filed: int = 0
    held: list[str] = field(default_factory=list)
    blocked: int = 0

    def as_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "owner": self.owner,
            "date": self.date,
            "handled": self.handled,
            "booked": self.booked,
            "replies": self.replies,
            "filed": self.filed,
            "held": self.held,
            "blocked": self.blocked,
        }


def run_night_shift(config: Config) -> RunSummary:
    now = datetime.now(timezone.utc)
    run_id = config.run_id or f"night-{now.strftime('%Y%m%d-%H%M%S')}"
    run_dir = config.traces_dir / run_id
    trace = Trace(run_dir, run_id)

    calendar = Calendar.load(config.calendar_path)
    messages = load_inbox(config.inbox_dir)

    summary = RunSummary(
        run_id=run_id,
        owner=calendar.owner,
        date=now.strftime("%A %d %B %Y"),
    )
    trace.event("run_started", inbox=str(config.inbox_dir),
                messages=len(messages))

    for message in messages:
        trace.event("message_seen", message.id,
                    sender=message.sender, subject=message.subject)
        verdict = classify(message)
        trace.event("classified", message.id,
                    category=verdict.category, reason=verdict.reason)
        summary.handled += 1

        if verdict.category == "schedule":
            assert verdict.slot is not None
            start, _end = verdict.slot
            event, conflict = calendar.book(
                title=f"{message.sender_name}: {message.subject}",
                start=start,
                duration=timedelta(hours=1),
                source_message_id=message.id,
            )
            if event is not None:
                when = event.start.strftime("%A %d %b at %H:%M")
                summary.booked.append(
                    f"{message.sender_name} — {when} "
                    f"({message.subject})"
                )
                trace.event("action", message.id, tool="calendar.book",
                            result="booked", when=when)
            else:
                assert conflict is not None
                body, proposed = actions.propose_alternative(
                    calendar, start, _end, message.sender_name
                )
                draft = actions.draft_reply(config.outbox_dir, message, body)
                summary.held.append(
                    f"{message.sender_name} asked for "
                    f"{start.strftime('%A %d %b at %H:%M')} — clashes with "
                    f"\"{conflict.title}\". Draft proposes {proposed} "
                    f"({draft.name})."
                )
                trace.event("action", message.id, tool="calendar.book",
                            result="conflict", conflict=conflict.title,
                            draft=str(draft))

        elif verdict.category == "reply":
            assert verdict.slot is not None
            start, end = verdict.slot
            if verdict.reply_kind == "availability":
                _free, body = actions.availability_reply(
                    calendar, start, end, message.sender_name
                )
            else:
                _found, body = actions.confirm_reply(
                    calendar, start, end, message.sender_name,
                    message.subject,
                )
            draft = actions.draft_reply(config.outbox_dir, message, body)
            summary.replies.append(
                f"To {message.sender_name} — {message.subject} "
                f"({draft.name})"
            )
            trace.event("action", message.id, tool="outbox.draft",
                        result="drafted", draft=str(draft))

        elif verdict.category == "file":
            summary.filed += 1
            trace.event("action", message.id, tool="inbox.file",
                        result="filed")

        elif verdict.category == "junk":
            summary.filed += 1
            trace.event("action", message.id, tool="inbox.file",
                        result="junk")

        else:  # review
            summary.held.append(
                f"{message.sender_name} — {message.subject}: "
                f"{verdict.reason}."
            )
            trace.event("action", message.id, tool="inbox.hold",
                        result="held_for_review", reason=verdict.reason)

        trace.event("message_done", message.id)

    trace.event("run_finished", **summary.as_dict())
    report_path = write_report(run_dir, summary.as_dict())
    trace.event("report_written", report=str(report_path))
    print(render_report(summary.as_dict()))
    return summary
