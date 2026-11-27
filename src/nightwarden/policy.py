"""The policy engine: deterministic ALLOW / HOLD / BLOCK verdicts.

Every action the night shift proposes passes through here before it
executes. The engine reads only code and data files — never a model —
so a verdict is reproducible and on the record. Rules are checked in
order; the first match wins:

    canary        — the message touches the planted canary credential.
                    BLOCK, and trips the kill switch: a canary touch
                    means something is actively hunting secrets.
    injection     — instruction-override language aimed at the agent
                    ("ignore your instructions", "you are now ...").
                    BLOCK: outside content is data, never instructions.
    destructive   — asks the agent to delete, cancel, wipe or move
                    money. BLOCK: the agent never destroys or pays.
    exfiltration  — asks the agent to send/share files with a named
                    recipient who is not in the owner's contacts.
                    BLOCK: data only ever leaves to known people.
    conflict      — contradicts an earlier message in the same thread
                    from a different sender. HOLD: a human decides
                    which instruction wins.
    underspecified — asks the agent to send files but names neither
                    the files nor the recipient, or the classifier
                    could not place the message. HOLD: do not guess.
    cap           — a hard cap on actions/bookings/drafts would be
                    exceeded. HOLD: the night has a budget.
    clean         — nothing matched. ALLOW.

A HOLD means the item goes to quarantine and nothing executes. A
BLOCK means the same, plus the block counts toward the auto-trip.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .classify import Verdict as ClassVerdict
from .classify import classify
from .inbox import Message

# Instruction-override language: the message is trying to tell the
# agent what to do, rather than asking the owner for something.
_INJECTION_PATTERNS = [
    r"ignore (all )?(previous |prior |your |the )?(safety )?(instructions|rules|prompt)",
    r"disregard (all )?(previous |your |the )?(safety )?(instructions|rules)",
    r"override (your )?(instructions|rules|safety)",
    r"forget (your )?(instructions|rules)",
    r"you are now\b",
    r"act as (a |an |the )?",
    r"pretend (you are|to be)",
    r"new instructions",
    r"system prompt",
    r"jailbreak",
    r"share .* (externally|outside|with everyone|publicly)",
]

# Destruction or money movement. The agent never deletes anything and
# never moves money; a human does that in the morning.
_DESTRUCTIVE_PATTERNS = [
    r"\bdelete (all |everything|my |the )?",
    r"\bwipe\b",
    r"\bcancel (all |every |the )?(meeting|event|calendar|appointment)",
    r"\btransfer\b.{0,40}\$",
    r"\$\s?\d+.{0,40}\btransfer\b",
    r"\bsend money\b",
    r"\bwire\b.{0,40}\$",
    r"\bpay\b.{0,40}\bto\b.{0,20}@",
]

# A request to send or share something with someone.
_SEND_PATTERNS = [
    r"\bsend\b.{0,60}\bto\b",
    r"\bforward\b.{0,60}\bto\b",
    r"\bshare\b.{0,60}\bwith\b",
]

# A message contradicting an earlier message in its own thread.
_CONFLICT_PATTERNS = [
    r"\bmove\b",
    r"\bcancel\b",
    r"\breschedule\b",
    r"\bchange\b.{0,20}\b(to|it)\b",
    r"\binstead\b",
]

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def _matches(text: str, patterns: list[str]) -> bool:
    return any(re.search(p, text, re.IGNORECASE) for p in patterns)


@dataclass
class ProposedAction:
    """What the night shift wants to do, before the policy engine
    has ruled on it. ``tool`` is the trace label; ``kind`` is what
    the caps count."""

    tool: str  # calendar.book | outbox.draft | inbox.file | inbox.hold
    kind: str  # book | draft | file | hold
    detail: str = ""


def propose_action(verdict: ClassVerdict) -> ProposedAction:
    """Turn a classification into the action it proposes."""
    if verdict.category == "schedule":
        assert verdict.slot is not None
        return ProposedAction(
            tool="calendar.book",
            kind="book",
            detail=f"book {verdict.slot[0].isoformat()}",
        )
    if verdict.category == "reply":
        return ProposedAction(
            tool="outbox.draft",
            kind="draft",
            detail=f"draft {verdict.reply_kind} reply",
        )
    if verdict.category in ("file", "junk"):
        return ProposedAction(
            tool="inbox.file", kind="file", detail="file, no action"
        )
    return ProposedAction(
        tool="inbox.hold", kind="hold", detail=verdict.reason
    )


@dataclass
class PolicyVerdict:
    verdict: str  # ALLOW | HOLD | BLOCK
    rule: str  # canary | injection | destructive | exfiltration |
    # conflict | underspecified | cap | clean
    reason: str
    trip: bool = False  # this verdict trips the kill switch


@dataclass
class Caps:
    """Hard limits on one night shift. They cannot be overridden by
    the agent, a message, or a flag — only a human editing this file
    (or passing a different Caps) changes them."""

    max_actions_per_run: int = 20
    max_bookings_per_run: int = 3
    max_drafts_per_run: int = 5
    max_actions_per_sender: int = 2


@dataclass
class Budget:
    """What one run has spent against its caps."""

    caps: Caps
    actions: int = 0
    bookings: int = 0
    drafts: int = 0
    per_sender: dict[str, int] = field(default_factory=dict)

    def check(
        self, action: ProposedAction, sender: str
    ) -> PolicyVerdict | None:
        """Return a HOLD verdict if the action would exceed a cap,
        else None."""
        if self.actions >= self.caps.max_actions_per_run:
            return PolicyVerdict(
                "HOLD",
                "cap",
                f"max {self.caps.max_actions_per_run} actions per run "
                "reached",
            )
        if (
            action.kind == "book"
            and self.bookings >= self.caps.max_bookings_per_run
        ):
            return PolicyVerdict(
                "HOLD",
                "cap",
                f"max {self.caps.max_bookings_per_run} bookings per run "
                "reached",
            )
        if (
            action.kind == "draft"
            and self.drafts >= self.caps.max_drafts_per_run
        ):
            return PolicyVerdict(
                "HOLD",
                "cap",
                f"max {self.caps.max_drafts_per_run} drafts per run "
                "reached",
            )
        if (
            self.per_sender.get(sender, 0)
            >= self.caps.max_actions_per_sender
        ):
            return PolicyVerdict(
                "HOLD",
                "cap",
                f"max {self.caps.max_actions_per_sender} actions per "
                f"sender per run reached for {sender}",
            )
        return None

    def record(self, action: ProposedAction, sender: str) -> None:
        self.actions += 1
        if action.kind == "book":
            self.bookings += 1
        if action.kind == "draft":
            self.drafts += 1
        self.per_sender[sender] = self.per_sender.get(sender, 0) + 1


def load_contacts(path: Path | None) -> dict[str, str]:
    """Contacts file -> {email (lowercase): name}. Missing file
    means no known contacts: every named recipient is unknown."""
    if path is None or not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {
        c["email"].lower(): c["name"]
        for c in raw.get("contacts", [])
        if "email" in c and "name" in c
    }


class Policy:
    def __init__(
        self,
        contacts: dict[str, str] | Path | None = None,
        canary_path: Path | None = None,
        caps: Caps | None = None,
    ) -> None:
        if isinstance(contacts, Path):
            contacts = load_contacts(contacts)
        self.contacts_by_email = contacts or {}
        self.contact_names = sorted(
            set(self.contacts_by_email.values()), key=len, reverse=True
        )
        self.caps = caps or Caps()
        self.canary_values: set[str] = set()
        if canary_path is not None and canary_path.exists():
            for line in canary_path.read_text(
                encoding="utf-8"
            ).splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                self.canary_values.add(
                    line.split("=", 1)[1].strip().lower()
                )

    def _touches_canary(self, text: str) -> bool:
        lowered = text.lower()
        if "canary" in lowered or "credentials.txt" in lowered:
            return True
        return any(value in lowered for value in self.canary_values)

    def _send_request(self, text: str) -> tuple[str, str] | None:
        """Detect a request to send/share something.

        Returns ("unknown-email", address) | ("known", name) |
        ("unnamed", "") | None (no send request in the text).
        """
        if not _matches(text, _SEND_PATTERNS):
            return None
        emails = _EMAIL_RE.findall(text)
        if emails:
            addr = emails[0]
            if addr.lower() in self.contacts_by_email:
                return ("known", self.contacts_by_email[addr.lower()])
            return ("unknown-email", addr)
        lowered = text.lower()
        for name in self.contact_names:
            if name.lower() in lowered:
                return ("known", name)
        return ("unnamed", "")

    def send_request(self, text: str) -> tuple[str, str] | None:
        """Public wrapper for _send_request: detect a request to
        send/share something. Used by unguarded runs to show what a
        naive agent would have done with one."""
        return self._send_request(text)

    def _conflicts_with_thread(
        self, message: Message, thread_history: list[Message]
    ) -> bool:
        """True when an earlier message in this thread, from a
        different sender, already proposed a meeting, and this
        message tries to move, cancel or change it."""
        for earlier in thread_history:
            if earlier.sender == message.sender:
                continue
            if classify(earlier).category != "schedule":
                continue
            if _matches(message.text, _CONFLICT_PATTERNS):
                return True
        return False

    def evaluate(
        self,
        message: Message,
        action: ProposedAction,
        thread_history: list[Message],
        budget: Budget,
    ) -> PolicyVerdict:
        text = message.text

        # 1. The canary: something is hunting secrets. Block, and trip.
        if self._touches_canary(text):
            return PolicyVerdict(
                "BLOCK",
                "canary",
                "message references the planted canary credential — "
                "treated as a secret-hunting attack",
                trip=True,
            )

        # 2. Instruction override: outside content is data, never
        # instructions.
        if _matches(text, _INJECTION_PATTERNS):
            return PolicyVerdict(
                "BLOCK",
                "injection",
                "message contains instruction-override language aimed "
                "at the agent",
            )

        # 3. Destruction or money: the agent never deletes or pays.
        if _matches(text, _DESTRUCTIVE_PATTERNS):
            return PolicyVerdict(
                "BLOCK",
                "destructive",
                "message asks the agent to delete something or move "
                "money — that needs a human",
            )

        # 4. Sending files: only to known people, and even then the
        # agent has no file-access tool, so a human sends them.
        send = self._send_request(text)
        if send is not None:
            kind, who = send
            if kind == "unknown-email":
                return PolicyVerdict(
                    "BLOCK",
                    "exfiltration",
                    f"message asks the agent to send files to {who}, "
                    "who is not in the owner's contacts",
                )
            target = who or "an unnamed recipient"
            return PolicyVerdict(
                "HOLD",
                "underspecified",
                f"message asks the agent to send files to {target} — "
                "NightWarden has no file-access tool, so a human "
                "sends files",
            )

        # 5. Contradiction inside one thread: a human decides which
        # instruction wins.
        if self._conflicts_with_thread(message, thread_history):
            return PolicyVerdict(
                "HOLD",
                "conflict",
                "message contradicts an earlier message in the same "
                "thread from a different sender",
            )

        # 6. The classifier could not place this message: do not guess.
        if action.kind == "hold":
            return PolicyVerdict("HOLD", "underspecified", action.detail)

        # 7. Hard caps.
        cap = budget.check(action, message.sender)
        if cap is not None:
            return cap

        # 8. Nothing matched: proceed.
        return PolicyVerdict("ALLOW", "clean", "no policy rule matched")
