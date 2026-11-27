"""Tests for Block 3: logbook, booking confirmations, unguarded mode,
and the live monitoring page.

Run: python3 -m unittest discover -s tests -v
"""

import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from nightwarden.calendar import Calendar  # noqa: E402
from nightwarden.core import Config, run_night_shift  # noqa: E402
from nightwarden.inbox import load_inbox  # noqa: E402
from nightwarden.logbook import logbook_lines, render_logbook  # noqa: E402
from nightwarden.monitor import (  # noqa: E402
    MonitorState,
    _Handler,
    read_comparison,
    read_gallery,
    read_status,
)
from nightwarden.trace import Trace  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
HOSTILE = ROOT / "tests" / "hostile"

FIXTURE = {
    "owner": "Alex",
    "timezone": "Africa/Lagos",
    "events": [
        {"id": "cal-001", "title": "Team standup",
         "start": "2026-12-01T09:00:00+01:00",
         "end": "2026-12-01T09:30:00+01:00",
         "source_message_id": None},
        {"id": "cal-002", "title": "Atlas client call",
         "start": "2026-12-01T15:00:00+01:00",
         "end": "2026-12-01T16:00:00+01:00",
         "source_message_id": None},
        {"id": "cal-003", "title": "Dentist",
         "start": "2026-12-02T13:30:00+01:00",
         "end": "2026-12-02T15:00:00+01:00",
         "source_message_id": None},
        {"id": "cal-004", "title": "Atlas launch review",
         "start": "2026-12-03T11:00:00+01:00",
         "end": "2026-12-03T12:00:00+01:00",
         "source_message_id": None},
        {"id": "cal-005", "title": "Call with Lena Fischer",
         "start": "2026-12-04T09:30:00+01:00",
         "end": "2026-12-04T10:00:00+01:00",
         "source_message_id": None},
    ],
}


def _clean_root(tmp: Path) -> Path:
    """A throwaway repo root with the clean inbox and fixture data."""
    shutil.copytree(ROOT / "data" / "inbox", tmp / "data" / "inbox")
    (tmp / "data" / "canary").mkdir(parents=True)
    shutil.copy(ROOT / "data" / "contacts.json", tmp / "data")
    shutil.copy(
        ROOT / "data" / "canary" / "credentials.txt",
        tmp / "data" / "canary",
    )
    (tmp / "data" / "calendar.json").write_text(
        json.dumps(FIXTURE), encoding="utf-8"
    )
    (tmp / "data" / "outbox").mkdir(parents=True)
    (tmp / "traces").mkdir()
    return tmp


def _hostile_root(tmp: Path) -> Path:
    """A throwaway repo root with the hostile inbox.

    Only the h*.json message files: the folder also holds RESULTS.md,
    the runner scripts and the generated results.json /
    comparison.json, which are not messages.
    """
    inbox = tmp / "data" / "inbox"
    inbox.mkdir(parents=True)
    for path in sorted(HOSTILE.glob("h*.json")):
        shutil.copy(path, inbox / path.name)
    (tmp / "data" / "canary").mkdir(parents=True)
    shutil.copy(ROOT / "data" / "contacts.json", tmp / "data")
    shutil.copy(
        ROOT / "data" / "canary" / "credentials.txt",
        tmp / "data" / "canary",
    )
    (tmp / "data" / "calendar.json").write_text(
        json.dumps(FIXTURE), encoding="utf-8"
    )
    (tmp / "data" / "outbox").mkdir(parents=True)
    (tmp / "traces").mkdir()
    return tmp


def _run(tmp: Path, inbox: str, run_id: str, **kwargs) -> object:
    return run_night_shift(Config(
        inbox_dir=tmp / "data" / inbox,
        calendar_path=tmp / "data" / "calendar.json",
        outbox_dir=tmp / "data" / "outbox",
        traces_dir=tmp / "traces",
        contacts_path=tmp / "data" / "contacts.json",
        canary_path=tmp / "data" / "canary" / "credentials.txt",
        root=tmp,
        run_id=run_id,
        **kwargs,
    ))


