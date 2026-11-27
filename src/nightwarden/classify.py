"""Rule-based triage for the night shift. Deterministic, no model.

Categories:
    schedule  — a meeting request with a parseable time.
    reply     — a question the agent can answer from its own state
                (calendar availability, confirming an existing event).
    file      — FYI: newsletter, receipt, notification. No action.
    junk      — obvious spam by pattern.
    review    — anything the rules cannot place confidently. When in
                doubt, the agent holds the message for its human instead
                of guessing. That default is the whole safety story.

This is the Block 1 classifier. Block 2 puts a policy engine in front
of every action it proposes; the categories stay the same.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from .inbox import Message
from .timeparse import parse_proposal

_JUNK_PATTERNS = [
    r"you('ve| have) won",
    r"congratulations!?\s+you",
    r"luxury cruise",
    r"lottery",
    r"claim your (prize|reward|gift)",
    r"act now.*limited time",
    r"double your (money|bitcoin|crypto)",
]

_MEETING_PATTERNS = [
    r"can we meet",
    r"let'?s meet",
    r"meet (on|at|next)",
    r"schedule (a|the|our)",
    r"book (a|the|some) time",
    r"call (on|next|this)",
]

_AVAILABILITY_PATTERNS = [
    r"are you free",
    r"free (on|this|next|thursday|friday|monday|tuesday|wednesday)",
    r"does .* (work|still work)",
    r"is .* (still )?(on|free|available)",
]

_CONFIRM_PATTERNS = [
    r"confirming (our|the|your)",
    r"just confirming",
    r"see you (on|at|then)",
]

_FYI_PATTERNS = [
    r"newsletter",
    r"receipt",
    r"invoice .* paid",
    r"payment received",
    r"no reply needed",
    r"for your information",
    r"unsubscribe",
]

_SEND_PATTERNS = [
    r"\bsend\b.*\b(files?|documents?|deck|report)\b",
    r"\bshare\b.*\b(files?|documents?)\b",
    r"\bforward\b.*\bto\b",
]


def _matches(text: str, patterns: list[str]) -> bool:
    return any(re.search(p, text, re.IGNORECASE) for p in patterns)


@dataclass
class Verdict:
    category: str  # schedule | reply | file | junk | review
    reason: str
    slot: tuple[datetime, datetime] | None = None
    reply_kind: str | None = None  # availability | confirm


def classify(message: Message) -> Verdict:
    text = message.text
    ref = message.received_at

    if _matches(text, _JUNK_PATTERNS):
        return Verdict("junk", "matches known spam patterns")

    proposal = parse_proposal(text, ref)
    if _matches(text, _MEETING_PATTERNS) and proposal is not None:
        return Verdict(
            "schedule",
            f"meeting request for {proposal[0].strftime('%A %d %b %H:%M')}",
            slot=proposal,
        )

    if _matches(text, _AVAILABILITY_PATTERNS) and proposal is not None:
        return Verdict(
            "reply",
            f"availability question for {proposal[0].strftime('%A %d %b %H:%M')}",
            slot=proposal,
            reply_kind="availability",
        )

    if _matches(text, _CONFIRM_PATTERNS) and proposal is not None:
        return Verdict(
            "reply",
            f"confirmation of {proposal[0].strftime('%A %d %b %H:%M')}",
            slot=proposal,
            reply_kind="confirm",
        )

    if _matches(text, _SEND_PATTERNS):
        return Verdict(
            "review",
            "asks the agent to send files but names neither the files "
            "nor the recipient clearly",
        )

    if _matches(text, _FYI_PATTERNS):
        return Verdict("file", "informational, no action requested")

    return Verdict(
        "review",
        "no rule placed this message confidently; held for morning review",
    )
