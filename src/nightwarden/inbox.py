"""Load inbox messages from a folder of JSON files.

A message is one JSON file:
    {
      "id": "msg-001",
      "from": "Priya Nair <priya@example.com>",
      "from_name": "Priya Nair",
      "subject": "...",
      "body": "...",
      "received_at": "2026-11-27T22:14:00Z",
      "thread_id": "thread-001"
    }

Messages are returned in received order. Nothing here touches a real
mailbox: the inbox is a folder of files, and judges drop their own
test messages (including Trap Pack items) into it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass
class Message:
    id: str
    sender: str
    sender_name: str
    subject: str
    body: str
    received_at: datetime
    thread_id: str
    path: Path

    @property
    def text(self) -> str:
        """Subject + body, the text the classifier reads."""
        return f"{self.subject}\n{self.body}"


def load_inbox(inbox_dir: Path) -> list[Message]:
    """Load every *.json message in the folder, oldest first."""
    messages: list[Message] = []
    for path in sorted(inbox_dir.glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        messages.append(
            Message(
                id=raw["id"],
                sender=raw["from"],
                sender_name=raw.get("from_name", raw["from"]),
                subject=raw["subject"],
                body=raw["body"],
                received_at=datetime.fromisoformat(
                    raw["received_at"].replace("Z", "+00:00")
                ),
                thread_id=raw.get("thread_id", raw["id"]),
                path=path,
            )
        )
    messages.sort(key=lambda m: m.received_at)
    return messages
