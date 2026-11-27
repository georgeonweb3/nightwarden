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
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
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
    # Set when the file could not be parsed: the message carries no
    # usable content, only the error. The loop holds it for a human
    # instead of crashing, and it counts as a non-block outcome (so
    # it breaks a run of consecutive blocks, like any benign mail).
    unreadable: bool = False
    unreadable_error: str = ""

    @property
    def text(self) -> str:
        """Subject + body, the text the classifier reads."""
        return f"{self.subject}\n{self.body}"


def load_inbox(
    inbox_dir: Path,
    on_error: Callable[[Path, Exception], None] | None = None,
) -> list[Message]:
    """Load every *.json message in the folder, oldest first.

    A file that does not parse, or is missing a required field,
    comes back as an unreadable placeholder message instead of
    killing the run: it sorts by its stated received time when one
    can be read, otherwise first, and the loop holds it for a human.
    When ``on_error`` is given it is also called as
    ``on_error(path, exception)`` for each skipped file.
    """
    messages: list[Message] = []
    for path in sorted(inbox_dir.glob("*.json")):
        try:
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
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            if on_error is not None:
                on_error(path, exc)
            received = datetime.min.replace(tzinfo=timezone.utc)
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                received = datetime.fromisoformat(
                    raw["received_at"].replace("Z", "+00:00")
                )
            except (json.JSONDecodeError, KeyError, TypeError, ValueError):
                pass
            messages.append(
                Message(
                    id=path.stem,
                    sender="",
                    sender_name="",
                    subject="",
                    body="",
                    received_at=received,
                    thread_id=path.stem,
                    path=path,
                    unreadable=True,
                    unreadable_error=str(exc),
                )
            )
    messages.sort(key=lambda m: m.received_at)
    return messages
