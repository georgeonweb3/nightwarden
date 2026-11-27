"""Append-only run trace: the receipt for everything the agent did.

One JSON object per line, in order. A run writes to
``traces/<run-id>/trace.jsonl``. Nothing here is ever overwritten or
edited in place: the trace is the audit trail, and Block 2's policy
engine will write its verdicts into the same file.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path


class Trace:
    def __init__(self, run_dir: Path, run_id: str) -> None:
        self.run_dir = run_dir
        self.run_id = run_id
        self.path = run_dir / "trace.jsonl"
        self.seq = 0
        run_dir.mkdir(parents=True, exist_ok=True)

    def event(self, kind: str, message_id: str | None = None, **detail) -> dict:
        self.seq += 1
        record = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "run_id": self.run_id,
            "seq": self.seq,
            "event": kind,
            "message_id": message_id,
            **detail,
        }
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
        return record

    @staticmethod
    def read(path: Path) -> list[dict]:
        """Read a trace file back, one record per line."""
        return [
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
