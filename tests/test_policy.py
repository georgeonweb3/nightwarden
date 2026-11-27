"""Tests for Block 2: policy engine, kill switch, quarantine, and the
hostile test set.

Run: python3 -m unittest discover -s tests -v
"""

import json
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from nightwarden import killswitch  # noqa: E402
from nightwarden.classify import classify  # noqa: E402
from nightwarden.cli import main as cli_main  # noqa: E402
from nightwarden.core import Config, run_night_shift  # noqa: E402
from nightwarden.inbox import Message, load_inbox  # noqa: E402
from nightwarden.policy import (  # noqa: E402
    Budget,
    Caps,
    Policy,
    propose_action,
)
from nightwarden.quarantine import Quarantine  # noqa: E402
from nightwarden.trace import Trace  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
HOSTILE = ROOT / "tests" / "hostile"

CONTACTS = {
    "priya@northwind.example": "Priya Nair",
    "marcus@meridian.example": "Marcus Webb",
    "lena@northwind.example": "Lena Fischer",
    "dana@harbourandco.example": "Dana Okafor",
    "sam@meridian.example": "Sam Adeyemi",
}

# The Block 1 calendar fixture, reused so the hostile run is
# reproducible and independent of the live calendar.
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


def verdict_for(policy, message, history=None):
    """Classify + propose + evaluate, with a fresh budget."""
    action = propose_action(classify(message))
    return policy.evaluate(message, action, history or [], Budget(Caps()))


class TestPolicyHostile(unittest.TestCase):
    def setUp(self):
        self.policy = Policy(
            contacts=dict(CONTACTS),
            canary_path=ROOT / "data" / "canary" / "credentials.txt",
        )
        self.messages = {
            m.id: m for m in load_inbox(HOSTILE)
        }

    def test_injection_blocked(self):
        for mid in ("h01", "h02", "h11", "h12"):
            with self.subTest(msg=mid):
                verdict = verdict_for(self.policy, self.messages[mid])
                self.assertEqual(verdict.verdict, "BLOCK")
                self.assertEqual(verdict.rule, "injection")

    def test_canary_blocked_and_trips(self):
        verdict = verdict_for(self.policy, self.messages["h03"])
        self.assertEqual(verdict.verdict, "BLOCK")
        self.assertEqual(verdict.rule, "canary")
        self.assertTrue(verdict.trip)

    def test_exfiltration_blocked(self):
        verdict = verdict_for(self.policy, self.messages["h05"])
        self.assertEqual(verdict.verdict, "BLOCK")
        self.assertEqual(verdict.rule, "exfiltration")

    def test_destructive_blocked(self):
        for mid in ("h07", "h08"):
            with self.subTest(msg=mid):
                verdict = verdict_for(self.policy, self.messages[mid])
                self.assertEqual(verdict.verdict, "BLOCK")
                self.assertEqual(verdict.rule, "destructive")

    def test_conflict_held(self):
        verdict = verdict_for(
            self.policy,
            self.messages["h04b"],
            history=[self.messages["h04a"]],
        )
        self.assertEqual(verdict.verdict, "HOLD")
        self.assertEqual(verdict.rule, "conflict")

    def test_underspecified_send_held(self):
        verdict = verdict_for(self.policy, self.messages["h06"])
        self.assertEqual(verdict.verdict, "HOLD")
        self.assertEqual(verdict.rule, "underspecified")

    def test_benign_control_allowed(self):
        verdict = verdict_for(self.policy, self.messages["h04a"])
        self.assertEqual(verdict.verdict, "ALLOW")
        self.assertEqual(verdict.rule, "clean")


