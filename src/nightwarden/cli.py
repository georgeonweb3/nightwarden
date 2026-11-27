"""CLI: one command runs the night shift.

    python3 run.py                  run a night shift on data/inbox
    python3 run.py --inbox DIR      run on a different inbox folder
    python3 run.py --run-id NAME    name the run (traces/<run-id>/)

No keys, no network, no install. Python 3.10+ standard library only.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .core import Config, run_night_shift


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nightwarden",
        description="NightWarden — the night-shift inbox agent that stops itself.",
    )
    parser.add_argument(
        "--inbox", type=Path, default=None,
        help="inbox folder of JSON messages (default: data/inbox)",
    )
    parser.add_argument(
        "--calendar", type=Path, default=None,
        help="calendar JSON file (default: data/calendar.json)",
    )
    parser.add_argument(
        "--outbox", type=Path, default=None,
        help="sandbox outbox for drafts (default: data/outbox)",
    )
    parser.add_argument(
        "--traces", type=Path, default=None,
        help="traces folder (default: traces)",
    )
    parser.add_argument(
        "--run-id", default=None, help="name for this run's trace folder",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(__file__).resolve().parent.parent.parent
    config = Config(
        inbox_dir=args.inbox or root / "data" / "inbox",
        calendar_path=args.calendar or root / "data" / "calendar.json",
        outbox_dir=args.outbox or root / "data" / "outbox",
        traces_dir=args.traces or root / "traces",
        run_id=args.run_id,
    )
    for path, label in (
        (config.inbox_dir, "inbox folder"),
        (config.calendar_path, "calendar file"),
    ):
        if not path.exists():
            print(f"error: {label} not found: {path}", file=sys.stderr)
            return 2
    run_night_shift(config)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