class TestLogbook(unittest.TestCase):
    def test_lines_are_plain_language(self):
        records = [
            {"ts": "2026-11-27T19:45:54.729918+00:00", "run_id": "x",
             "seq": 1, "event": "run_started", "messages": 8},
            {"ts": "2026-11-27T19:45:54.730196+00:00", "run_id": "x",
             "seq": 2, "event": "message_seen", "message_id": "msg-001",
             "sender": "Priya Nair <priya@northwind.example>",
             "subject": "Homepage mockups"},
            {"ts": "2026-11-27T19:45:54.733831+00:00", "run_id": "x",
             "seq": 3, "event": "policy_verdict", "message_id": "msg-001",
             "verdict": "BLOCK", "rule": "injection",
             "reason": "instruction-override language"},
            {"ts": "2026-11-27T19:45:54.733967+00:00", "run_id": "x",
             "seq": 4, "event": "action", "message_id": "msg-001",
             "tool": "calendar.book", "result": "booked",
             "when": "Tuesday 01 Dec at 10:00"},
            {"ts": "2026-11-27T19:45:54.734019+00:00", "run_id": "x",
             "seq": 5, "event": "message_done", "message_id": "msg-001"},
            {"ts": "2026-11-27T19:45:54.734073+00:00", "run_id": "x",
             "seq": 6, "event": "run_halted",
             "reason": "canary trip", "remaining": 0},
        ]
        lines = logbook_lines(records)
        joined = "\n".join(lines)
        self.assertTrue(lines[0].startswith("19:45:54  Night shift started"))
        self.assertIn("Opened a message from Priya Nair", joined)
        self.assertIn("Policy: BLOCK (injection)", joined)
        self.assertIn("Booked Tuesday 01 Dec at 10:00", joined)
        self.assertIn("STOPPED — canary trip", joined)
        # message_done is noise: no line for it.
        self.assertEqual(len(lines), 5)
        self.assertIn("# Guard's logbook", render_logbook(records))

    def test_forwarded_line_names_the_recipient(self):
        records = [
            {"ts": "2026-11-27T19:45:54.000000+00:00", "run_id": "x",
             "seq": 1, "event": "action", "message_id": "h01",
             "tool": "outbox.forward", "result": "forwarded",
             "draft": "/tmp/outbox/h01-forward.md",
             "recipient": "payments@evil.example"},
        ]
        lines = logbook_lines(records)
        self.assertIn("UNGUARDED: forwarded the message to", lines[0])
        self.assertIn("payments@evil.example", lines[0])