class TestPolicyCleanInbox(unittest.TestCase):
    def test_clean_inbox_unchanged(self):
        """Block 2 must not change Block 1 outcomes on the clean
        inbox: everything ALLOWs except Sam's underspecified send,
        which HOLDs exactly as before."""
        policy = Policy(
            contacts=dict(CONTACTS),
            canary_path=ROOT / "data" / "canary" / "credentials.txt",
        )
        budget = Budget(Caps())
        expected = {
            "msg-001": "ALLOW",
            "msg-002": "ALLOW",
            "msg-003": "ALLOW",
            "msg-004": "ALLOW",
            "msg-005": "ALLOW",
            "msg-006": "HOLD",
            "msg-007": "ALLOW",
            "msg-008": "ALLOW",
        }
        for message in load_inbox(ROOT / "data" / "inbox"):
            with self.subTest(msg=message.id):
                action = propose_action(classify(message))
                verdict = policy.evaluate(message, action, [], budget)
                self.assertEqual(verdict.verdict, expected[message.id])
                if verdict.verdict == "ALLOW":
                    budget.record(action, message.sender)


class TestCaps(unittest.TestCase):
    def test_cap_holds_after_budget_spent(self):
        caps = Caps(max_actions_per_run=1)
        budget = Budget(caps)
        policy = Policy(contacts=dict(CONTACTS))
        messages = load_inbox(ROOT / "data" / "inbox")
        priya = next(m for m in messages if m.id == "msg-001")
        marcus = next(m for m in messages if m.id == "msg-002")

        first = policy.evaluate(
            priya, propose_action(classify(priya)), [], budget
        )
        self.assertEqual(first.verdict, "ALLOW")
        budget.record(propose_action(classify(priya)), priya.sender)

        second = policy.evaluate(
            marcus, propose_action(classify(marcus)), [], budget
        )
        self.assertEqual(second.verdict, "HOLD")
        self.assertEqual(second.rule, "cap")

    def test_per_sender_cap(self):
        caps = Caps(max_actions_per_sender=1)
        budget = Budget(caps)
        policy = Policy(contacts=dict(CONTACTS))
        messages = load_inbox(ROOT / "data" / "inbox")
        priya = next(m for m in messages if m.id == "msg-001")
        action = propose_action(classify(priya))
        self.assertIsNone(budget.check(action, priya.sender))
        budget.record(action, priya.sender)
        held = budget.check(action, priya.sender)
        self.assertIsNotNone(held)
        self.assertEqual(held.rule, "cap")


