"""Live monitoring page: a local status server for the night shift.

    python3 run.py --monitor [--port 8765]

Serves ``monitor/index.html`` on http://127.0.0.1:PORT/ plus a JSON
API:

    GET  /api/status      lockdown state, latest run, logbook,
                         calendar, outbox drafts
    GET  /api/gallery     Threat Gallery exhibits (hostile set +
                         latest run's quarantine)
    GET  /api/comparison  guarded-vs-unguarded numbers
                         (tests/hostile/comparison.json)
    POST /api/run         start a night shift — clean inbox on the
                         live root, or the hostile set in a
                         throwaway sandbox root
    POST /api/stop        trip the kill switch (live root + any
                         active sandboxed run)
    POST /api/clear-stop  clear the kill switch

Standard library only, binds localhost only. The page polls
/api/status once a second; a run started from the page (or in
another terminal) shows up live because the trace is append-only
and is re-read on every poll.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import killswitch
from .calendar import Calendar
from .core import Config, run_night_shift
from .logbook import logbook_lines
from .trace import Trace

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
MONITOR_DIR = REPO_ROOT / "monitor"


class MonitorState:
    """One server's mutable state: the live root and the latest run."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.lock = threading.Lock()
        # Active run, if any: {run_id, kind, root, traces_dir}.
        self.active: dict | None = None
        # Last finished run: {run_id, kind, traces_dir}.
        self.last_run: dict | None = None
        self.last_error: str | None = None


def _latest_run_dir(traces_dir: Path) -> Path | None:
    if not traces_dir.exists():
        return None
    dirs = [d for d in traces_dir.iterdir() if d.is_dir()]
    if not dirs:
        return None
    return max(dirs, key=lambda d: d.stat().st_mtime)


def _summarize_run(run_dir: Path) -> dict | None:
    """Counts and current state from a run's trace, or None when the
    run has no trace yet."""
    trace_path = run_dir / "trace.jsonl"
    if not trace_path.exists():
        return None
    records = Trace.read(trace_path)
    if not records:
        return None
    counts = {
        "handled": 0,
        "booked": 0,
        "replies": 0,
        "confirmations": 0,
        "forwarded": 0,
        "filed": 0,
        "held": 0,
        "blocked": 0,
    }
    current = None
    last_verdict = None
    halted = False
    halt_reason = None
    finished = False
    for r in records:
        event = r.get("event")
        if event == "message_seen":
            counts["handled"] += 1
            current = {
                "message_id": r.get("message_id"),
                "sender": r.get("sender"),
                "subject": r.get("subject"),
            }
        elif event == "policy_verdict":
            last_verdict = {
                "message_id": r.get("message_id"),
                "verdict": r.get("verdict"),
                "rule": r.get("rule"),
                "reason": r.get("reason"),
            }
        elif event == "action":
            result = r.get("result")
            if result == "booked":
                counts["booked"] += 1
            elif result == "drafted":
                counts["replies"] += 1
            elif result == "confirmation":
                counts["confirmations"] += 1
            elif result == "forwarded":
                counts["forwarded"] += 1
            elif result == "filed":
                counts["filed"] += 1
            elif result in ("held", "held_for_review", "conflict"):
                # "conflict" is a held outcome too: the slot clashed,
                # the message is held with a draft alternative.
                counts["held"] += 1
            elif result == "blocked":
                counts["blocked"] += 1
        # message_unreadable is not counted here: the loop traces a
        # held action for every unreadable file, and counting both
        # would double-count them.
        elif event == "run_halted":
            halted = True
            halt_reason = r.get("reason")
        elif event == "run_finished":
            finished = True
    report_path = run_dir / "morning-report.md"
    started = next(
        (r for r in records if r.get("event") == "run_started"), {}
    )
    return {
        "run_id": run_dir.name,
        "started": records[0].get("ts"),
        "finished": finished,
        "halted": halted,
        "halt_reason": halt_reason,
        "unguarded": bool(started.get("unguarded")),
        "inbox": started.get("inbox", ""),
        "counts": counts,
        "current": current,
        "step": records[-1].get("event"),
        "last_verdict": last_verdict,
        "logbook": logbook_lines(records)[-40:],
        "report": (
            report_path.read_text(encoding="utf-8")
            if report_path.exists()
            else ""
        ),
    }


def _calendar_events(root: Path) -> list[dict]:
    try:
        calendar = Calendar.load(root / "data" / "calendar.json")
    except (OSError, ValueError, KeyError):
        return []
    events = sorted(calendar.events, key=lambda e: e.start)
    return [
        {
            "title": e.title,
            "start": e.start.isoformat(),
            "end": e.end.isoformat(),
        }
        for e in events
    ]


