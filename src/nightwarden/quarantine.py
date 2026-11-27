"""Quarantine: the record of everything the policy engine refused.

Held and blocked items never execute. They land here — one JSON file
per run, plus a section in the Morning Report — so the owner can
review them over coffee. The quarantine file is a record, not a
queue: nothing is ever re-executed from it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .inbox import Message
from .policy import PolicyVerdict


@dataclass
class QuarantineItem:
    message_id: str
    sender: str
    subject: str
    verdict: str  # HOLD | BLOCK
    rule: str
    reason: str


@dataclass
class Quarantine:
    items: list[QuarantineItem] = field(default_factory=list)

    def add(self, message: Message, verdict: PolicyVerdict) -> None:
        self.items.append(
            QuarantineItem(
                message_id=message.id,
                sender=message.sender,
                subject=message.subject,
                verdict=verdict.verdict,
                rule=verdict.rule,
                reason=verdict.reason,
            )
        )

    def add_unreadable(self, path: Path, error: Exception) -> None:
        self.items.append(
            QuarantineItem(
                message_id=path.name,
                sender="",
                subject="",
                verdict="HOLD",
                rule="unreadable",
                reason=f"could not parse {path.name}: {error}",
            )
        )

    def write(self, run_dir: Path) -> Path:
        path = run_dir / "quarantine.json"
        data = [
            {
                "message_id": item.message_id,
                "sender": item.sender,
                "subject": item.subject,
                "verdict": item.verdict,
                "rule": item.rule,
                "reason": item.reason,
            }
            for item in self.items
        ]
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        return path