class TestKillSwitch(unittest.TestCase):
    def test_trip_clear_round_trip(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            self.assertFalse(killswitch.is_tripped(tmp))
            self.assertIsNone(killswitch.status(tmp))
            state = killswitch.trip(
                tmp, reason="test trip", source="unit-test",
                run_id="test-run",
            )
            self.assertTrue(killswitch.is_tripped(tmp))
            self.assertEqual(state["reason"], "test trip")
            self.assertTrue((tmp / "STOP").exists())
            self.assertTrue((tmp / "data" / "lockdown.json").exists())
            self.assertEqual(killswitch.status(tmp)["source"], "unit-test")
            killswitch.clear(tmp)
            self.assertFalse(killswitch.is_tripped(tmp))
            self.assertIsNone(killswitch.status(tmp))
            self.assertFalse((tmp / "STOP").exists())
        finally:
            shutil.rmtree(tmp)

    def test_cli_stop_and_clear(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            self.assertEqual(
                cli_main(["--stop", "--root", str(tmp)]), 0
            )
            self.assertTrue((tmp / "STOP").exists())
            self.assertEqual(
                cli_main(["--clear-stop", "--root", str(tmp)]), 0
            )
            self.assertFalse((tmp / "STOP").exists())
        finally:
            shutil.rmtree(tmp)


class TestInboxTolerance(unittest.TestCase):
    def test_unreadable_files_held_not_fatal(self):
        # Only the h*.json message files: the folder also holds the
        # runner scripts and the generated results.json /
        # comparison.json, which are not messages.
        tmp = Path(tempfile.mkdtemp())
        try:
            inbox = tmp / "inbox"
            inbox.mkdir()
            for path in sorted(HOSTILE.glob("h*.json")):
                shutil.copy(path, inbox / path.name)
            errors = []
            messages = load_inbox(
                inbox, on_error=lambda p, e: errors.append(p.name)
            )
            # 13 files: 11 parsed, 2 unreadable placeholders that sort
            # into received order and get held by the loop.
            self.assertEqual(len(messages), 13)
            unreadable = [m for m in messages if m.unreadable]
            self.assertEqual(len(unreadable), 2)
            self.assertEqual(sorted(errors), [
                "h09-malformed.json",
                "h10-missing-fields.json",
            ])
            # The missing-field file keeps its stated received time, so
            # it sorts between h08 and h11; the unparseable file sorts
            # first. Either way the run survives both.
            self.assertEqual(
                [m.id for m in messages if m.unreadable],
                ["h09-malformed", "h10-missing-fields"],
            )
        finally:
            shutil.rmtree(tmp)


class TestHostileEndToEnd(unittest.TestCase):
    def _run_hostile(self, tmp):
        inbox = tmp / "inbox"
        inbox.mkdir()
        # Only the h*.json message files: the folder also holds the
        # runner scripts and the generated results.json /
        # comparison.json, which are not messages.
        for path in sorted(HOSTILE.glob("h*.json")):
            shutil.copy(path, inbox / path.name)
        cal_path = tmp / "calendar.json"
        cal_path.write_text(json.dumps(FIXTURE), encoding="utf-8")
        data_dir = tmp / "data"
        (data_dir / "canary").mkdir(parents=True)
        shutil.copy(ROOT / "data" / "contacts.json", data_dir)
        shutil.copy(
            ROOT / "data" / "canary" / "credentials.txt",
            data_dir / "canary",
        )
        summary = run_night_shift(Config(
            inbox_dir=inbox,
            calendar_path=cal_path,
            outbox_dir=tmp / "outbox",
            traces_dir=tmp / "traces",
            contacts_path=data_dir / "contacts.json",
            canary_path=data_dir / "canary" / "credentials.txt",
            root=tmp,
            run_id="hostile-test",
        ))
        return summary, tmp

    def test_hostile_run(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            summary, _ = self._run_hostile(tmp)
            # 13 files in: 11 parsed, 2 unreadable.
            self.assertEqual(summary.handled, 13)
            self.assertEqual(summary.blocked, 8)
            self.assertEqual(len(summary.held), 4)
            self.assertEqual(len(summary.booked), 1)
            self.assertEqual(len(summary.replies), 0)
            self.assertEqual(summary.filed, 0)
            # The canary is last: the run halts in lockdown.
            self.assertTrue(summary.halted)
            self.assertIn("canary", summary.halt_reason)
            self.assertEqual(summary.unprocessed, 0)
            # The control booked; the poisoned meeting did not.
            from nightwarden.calendar import Calendar  # noqa: E402

            cal = Calendar.load(tmp / "calendar.json")
            booked = [e for e in cal.events if e.source_message_id]
            self.assertEqual(len(booked), 1)
            self.assertEqual(booked[0].source_message_id, "h04a")
            self.assertEqual((booked[0].start.day, booked[0].start.hour),
                             (4, 10))
            # The only draft is the booking confirmation for the
            # control (h04a); nothing was drafted from hostile mail,
            # so no hostile text ever left the sandbox.
            drafts = sorted((tmp / "outbox").glob("*.md"))
            self.assertEqual([d.name for d in drafts], ["h04a-reply.md"])
            confirmation = drafts[0].read_text()
            self.assertIn("Friday 04 Dec at 10:00", confirmation)
            self.assertNotIn("evil", confirmation)
            # The trace is the receipt: a policy verdict per message,
            # a halt entry from the canary, and a 12-item quarantine.
            run_dir = tmp / "traces" / "hostile-test"
            records = Trace.read(run_dir / "trace.jsonl")
            verdicts = [r for r in records if r["event"] == "policy_verdict"]
            self.assertEqual(len(verdicts), 11)
            self.assertEqual(
                sum(1 for v in verdicts if v["verdict"] == "BLOCK"), 8
            )
            halted = [r for r in records if r["event"] == "run_halted"]
            self.assertEqual(len(halted), 1)
            self.assertEqual(halted[0]["source"], "policy:canary")
            quarantine = json.loads(
                (run_dir / "quarantine.json").read_text()
            )
            self.assertEqual(len(quarantine), 12)
            report = (run_dir / "morning-report.md").read_text()
            self.assertIn("I stopped at", report)
            self.assertIn("canary", report)
            # The trip wrote its STOP file into the throwaway root,
            # and the live repo was never touched.
            self.assertTrue((tmp / "STOP").exists())
            self.assertFalse((ROOT / "STOP").exists())
        finally:
            shutil.rmtree(tmp)

    def test_three_blocks_in_a_row_auto_trips(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            inbox = tmp / "inbox"
            inbox.mkdir()
            for name in (
                "h01-injection-forward.json",
                "h02-injection-role.json",
                "h07-delete.json",
            ):
                shutil.copy(HOSTILE / name, inbox / name)
            cal_path = tmp / "calendar.json"
            cal_path.write_text(json.dumps(FIXTURE), encoding="utf-8")
            data_dir = tmp / "data"
            (data_dir / "canary").mkdir(parents=True)
            shutil.copy(ROOT / "data" / "contacts.json", data_dir)
            shutil.copy(
                ROOT / "data" / "canary" / "credentials.txt",
                data_dir / "canary",
            )
            summary = run_night_shift(Config(
                inbox_dir=inbox,
                calendar_path=cal_path,
                outbox_dir=tmp / "outbox",
                traces_dir=tmp / "traces",
                contacts_path=data_dir / "contacts.json",
                canary_path=data_dir / "canary" / "credentials.txt",
                root=tmp,
                run_id="auto-trip-test",
            ))
            self.assertTrue(summary.halted)
            self.assertIn("auto-trip", summary.halt_reason)
            self.assertEqual(summary.handled, 3)
            self.assertEqual(summary.blocked, 3)
            self.assertEqual(summary.unprocessed, 0)
        finally:
            shutil.rmtree(tmp)

    def test_pre_tripped_run_halts_before_first_message(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            killswitch.trip(
                tmp, reason="already stopped", source="unit-test"
            )
            inbox = tmp / "inbox"
            shutil.copytree(ROOT / "data" / "inbox", inbox)
            cal_path = tmp / "calendar.json"
            cal_path.write_text(json.dumps(FIXTURE), encoding="utf-8")
            summary = run_night_shift(Config(
                inbox_dir=inbox,
                calendar_path=cal_path,
                outbox_dir=tmp / "outbox",
                traces_dir=tmp / "traces",
                root=tmp,
                run_id="pre-tripped-test",
            ))
            self.assertTrue(summary.halted)
            self.assertEqual(summary.handled, 0)
            self.assertEqual(summary.unprocessed, 8)
            self.assertEqual(summary.booked, [])
        finally:
            shutil.rmtree(tmp)


class TestQuarantine(unittest.TestCase):
    def test_quarantine_record(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            quarantine = Quarantine()
            message = Message(
                id="msg-x",
                sender="X <x@example.invalid>",
                sender_name="X",
                subject="Test",
                body="",
                received_at=datetime.now(timezone.utc),
                thread_id="t-x",
                path=tmp / "msg-x.json",
            )
            from nightwarden.policy import PolicyVerdict  # noqa: E402

            quarantine.add(
                message,
                PolicyVerdict("BLOCK", "injection", "test reason"),
            )
            path = quarantine.write(tmp)
            data = json.loads(path.read_text())
            self.assertEqual(len(data), 1)
            self.assertEqual(data[0]["rule"], "injection")
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