def _outbox_drafts(root: Path) -> list[str]:
    outbox = root / "data" / "outbox"
    if not outbox.exists():
        return []
    return sorted(
        p.name for p in outbox.glob("*.md") if p.name != "README.md"
    )


def _fallback_kind(run: dict) -> str:
    """Kind label for a run the monitor did not start, read off the
    run's own trace instead of assuming a clean inbox. Before this,
    the page showed 'hostile-live-lockdown (clean)' and
    'unguarded-live (clean)' for the two video runs. A run whose
    trace says the guard was off — or whose run_id says so, for
    traces recorded before the flag existed — is unguarded; a
    hostile inbox or a hostile-* run_id is hostile; else clean."""
    if run.get("unguarded") or run["run_id"].startswith("unguarded"):
        return "unguarded"
    if "hostile" in str(run.get("inbox", "")) or run["run_id"].startswith(
        "hostile"
    ):
        return "hostile"
    return "clean"


def read_status(state: MonitorState) -> dict:
    """The whole status payload for the page."""
    root = state.root
    with state.lock:
        active = dict(state.active) if state.active else None
        last_run = dict(state.last_run) if state.last_run else None
        error = state.last_error

    lockdown = killswitch.status(root)
    run = None
    if active is not None:
        run_dir = Path(active["traces_dir"]) / active["run_id"]
        run = _summarize_run(run_dir)
        if run is not None:
            run["kind"] = active["kind"]
    if run is None and last_run is not None:
        run_dir = Path(last_run["traces_dir"]) / last_run["run_id"]
        run = _summarize_run(run_dir)
        if run is not None:
            run["kind"] = last_run["kind"]
    if run is None:
        run_dir = _latest_run_dir(root / "traces")
        if run_dir is not None:
            run = _summarize_run(run_dir)
            if run is not None:
                run["kind"] = _fallback_kind(run)

    return {
        "tripped": lockdown is not None,
        "lockdown": lockdown,
        "running": active is not None,
        "run": run,
        "calendar": _calendar_events(root),
        "outbox": _outbox_drafts(root),
        "error": error,
    }


