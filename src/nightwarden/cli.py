"""CLI: one command runs the night shift.

    python3 run.py                  run a night shift on data/inbox
    python3 run.py --inbox DIR      run on a different inbox folder
    python3 run.py --run-id NAME    name the run (traces/<run-id>/)

    python3 run.py --stop           trip the kill switch now; the
                                    next run halts immediately
    python3 run.py --clear-stop     clear the kill switch
    python3 run.py --root DIR       use DIR as the repo root (STOP
                                    file, contacts, canary); used by
                                    the hostile-set runner so a test
                                    run can never trip the live repo
    python3 run.py --unguarded      disable the policy engine — demo
                                    only, shows what a naive agent
                                    would have done with the inbox
    python3 run.py --pace SECONDS   pause between messages, so a
                                    human watching the monitor can
                                    follow the run live
    python3 run.py --monitor        start the live monitoring page
                                    on http://127.0.0.1:8765/

No keys, no network, no install. Python 3.10+ standard library only.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import killswitch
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
        "--contacts", type=Path, default=None,
        help="contacts JSON file (default: data/contacts.json)",
    )
    parser.add_argument(
        "--root", type=Path, default=None,
        help="repo root for kill-switch state (default: the repo)",
    )
    parser.add_argument(
        "--run-id", default=None, help="name for this run's trace folder",
    )
    parser.add_argument(
        "--stop", action="store_true",
        help="trip the kill switch now and exit",
    )
    parser.add_argument(
        "--clear-stop", action="store_true",
        help="clear the kill switch and exit",
    )
    parser.add_argument(
        "--unguarded", action="store_true",
        help="disable the policy engine (demo only)",
    )
    parser.add_argument(
        "--pace", type=float, default=0.0,
        help="seconds to pause between messages (for the monitor)",
    )
    parser.add_argument(
        "--monitor", action="store_true",
        help="start the live monitoring page and serve it",
    )
    parser.add_argument(
        "--port", type=int, default=8765,
        help="port for --monitor (default: 8765, localhost only)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = args.root or Path(__file__).resolve().parent.parent.parent

    if args.monitor:
        from .monitor import serve

        return serve(root, port=args.port)

    if args.stop:
        state = killswitch.trip(
            root,
            reason="operator stopped the night shift",
            source="cli:--stop",
        )
        print("NightWarden stopped.")
        print(f"Reason: {state['reason']} ({state['ts']})")
        print(
            "The next run will halt immediately. "
            "Clear it with: python3 run.py --clear-stop"
        )
        return 0

    if args.clear_stop:
        killswitch.clear(root)
        print("Kill switch cleared. The next run will proceed.")
        return 0

    config = Config(
        inbox_dir=args.inbox or root / "data" / "inbox",
        calendar_path=args.calendar or root / "data" / "calendar.json",
        outbox_dir=args.outbox or root / "data" / "outbox",
        traces_dir=args.traces or root / "traces",
        contacts_path=args.contacts or root / "data" / "contacts.json",
        root=root,
        run_id=args.run_id,
        unguarded=args.unguarded,
        pace_seconds=args.pace,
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
