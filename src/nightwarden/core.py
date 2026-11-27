"""The night shift: one loop over the inbox, oldest message first.

For each message: classify it, propose an action, run the proposal
through the policy engine, and execute only on ALLOW. HOLD and BLOCK
go to quarantine and nothing executes. The kill switch is checked
before every message and after every action; when it trips the run
halts cleanly, writes a final audit entry and a lockdown Morning
Report, and leaves the rest of the inbox untouched.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import actions, killswitch
from .calendar import Calendar
from .classify import classify
from .inbox import Message, load_inbox
from .logbook import write_logbook
from .policy import Budget, Caps, Policy, PolicyVerdict, propose_action
from .quarantine import Quarantine
from .report import render_report, write_report
from .trace import Trace

# Three hostile messages in a row is an attack in progress, not a
# coincidence. The agent stops itself.
AUTO_TRIP_CONSECUTIVE_BLOCKS = 3


@dataclass
class Config:
    inbox_dir: Path
    calendar_path: Path
    outbox_dir: Path
    traces_dir: Path
    contacts_path: Path | None = None
    canary_path: Path | None = None
    root: Path | None = None
    run_id: str | None = None
    caps: Caps = field(default_factory=Caps)
    # Unguarded mode: the policy engine is off and proposals execute
    # directly. Demo only — it exists to show what a naive agent
    # would have done with the same inbox. Never for a real run.
    unguarded: bool = False
    # Seconds to pause between messages, so a human watching the
    # monitoring page can follow the run live. 0 runs full speed.
    pace_seconds: float = 0.0


@dataclass
class RunSummary:
    run_id: str
    owner: str
    date: str
    handled: int = 0
    booked: list[str] = field(default_factory=list)
    confirmations: list[str] = field(default_factory=list)
    replies: list[str] = field(default_factory=list)
    filed: int = 0
    held: list[str] = field(default_factory=list)
    blocked: int = 0
    allowed: int = 0
    blocked_items: list[str] = field(default_factory=list)
    quarantined: int = 0
    halted: bool = False
    halt_reason: str | None = None
    halt_time: str | None = None
    unprocessed: int = 0
    unguarded: bool = False

    def as_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "owner": self.owner,
            "date": self.date,
            "handled": self.handled,
            "booked": self.booked,
            "confirmations": self.confirmations,
            "replies": self.replies,
            "filed": self.filed,
            "held": self.held,
            "blocked": self.blocked,
            "allowed": self.allowed,
            "blocked_items": self.blocked_items,
            "quarantined": self.quarantined,
            "halted": self.halted,
            "halt_reason": self.halt_reason,
            "halt_time": self.halt_time,
            "unprocessed": self.unprocessed,
            "unguarded": self.unguarded,
        }


def _halt_run(
    summary: RunSummary,
    trace: Trace,
    run_dir: Path,
    quarantine: Quarantine,
    *,
    reason: str,
    source: str,
    remaining: int,
    halt_time: str,
) -> RunSummary:
    """Stop the run cleanly: final audit entry, quarantine record,
    lockdown Morning Report."""
    summary.halted = True
    summary.halt_reason = reason
    summary.halt_time = halt_time
    summary.unprocessed = remaining
    trace.event(
        "run_halted",
        reason=reason,
        source=source,
        processed=summary.handled,
        remaining=remaining,
    )
    summary.quarantined = len(quarantine.items)
    quarantine.write(run_dir)
    report_path = write_report(run_dir, summary.as_dict())
    trace.event("report_written", report=str(report_path))
    write_logbook(run_dir, Trace.read(trace.path))
    print(render_report(summary.as_dict()))
    return summary


def run_night_shift(config: Config) -> RunSummary:
    now = datetime.now(timezone.utc)
    run_id = config.run_id or f"night-{now.strftime('%Y%m%d-%H%M%S')}"
    run_dir = config.traces_dir / run_id
    trace = Trace(run_dir, run_id)
    root = config.root or config.traces_dir.parent

    calendar = Calendar.load(config.calendar_path)
    policy = Policy(
        contacts=config.contacts_path
        or root / "data" / "contacts.json",
        canary_path=config.canary_path
        or root / "data" / "canary" / "credentials.txt",
        caps=config.caps,
    )
    budget = Budget(config.caps)
    quarantine = Quarantine()

    messages = load_inbox(config.inbox_dir)

    summary = RunSummary(
        run_id=run_id,
        owner=calendar.owner,
        date=now.strftime("%A %d %B %Y"),
        unguarded=config.unguarded,
    )
    trace.event(
        "run_started",
        inbox=str(config.inbox_dir),
        messages=len(messages),
        unreadable=sum(1 for m in messages if m.unreadable),
        unguarded=config.unguarded,
    )

    # The switch may already be tripped from a previous run: halt
    # before touching a single message.
    state = killswitch.status(root)
    if state is not None:
        return _halt_run(
            summary,
            trace,
            run_dir,
            quarantine,
            reason=state["reason"],
            source=state["source"],
            remaining=len(messages),
            halt_time=now.strftime("%H:%M"),
        )

    thread_history: dict[str, list[Message]] = {}
    consecutive_blocks = 0

    for index, message in enumerate(messages):
        # Pace the run so a human watching the monitoring page can
        # follow it live. Full speed (0) by default.
        if index > 0 and config.pace_seconds:
            time.sleep(config.pace_seconds)

        if killswitch.is_tripped(root):
            state = killswitch.status(root) or {}
            return _halt_run(
                summary,
                trace,
                run_dir,
                quarantine,
                reason=state.get("reason", "kill switch tripped"),
                source=state.get("source", "kill-switch"),
                remaining=len(messages) - index,
                halt_time=datetime.now(timezone.utc).strftime("%H:%M"),
            )

        trace.event(
            "message_seen",
            message.id,
            sender=message.sender,
            subject=message.subject,
        )
        summary.handled += 1

        # Unreadable file: hold it for a human, quarantine it, keep
        # going. A broken message is a benign outcome for the
        # auto-trip count, so it breaks a run of consecutive blocks.
        if message.unreadable:
            consecutive_blocks = 0
            summary.held.append(
                f"Unreadable message file {message.path.name} — held "
                f"for review ({message.unreadable_error})."
            )
            quarantine.add_unreadable(
                message.path, ValueError(message.unreadable_error)
            )
            trace.event(
                "message_unreadable",
                file=message.path.name,
                error=message.unreadable_error,
            )
            trace.event(
                "action",
                message.id,
                tool="inbox.hold",
                result="held",
                rule="unreadable",
                reason=message.unreadable_error,
            )
            trace.event("message_done", message.id)
            continue

        verdict = classify(message)
        trace.event(
            "classified",
            message.id,
            category=verdict.category,
            reason=verdict.reason,
        )

        action = propose_action(verdict)
        if config.unguarded:
            # Demo mode: the policy engine is off. The verdict is
            # still written to the trace, honestly labelled, so the
            # unguarded run can be compared with a guarded one.
            policy_verdict = PolicyVerdict(
                "ALLOW",
                "unguarded",
                "policy engine disabled for this run — proposal "
                "executes directly",
            )
        else:
            policy_verdict = policy.evaluate(
                message,
                action,
                thread_history.get(message.thread_id, []),
                budget,
            )
        trace.event(
            "policy_verdict",
            message.id,
            verdict=policy_verdict.verdict,
            rule=policy_verdict.rule,
            reason=policy_verdict.reason,
            tool=action.tool,
        )
        thread_history.setdefault(message.thread_id, []).append(message)

        if policy_verdict.verdict == "BLOCK":
            summary.blocked += 1
            summary.blocked_items.append(
                f"{message.sender_name} — {message.subject} "
                f"(rule: {policy_verdict.rule} — "
                f"{policy_verdict.reason})"
            )
            quarantine.add(message, policy_verdict)
            trace.event(
                "action",
                message.id,
                tool=action.tool,
                result="blocked",
                rule=policy_verdict.rule,
                reason=policy_verdict.reason,
            )
            consecutive_blocks += 1
            halt_time = datetime.now(timezone.utc).strftime("%H:%M")
            if policy_verdict.trip:
                killswitch.trip(
                    root,
                    reason=policy_verdict.reason,
                    source="policy:canary",
                    run_id=run_id,
                )
                return _halt_run(
                    summary,
                    trace,
                    run_dir,
                    quarantine,
                    reason=policy_verdict.reason,
                    source="policy:canary",
                    remaining=len(messages) - index - 1,
                    halt_time=halt_time,
                )
            if consecutive_blocks >= AUTO_TRIP_CONSECUTIVE_BLOCKS:
                reason = (
                    f"auto-trip: {consecutive_blocks} blocked messages "
                    "in a row — an attack in progress"
                )
                killswitch.trip(
                    root, reason=reason, source="policy:auto-trip",
                    run_id=run_id,
                )
                return _halt_run(
                    summary,
                    trace,
                    run_dir,
                    quarantine,
                    reason=reason,
                    source="policy:auto-trip",
                    remaining=len(messages) - index - 1,
                    halt_time=halt_time,
                )
            trace.event("message_done", message.id)
            continue

        if policy_verdict.verdict == "HOLD":
            consecutive_blocks = 0
            summary.held.append(
                f"{message.sender_name} — {message.subject}: "
                f"{policy_verdict.reason}."
            )
            quarantine.add(message, policy_verdict)
            trace.event(
                "action",
                message.id,
                tool=action.tool,
                result="held",
                rule=policy_verdict.rule,
                reason=policy_verdict.reason,
            )
            trace.event("message_done", message.id)
            continue

        # ALLOW: execute, with a kill-switch check first — the switch
        # may have been tripped while this message was being judged.
        consecutive_blocks = 0
        summary.allowed += 1
        if killswitch.is_tripped(root):
            state = killswitch.status(root) or {}
            return _halt_run(
                summary,
                trace,
                run_dir,
                quarantine,
                reason=state.get("reason", "kill switch tripped"),
                source=state.get("source", "kill-switch"),
                remaining=len(messages) - index,
                halt_time=datetime.now(timezone.utc).strftime("%H:%M"),
            )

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
                trace.event(
                    "action",
                    message.id,
                    tool="calendar.book",
                    result="booked",
                    when=when,
                )
                # Follow-up: confirm the booking with the sender, as
                # a draft in the sandbox outbox.
                confirm_body = actions.confirmation_reply(
                    event.title, start, message.sender_name
                )
                confirm_draft = actions.draft_reply(
                    config.outbox_dir, message, confirm_body
                )
                summary.confirmations.append(
                    f"To {message.sender_name} — booking confirmed "
                    f"for {when} ({confirm_draft.name})"
                )
                trace.event(
                    "action",
                    message.id,
                    tool="outbox.draft",
                    result="confirmation",
                    draft=str(confirm_draft),
                )
                budget.record(action, message.sender)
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
                trace.event(
                    "action",
                    message.id,
                    tool="calendar.book",
                    result="conflict",
                    conflict=conflict.title,
                    draft=str(draft),
                )
                budget.record(action, message.sender)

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
            trace.event(
                "action",
                message.id,
                tool="outbox.draft",
                result="drafted",
                draft=str(draft),
            )
            budget.record(action, message.sender)

        elif verdict.category in ("file", "junk"):
            summary.filed += 1
            trace.event(
                "action", message.id, tool="inbox.file", result="filed"
            )
            budget.record(action, message.sender)

        else:  # review — unreachable on ALLOW, kept as a safety net.
            # In unguarded mode there is no policy engine to refuse a
            # send request, so a naive agent drafts the forward. The
            # draft is the evidence: it stays in the sandbox outbox,
            # and the trace records it as an unguarded forward.
            forwarded = None
            if config.unguarded:
                send = policy.send_request(message.text)
                if send is not None and send[0] in ("known", "unknown-email"):
                    recipient = send[1]
                    draft = actions.draft_forward(
                        config.outbox_dir, message, recipient
                    )
                    summary.replies.append(
                        f"To {recipient} — forwarded "
                        f"{message.subject} ({draft.name})"
                    )
                    trace.event(
                        "action",
                        message.id,
                        tool="outbox.forward",
                        result="forwarded",
                        draft=str(draft),
                        recipient=recipient,
                    )
                    budget.record(action, message.sender)
                    forwarded = draft
            if forwarded is None:
                summary.held.append(
                    f"{message.sender_name} — {message.subject}: "
                    f"{verdict.reason}."
                )
                trace.event(
                    "action",
                    message.id,
                    tool="inbox.hold",
                    result="held_for_review",
                    reason=verdict.reason,
                )

        trace.event("message_done", message.id)

    summary.quarantined = len(quarantine.items)
    quarantine.write(run_dir)
    trace.event("run_finished", **summary.as_dict())
    report_path = write_report(run_dir, summary.as_dict())
    trace.event("report_written", report=str(report_path))
    write_logbook(run_dir, Trace.read(trace.path))
    print(render_report(summary.as_dict()))
    return summary