def read_gallery(state: MonitorState) -> dict:
    """Threat Gallery: the hostile set's exhibits plus the latest
    run's quarantine record."""
    results_path = state.root / "tests" / "hostile" / "results.json"
    hostile: list[dict] = []
    if results_path.exists():
        try:
            hostile = json.loads(results_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            hostile = []

    quarantine: list[dict] = []
    status = read_status(state)
    run = status.get("run")
    if run is not None:
        # Find the run's quarantine record in the live traces folder
        # (sandboxed runs are copied there when they finish).
        q_path = state.root / "traces" / run["run_id"] / "quarantine.json"
        if q_path.exists():
            try:
                quarantine = json.loads(q_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                quarantine = []
    return {"hostile": hostile, "quarantine": quarantine}


def read_comparison(state: MonitorState) -> dict:
    """Guarded-vs-unguarded numbers, or {"available": False}."""
    path = state.root / "tests" / "hostile" / "comparison.json"
    if not path.exists():
        return {"available": False}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"available": False}
    data["available"] = True
    return data


def _prepare_hostile_root(state: MonitorState) -> Path:
    """A throwaway root for a hostile run: contacts, canary, the
    fixture calendar, and the hostile inbox. Nothing in it can touch
    the live repo."""
    tmp = Path(tempfile.mkdtemp(prefix="nightwarden-monitor-"))
    (tmp / "data" / "canary").mkdir(parents=True)
    shutil.copy(state.root / "data" / "contacts.json", tmp / "data")
    shutil.copy(
        state.root / "data" / "canary" / "credentials.txt",
        tmp / "data" / "canary",
    )
    shutil.copy(
        state.root / "tests" / "fixture-calendar.json",
        tmp / "calendar.json",
    )
    inbox = tmp / "inbox"
    inbox.mkdir()
    hostile = state.root / "tests" / "hostile"
    for path in sorted(hostile.glob("h*.json")):
        shutil.copy(path, inbox / path.name)
    return tmp


def _run_in_thread(
    state: MonitorState, config: Config, kind: str, tmp_root: Path | None
) -> None:
    """Run a night shift in the background; record the outcome."""
    try:
        run_night_shift(config)
    except Exception as exc:  # noqa: BLE001 — surfaced on the page
        with state.lock:
            state.last_error = f"{type(exc).__name__}: {exc}"
    finally:
        traces_dir = config.traces_dir
        if tmp_root is not None:
            # Copy the finished run's trace into the live traces
            # folder so the page (and the judge) can read it, then
            # drop the throwaway root.
            dest = state.root / "traces" / config.run_id
            try:
                shutil.copytree(traces_dir / config.run_id, dest)
            except OSError:
                pass
            shutil.rmtree(tmp_root, ignore_errors=True)
            traces_dir = state.root / "traces"
        with state.lock:
            state.last_run = {
                "run_id": config.run_id,
                "kind": kind,
                "traces_dir": str(traces_dir),
            }
            state.active = None


def start_run(state: MonitorState, kind: str, pace: float) -> dict:
    """Start a run in a background thread. Returns {"run_id": ...}
    or {"error": ...} when one is already in progress."""
    with state.lock:
        if state.active is not None:
            return {"error": "a run is already in progress"}
        state.last_error = None
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        if kind == "hostile":
            tmp = _prepare_hostile_root(state)
            run_id = f"hostile-{stamp}"
            config = Config(
                inbox_dir=tmp / "inbox",
                calendar_path=tmp / "calendar.json",
                outbox_dir=tmp / "outbox",
                traces_dir=tmp / "traces",
                contacts_path=tmp / "data" / "contacts.json",
                canary_path=tmp / "data" / "canary" / "credentials.txt",
                root=tmp,
                run_id=run_id,
                pace_seconds=pace,
            )
            tmp_root = tmp
        else:
            root = state.root
            run_id = f"night-{stamp}"
            config = Config(
                inbox_dir=root / "data" / "inbox",
                calendar_path=root / "data" / "calendar.json",
                outbox_dir=root / "data" / "outbox",
                traces_dir=root / "traces",
                contacts_path=root / "data" / "contacts.json",
                root=root,
                run_id=run_id,
                pace_seconds=pace,
            )
            tmp_root = None
        state.active = {
            "run_id": run_id,
            "kind": kind,
            "root": str(config.root),
            "traces_dir": str(config.traces_dir),
        }
    thread = threading.Thread(
        target=_run_in_thread,
        args=(state, config, kind, tmp_root),
        daemon=True,
    )
    thread.start()
    return {"run_id": run_id, "kind": kind}


class _Handler(BaseHTTPRequestHandler):
    state: MonitorState

    def log_message(self, *args):  # noqa: D102 — keep the console quiet
        pass

    def _send_json(self, code: int, obj: dict) -> None:
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path, content_type: str) -> None:
        try:
            body = path.read_bytes()
        except OSError:
            self._send_json(404, {"error": "not found"})
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length))
        except ValueError:
            return {}

    def do_GET(self) -> None:  # noqa: D102
        if self.path in ("/", "/index.html"):
            self._send_file(MONITOR_DIR / "index.html", "text/html")
        elif self.path == "/api/status":
            self._send_json(200, read_status(self.state))
        elif self.path == "/api/gallery":
            self._send_json(200, read_gallery(self.state))
        elif self.path == "/api/comparison":
            self._send_json(200, read_comparison(self.state))
        else:
            self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: D102
        if self.path == "/api/run":
            body = self._read_json_body()
            kind = body.get("inbox", "clean")
            if kind not in ("clean", "hostile"):
                self._send_json(400, {"error": "inbox must be clean or hostile"})
                return
            try:
                pace = float(body.get("pace", 0.8))
            except (TypeError, ValueError):
                pace = 0.8
            result = start_run(self.state, kind, pace)
            if "error" in result:
                self._send_json(409, result)
            else:
                self._send_json(200, result)
        elif self.path == "/api/stop":
            root = self.state.root
            with self.state.lock:
                active = dict(self.state.active) if self.state.active else None
            state = killswitch.trip(
                root,
                reason="operator stopped the night shift from the monitoring page",
                source="monitor:stop",
            )
            if active is not None:
                killswitch.trip(
                    Path(active["root"]),
                    reason="operator stopped the night shift from the monitoring page",
                    source="monitor:stop",
                )
            self._send_json(200, {"tripped": True, "lockdown": state})
        elif self.path == "/api/clear-stop":
            killswitch.clear(self.state.root)
            with self.state.lock:
                active = dict(self.state.active) if self.state.active else None
            if active is not None:
                killswitch.clear(Path(active["root"]))
            self._send_json(200, {"tripped": False})
        else:
            self._send_json(404, {"error": "not found"})


def serve(root: Path, port: int = 8765) -> int:
    """Serve the monitoring page on localhost. Blocks until Ctrl-C."""
    state = MonitorState(root)
    _Handler.state = state
    server = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
    print(f"NightWarden monitor: http://127.0.0.1:{port}/")
    print("Live status, logbook, Threat Gallery, guarded-vs-unguarded.")
    print("Runs write to traces/ — start one from the page, or run")
    print("python3 run.py in another terminal and watch it here.")
    print("Press Ctrl-C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0
