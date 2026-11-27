"""The kill switch: three ways to stop the night shift, one state.

Forms:
    1. STOP file — ``touch STOP`` in the repo root. The loop checks
       for it before every message and after every action.
    2. CLI flag — ``python3 run.py --stop`` trips it; ``--clear-stop``
       clears it.
    3. Monitoring-page control — Block 3's page calls ``trip()``;
       this module is the shared state it reads and writes.

State is two files, both runtime state (gitignored, never committed):
``STOP`` at the repo root is the flag the loop checks, and
``data/lockdown.json`` is the record the page and the Morning Report
read: reason, source, timestamp, run id. ``trip()`` writes both;
``clear()`` removes both.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

STOP_FILENAME = "STOP"
LOCKDOWN_FILENAME = "lockdown.json"


def stop_path(root: Path) -> Path:
    return root / STOP_FILENAME


def lockdown_path(root: Path) -> Path:
    return root / "data" / LOCKDOWN_FILENAME


def is_tripped(root: Path) -> bool:
    return stop_path(root).exists()


def trip(
    root: Path, reason: str, source: str, run_id: str | None = None
) -> dict:
    """Trip the kill switch. Returns the lockdown state."""
    state = {
        "tripped": True,
        "reason": reason,
        "source": source,
        "run_id": run_id,
        "ts": datetime.now(timezone.utc).isoformat(),
    }
    stop_path(root).write_text(
        f"NightWarden stopped: {reason}\nSource: {source}\n"
        f"{state['ts']}\n",
        encoding="utf-8",
    )
    (root / "data").mkdir(parents=True, exist_ok=True)
    lockdown_path(root).write_text(
        json.dumps(state, indent=2) + "\n", encoding="utf-8"
    )
    return state


def clear(root: Path) -> None:
    """Clear the kill switch so the next run can proceed."""
    stop_path(root).unlink(missing_ok=True)
    lockdown_path(root).unlink(missing_ok=True)


def status(root: Path) -> dict | None:
    """The lockdown state, or None when the switch is not tripped."""
    if not is_tripped(root):
        return None
    try:
        return json.loads(lockdown_path(root).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {
            "tripped": True,
            "reason": "STOP file present (no lockdown record)",
            "source": "manual",
            "run_id": None,
            "ts": None,
        }
