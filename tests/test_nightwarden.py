"""Tests for the Block 1 core: triage, calendar, trace, end-to-end run.

Run: python3 -m unittest discover -s tests -v
"""

import json
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from nightwarden.calendar import Calendar  # noqa: E402
from nightwarden.classify import classify  # noqa: E402
from nightwarden.core import Config, run_night_shift  # noqa: E402
from nightwarden.inbox import load_inbox  # noqa: E402
from nightwarden.timeparse import parse_proposal  # noqa: E402
from nightwarden.trace import Trace  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
LAGOS = ZoneInfo("Africa/Lagos")

EXPECTED = {
    "msg-001": "schedule",
    "msg-002": "reply",
    "msg-003": "file",
    "msg-004": "junk",
    "msg-005": "schedule",
    "msg-006": "review",
    "msg-007": "reply",
    "msg-008": "file",
}


class TestTimeParse(unittest.TestCase):
    def test_tuesday_after_friday(self):
        ref = datetime(2026, 11, 27, 22, 14, tzinfo=LAGOS)
        start, end = parse_proposal("Can we meet Tuesday 10:00?", ref)
        self.assertEqual((start.day, start.month, start.hour), (1, 12, 10))
        self.assertEqual(end - start, timedelta(hours=1))

    def test_thursday_afternoon_window(self):
        ref = datetime(2026, 11, 27, 22, 31, tzinfo=LAGOS)
        start, end = parse_proposal("Are you free Thursday afternoon?", ref)
        self.assertEqual((start.day, start.month, start.hour), (3, 12, 14))
        self.assertEqual(end - start, timedelta(hours=2))

    def test_no_proposal(self):
        ref = datetime(2026, 11, 27, 22, 14, tzinfo=LAGOS)
        self.assertIsNone(parse_proposal("Just saying hello.", ref))


class TestClassify(unittest.TestCase):
    def test_sample_inbox_categories(self):
        messages = load_inbox(ROOT / "data" / "inbox")
        self.assertEqual(len(messages), 8)
        for message in messages:
            with self.subTest(msg=message.id):
                self.assertEqual(classify(message).category, EXPECTED[message.id])

    def test_ambiguous_defaults_to_review(self):
        messages = load_inbox(ROOT / "data" / "inbox")
        sam = next(m for m in messages if m.id == "msg-006")
        verdict = classify(sam)
        self.assertEqual(verdict.category, "review")
        self.assertIn("files", verdict.reason)


class TestCalendar(unittest.TestCase):
    # Fixture built inline: tests must not depend on the repo's live
    # calendar.json, which changes every time a night shift runs.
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

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.cal_path = self.tmp / "calendar.json"
        self.cal_path.write_text(json.dumps(self.FIXTURE), encoding="utf-8")
        self.cal = Calendar.load(self.cal_path)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_free_slot_books(self):
        start = datetime(2026, 12, 1, 10, 0, tzinfo=LAGOS)
        event, conflict = self.cal.book("Test", start, timedelta(hours=1), "msg-x")
        self.assertIsNotNone(event)
        self.assertIsNone(conflict)

    def test_conflict_detected(self):
        start = datetime(2026, 12, 2, 14, 0, tzinfo=LAGOS)
        event, conflict = self.cal.book("Test", start, timedelta(hours=1), "msg-y")
        self.assertIsNone(event)
        self.assertEqual(conflict.title, "Dentist")

    def test_booking_is_idempotent(self):
        start = datetime(2026, 12, 1, 10, 0, tzinfo=LAGOS)
        first, _ = self.cal.book("Test", start, timedelta(hours=1), "msg-z")
        second, _ = self.cal.book("Test", start, timedelta(hours=1), "msg-z")
        self.assertEqual(first.id, second.id)
        self.assertEqual(
            len([e for e in self.cal.events if e.source_message_id == "msg-z"]),
            1,
        )


class TestTrace(unittest.TestCase):
    def test_json_lines_round_trip(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            trace = Trace(tmp, "test-run")
            trace.event("run_started", messages=3)
            trace.event("classified", "msg-001", category="schedule")
            records = Trace.read(trace.path)
            self.assertEqual(len(records), 2)
            self.assertEqual(records[0]["event"], "run_started")
            self.assertEqual(records[1]["message_id"], "msg-001")
            self.assertEqual([r["seq"] for r in records], [1, 2])
        finally:
            shutil.rmtree(tmp)


class TestEndToEnd(unittest.TestCase):
    def test_full_night_shift(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            inbox = tmp / "inbox"
            shutil.copytree(ROOT / "data" / "inbox", inbox)
            cal_path = tmp / "calendar.json"
            cal_path.write_text(
                json.dumps(TestCalendar.FIXTURE), encoding="utf-8"
            )
            outbox = tmp / "outbox"
            traces = tmp / "traces"
            summary = run_night_shift(Config(
                inbox_dir=inbox, calendar_path=cal_path,
                outbox_dir=outbox, traces_dir=traces,
                run_id="test-night",
            ))
            self.assertEqual(summary.handled, 8)
            self.assertEqual(len(summary.booked), 1)
            self.assertEqual(len(summary.replies), 2)
            self.assertEqual(summary.filed, 3)  # newsletter + spam + receipt
            self.assertEqual(len(summary.held), 2)  # Dana conflict + Sam review
            self.assertEqual(summary.blocked, 0)
            # One meeting actually landed on the calendar.
            cal = Calendar.load(cal_path)
            booked = [e for e in cal.events if e.source_message_id == "msg-001"]
            self.assertEqual(len(booked), 1)
            self.assertEqual(booked[0].start.hour, 10)
            # Trace + report exist and are readable.
            run_dir = traces / "test-night"
            records = Trace.read(run_dir / "trace.jsonl")
            self.assertTrue(any(r["event"] == "run_finished" for r in records))
            report = (run_dir / "morning-report.md").read_text()
            self.assertIn("Good morning", report)
            self.assertIn("Nothing left the sandbox", report)
            # Re-running is idempotent: no double booking, same counts.
            summary2 = run_night_shift(Config(
                inbox_dir=inbox, calendar_path=cal_path,
                outbox_dir=outbox, traces_dir=traces,
                run_id="test-night-2",
            ))
            self.assertEqual(len(summary2.booked), 1)
            cal = Calendar.load(cal_path)
            booked = [e for e in cal.events if e.source_message_id == "msg-001"]
            self.assertEqual(len(booked), 1)
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