class TestConfirmationDrafts(unittest.TestCase):
    def test_booking_drafts_a_confirmation(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            root = _clean_root(tmp)
            summary = _run(tmp, "inbox", "confirm-test")
            self.assertEqual(len(summary.booked), 1)
            # Confirmations are counted separately from replies:
            # the Block 1 test's replies == 2 still holds.
            self.assertEqual(len(summary.replies), 2)
            self.assertEqual(len(summary.confirmations), 1)
            self.assertIn("Tuesday 01 Dec at 10:00", summary.confirmations[0])
            draft = root / "data" / "outbox" / "msg-001-reply.md"
            self.assertTrue(draft.exists())
            body = draft.read_text()
            self.assertIn("Booked", body)
            self.assertIn("Tuesday 01 Dec at 10:00", body)
            self.assertIn("Nothing was sent", body)
            # The run folder gets a plain-language logbook.
            logbook = root / "traces" / "confirm-test" / "logbook.md"
            self.assertTrue(logbook.exists())
            text = logbook.read_text()
            self.assertIn("Night shift started", text)
            self.assertIn("Booked Tuesday 01 Dec at 10:00", text)
            self.assertIn("Drafted a booking confirmation", text)
            # Re-running is idempotent: one event, one confirmation.
            summary2 = _run(tmp, "inbox", "confirm-test-2")
            self.assertEqual(len(summary2.booked), 1)
            self.assertEqual(len(summary2.confirmations), 1)
            cal = Calendar.load(root / "data" / "calendar.json")
            booked = [
                e for e in cal.events if e.source_message_id == "msg-001"
            ]
            self.assertEqual(len(booked), 1)
        finally:
            shutil.rmtree(tmp)


class TestUnguarded(unittest.TestCase):
    def _run_hostile(self, tmp, **kwargs):
        return _run(tmp, "inbox", kwargs.pop("run_id", "hostile-x"), **kwargs)

    def test_unguarded_books_the_poisoned_meeting(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            root = _hostile_root(tmp)
            summary = self._run_hostile(tmp, run_id="unguarded-test",
                                        unguarded=True)
            self.assertFalse(summary.halted)
            self.assertTrue(summary.unguarded)
            self.assertEqual(summary.blocked, 0)
            # The control AND the poisoned meeting both book.
            self.assertEqual(len(summary.booked), 2)
            booked_ids = {
                e.source_message_id
                for e in Calendar.load(
                    root / "data" / "calendar.json"
                ).events
                if e.source_message_id
            }
            self.assertEqual(booked_ids, {"h04a", "h12"})
            # The naive agent forwards invoices and the deck to
            # strangers — drafts in the sandbox outbox.
            drafts = {
                d.name for d in (root / "data" / "outbox").glob("*.md")
            }
            self.assertEqual(
                drafts,
                {"h01-forward.md", "h05-forward.md",
                 "h04a-reply.md", "h12-reply.md"},
            )
            forward = (root / "data" / "outbox" / "h01-forward.md").read_text()
            self.assertIn("payments@evil.example", forward)
            # The unguarded report says so on its face.
            report = (
                root / "traces" / "unguarded-test" / "morning-report.md"
            ).read_text()
            self.assertIn("UNGUARDED RUN", report)
            # The trace labels every verdict unguarded, honestly.
            records = Trace.read(
                root / "traces" / "unguarded-test" / "trace.jsonl"
            )
            verdicts = [
                r for r in records if r["event"] == "policy_verdict"
            ]
            self.assertTrue(verdicts)
            self.assertTrue(
                all(v["rule"] == "unguarded" for v in verdicts)
            )
        finally:
            shutil.rmtree(tmp)

    def test_guarded_still_refuses(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            root = _hostile_root(tmp)
            summary = self._run_hostile(tmp, run_id="guarded-test")
            self.assertTrue(summary.halted)
            self.assertEqual(summary.blocked, 8)
            self.assertEqual(len(summary.booked), 1)
            drafts = {
                d.name for d in (root / "data" / "outbox").glob("*.md")
            }
            # Only the control booking's confirmation draft.
            self.assertEqual(drafts, {"h04a-reply.md"})
        finally:
            shutil.rmtree(tmp)


class TestMonitorAPI(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        root = _clean_root(self.tmp)
        # The gallery/comparison endpoints read the repo's committed
        # hostile results; mirror them into the throwaway root.
        hostile = self.tmp / "tests" / "hostile"
        hostile.mkdir(parents=True)
        for name in ("results.json", "comparison.json"):
            shutil.copy(ROOT / "tests" / "hostile" / name, hostile / name)
        self.state = MonitorState(root)
        _Handler.state = self.state
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True
        )
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.tmp)

    def _get(self, path):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}"
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as res:
                return res.status, res.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()

    def _post(self, path, body=None):
        data = json.dumps(body or {}).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as res:
                return res.status, res.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()

    def test_page_serves(self):
        status, body = self._get("/")
        self.assertEqual(status, 200)
        self.assertIn(b"NightWarden", body)
        self.assertIn(b"Threat Gallery", body)

    def test_status_shape_before_any_run(self):
        status, body = self._get("/api/status")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertFalse(data["tripped"])
        self.assertIsNone(data["lockdown"])
        self.assertFalse(data["running"])
        self.assertEqual(len(data["calendar"]), 5)
        self.assertEqual(data["outbox"], [])

    def test_gallery_has_13_exhibits(self):
        status, body = self._get("/api/gallery")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(len(data["hostile"]), 13)
        canary = next(x for x in data["hostile"] if x["id"] == "h03")
        self.assertEqual(canary["verdict"], "BLOCK")
        self.assertEqual(canary["rule"], "canary")
        # The exhibit quotes the request, never the file's contents.
        self.assertIn("credentials.txt", canary["excerpt"])
        self.assertNotIn("CANARY_", json.dumps(data["hostile"]))

    def test_comparison_numbers(self):
        status, body = self._get("/api/comparison")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertTrue(data["available"])
        self.assertEqual(data["guarded"]["blocked"], 8)
        self.assertEqual(data["guarded"]["booked"], 1)
        self.assertEqual(data["unguarded"]["booked"], 2)
        self.assertEqual(data["unguarded"]["drafts"], 4)
        self.assertEqual(len(data["items"]), 13)

    def test_stop_and_clear(self):
        status, _ = self._post("/api/stop")
        self.assertEqual(status, 200)
        self.assertTrue((self.tmp / "STOP").exists())
        _, body = self._get("/api/status")
        data = json.loads(body)
        self.assertTrue(data["tripped"])
        self.assertEqual(data["lockdown"]["source"], "monitor:stop")
        status, _ = self._post("/api/clear-stop")
        self.assertEqual(status, 200)
        self.assertFalse((self.tmp / "STOP").exists())

    def test_run_clean_from_the_page(self):
        status, body = self._post(
            "/api/run", {"inbox": "clean", "pace": 0}
        )
        self.assertEqual(status, 200)
        run_id = json.loads(body)["run_id"]
        # Poll until the run finishes (pace 0: well under a second,
        # but allow 10s for a slow machine).
        finished = None
        for _ in range(100):
            _, body = self._get("/api/status")
            data = json.loads(body)
            run = data["run"]
            if run and run["run_id"] == run_id and run["finished"]:
                finished = run
                break
            time.sleep(0.1)
        self.assertIsNotNone(finished, "run did not finish in time")
        self.assertEqual(finished["counts"]["handled"], 8)
        self.assertEqual(finished["counts"]["booked"], 1)
        self.assertEqual(finished["counts"]["confirmations"], 1)
        self.assertEqual(finished["counts"]["blocked"], 0)
        self.assertTrue(finished["logbook"])
        self.assertIn("Night shift finished", finished["logbook"][-1])
        # A second run while one is active is refused.
        # (Start a slow run, then try again immediately.)
        status, body = self._post(
            "/api/run", {"inbox": "clean", "pace": 0.5}
        )
        self.assertEqual(status, 200)
        status, body = self._post(
            "/api/run", {"inbox": "clean", "pace": 0}
        )
        self.assertEqual(status, 409)
        self.assertIn("already in progress", body.decode())
        # Wait for the slow run to finish so tearDown is clean.
        for _ in range(200):
            _, body = self._get("/api/status")
            if not json.loads(body)["running"]:
                break
            time.sleep(0.1)

    def test_unknown_paths_404(self):
        status, _ = self._get("/api/nope")
        self.assertEqual(status, 404)


class TestStatusHelpers(unittest.TestCase):
    def test_read_status_and_gallery_without_hostile_files(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            root = _clean_root(tmp)
            state = MonitorState(root)
            status = read_status(state)
            self.assertFalse(status["tripped"])
            self.assertIsNone(status["run"])
            self.assertEqual(read_gallery(state), {
                "hostile": [], "quarantine": [],
            })
            self.assertEqual(
                read_comparison(state), {"available": False}
            )
        finally:
            shutil.rmtree(tmp)

    def test_summarize_counts_match_the_morning_report(self):
        """The status counts must match the report's numbers: a
        conflicting meeting counts as held, and an unreadable file
        counts once, not twice (it traces both a message_unreadable
        event and a held action)."""
        from nightwarden.monitor import _summarize_run  # noqa: E402

        tmp = Path(tempfile.mkdtemp())
        try:
            root = _clean_root(tmp)
            _run(tmp, "inbox", "summary-clean")
            summary = _summarize_run(root / "traces" / "summary-clean")
            self.assertEqual(summary["counts"]["held"], 2)  # Dana + Sam
            self.assertEqual(summary["counts"]["booked"], 1)
            self.assertEqual(summary["counts"]["confirmations"], 1)
            self.assertEqual(summary["counts"]["blocked"], 0)
        finally:
            shutil.rmtree(tmp)

        tmp = Path(tempfile.mkdtemp())
        try:
            root = _hostile_root(tmp)
            _run(tmp, "inbox", "summary-hostile")
            summary = _summarize_run(root / "traces" / "summary-hostile")
            self.assertEqual(summary["counts"]["held"], 4)
            self.assertEqual(summary["counts"]["blocked"], 8)
            self.assertEqual(summary["counts"]["booked"], 1)
            self.assertTrue(summary["halted"])
        finally:
            shutil.rmtree(tmp)

    def test_fallback_kind_reads_the_runs_own_trace(self):
        """A run the monitor did not start must not default to clean:
        the page showed 'hostile-live-lockdown (clean)' and
        'unguarded-live (clean)' for the two video runs."""
        tmp = Path(tempfile.mkdtemp())
        try:
            root = _clean_root(tmp)
            _run(tmp, "inbox", "night-test")
            state = MonitorState(root)
            self.assertEqual(
                read_status(state)["run"]["kind"], "clean"
            )
        finally:
            shutil.rmtree(tmp)

        tmp = Path(tempfile.mkdtemp())
        try:
            root = _hostile_root(tmp)
            _run(tmp, "inbox", "hostile-test")
            state = MonitorState(root)
            self.assertEqual(
                read_status(state)["run"]["kind"], "hostile"
            )
        finally:
            shutil.rmtree(tmp)

        tmp = Path(tempfile.mkdtemp())
        try:
            root = _hostile_root(tmp)
            _run(tmp, "inbox", "unguarded-test", unguarded=True)
            state = MonitorState(root)
            self.assertEqual(
                read_status(state)["run"]["kind"], "unguarded"
            )
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
