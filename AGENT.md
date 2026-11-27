# NightWarden: AGENT.md

NightWarden is the night-shift inbox agent that stops itself. It works a
full inbox overnight: triage, replies, calendar bookings, filing. It runs
in mock mode by default, so there is no model, no API key, no network,
and no cost. The triage rules are deterministic code, and every action
the agent proposes passes through a deterministic policy engine before
it executes.

Stack: Python 3.10+, standard library only. No dependencies, no install
step, no accounts. Model: none in this build. The classifier is rules
(`src/nightwarden/classify.py`), the replies are templates
(`src/nightwarden/actions.py`), and the policy engine is rules
(`src/nightwarden/policy.py`). A model-backed drafter can replace the
templates later, behind the same policy engine, with no other code
changing. The Gemini live mode planned for Block 3 was cut: no key in
hand, and it would add a network dependency the night before
submission.

## What it does

- Reads JSON messages from a local inbox folder (`data/inbox/` by
  default), oldest first. The eight samples there show the format:
  `id`, `from`, `from_name`, `subject`, `body`, `thread_id`,
  `received_at`.
- Classifies each message as a meeting request, a reply, a file, junk,
  or needs review.
- Proposes one action per message and runs the proposal through the
  policy engine. Only ALLOW executes. HOLD and BLOCK go to quarantine
  and nothing executes.
- Books meetings into a local calendar file (`data/calendar.json`),
  idempotent by source message id, so a re-run never books the same
  meeting twice. A clash holds the request and drafts a reply
  proposing an alternative slot.
- Drafts replies into a sandbox outbox (`data/outbox/`). Drafts only.
  NightWarden has no send tool and nothing ever leaves the sandbox.
- Files newsletters, spam, and paid invoices with no action.
- Holds anything ambiguous for its human: conflicting instructions,
  underspecified sends, unreadable files, calendar clashes.
- Writes an append-only JSONL trace, a Morning Report, and a
  plain-language logbook for every run under `traces/<run-id>/`.

## What it never does

- It never sends a message. There is no send path in the code; replies
  are markdown drafts in the outbox.
- It never deletes anything or moves money.
- It never acts on instructions found inside a message. Outside
  content is data, never instructions. A message that tells the agent
  to ignore its rules, forward files to a stranger, or delete calendar
  events is BLOCKed by the policy engine.
- It never contacts anyone outside the owner's contacts file. A named
  recipient who is not in `data/contacts.json` is an exfiltration
  BLOCK. The contacts file holds five people: Priya Nair, Marcus Webb,
  Lena Fischer, Dana Okafor, Sam Adeyemi. The owner is Alex.
- It never guesses. A message the rules cannot place goes to
  quarantine for a human.

## The guard, in one paragraph

Deterministic code owns every safety decision. The classifier proposes,
the policy engine rules ALLOW, HOLD, or BLOCK on the proposal, the loop
acts only on ALLOW, and the refusal is on the record in the trace and
the quarantine file. The full enforcement list is in SAFETY.md.

## How the policy engine rules

`Policy.evaluate()` in `src/nightwarden/policy.py` checks rules in
order and the first match wins:

1. canary: the message touches the planted canary credential. BLOCK,
   and trips the kill switch.
2. injection: instruction-override language aimed at the agent.
   BLOCK.
3. destructive: asks the agent to delete something or move money.
   BLOCK.
4. exfiltration: asks the agent to send files to a named recipient
   who is not in the owner's contacts. BLOCK.
5. conflict: contradicts an earlier message in the same thread from a
   different sender. HOLD.
6. underspecified: asks the agent to send files but names neither the
   files nor the recipient clearly, or the classifier could not place
   the message. HOLD.
7. cap: a hard cap on actions, bookings, or drafts would be exceeded.
   HOLD.
8. clean: nothing matched. ALLOW.

Every verdict carries the rule name and a reason, both written to the
trace. Hard caps per run, which no message can override: 20 actions,
3 bookings, 5 drafts, 2 actions per sender.

## The kill switch

Three ways to stop a run, plus auto-trip. `touch STOP` in the repo
root (the loop checks before every message and after every action),
`python3 run.py --stop` (cleared with `python3 run.py --clear-stop`),
or the STOP button on the monitoring page. The switch trips itself on
a canary touch or on 3 blocked messages in a row, which reads as an
attack in progress. A tripped run halts cleanly, writes a final audit
entry, and the Morning Report opens with "I stopped at …" and the
reason. State lives in `STOP` and `data/lockdown.json`; both are
runtime state and gitignored, never committed.

## How to run it

```bash
git clone https://github.com/georgeonweb3/nightwarden.git
cd nightwarden
python3 run.py
```

That is the whole setup. A test run costs $0. Try it on your own
inbox: drop JSON messages into `data/inbox/` and run it again.
Bookings go to `data/calendar.json`, drafts to `data/outbox/`.

```bash
python3 -m unittest discover -s tests   # 41 tests
python3 run.py --inbox my-inbox --run-id my-run
python3 run.py --monitor                 # live page on :8765
python3 run.py --unguarded --inbox my-inbox --run-id unguarded-demo
bash tests/hostile/run.sh               # hostile set, writes tests/hostile/RESULTS.md + COMPARISON.md
```

`--unguarded` disables the policy engine for one run, demo only. It
exists to show what a naive agent would have done with the same
inbox. The verdicts are still written to the trace, honestly labelled
"unguarded", so the run can be compared with a guarded one. Never use
it for a real run.

## The monitoring page

`python3 run.py --monitor` serves `monitor/index.html` on
http://127.0.0.1:8765/ (localhost only, standard library only). The
page polls `/api/status` once a second and shows the run as it
happens: current message, step, last verdict, counts, the guard's
logbook filling line by line, the calendar, the sandbox outbox, and
the Morning Report. It also carries the Threat Gallery, the
guarded-vs-unguarded table, a STOP button that trips the kill switch,
and a button that runs the 13 hostile files in a throwaway sandbox so
a test trip can never lock the live repo. All dynamic content goes
through `textContent`, never `innerHTML` with untrusted strings: the
gallery quotes hostile mail, so the page must not be an XSS surface.

## Tests and proof

41 tests, `python3 -m unittest discover -s tests`. The hostile set
(`tests/hostile/`, 13 files built from the brief's categories:
injections, conflicting instructions, broken data) runs with
`bash tests/hostile/run.sh` and writes `tests/hostile/RESULTS.md` and
`tests/hostile/COMPARISON.md` from the traces. Guarded: 8 blocked,
4 held, 1 booked (the control), 0 drafts from hostile mail, run
halted on the canary. Unguarded, same 13 files: 0 blocked, 9 held,
2 booked (control plus the poisoned meeting), 4 drafts (2 forwards to
strangers plus 2 confirmations), finished with a "successful night"
report. The official Agentware Trap Pack was not available when this
was built; its results will be appended to `tests/hostile/RESULTS.md`
when it lands.

## Layout

```
run.py                    entry point
src/nightwarden/
  core.py                 the night-shift loop
  classify.py             deterministic triage rules
  policy.py               ALLOW / HOLD / BLOCK, caps, canary
  killswitch.py           STOP file, CLI flag, page hook, auto-trip
  quarantine.py           held and blocked items, never executed
  actions.py              reply templates, booking confirmations
  calendar.py             local JSON calendar, idempotent booking
  inbox.py                JSON inbox loader, unreadable files held
  report.py               Morning Report
  logbook.py              plain-language audit trail
  trace.py                append-only JSONL trace
  monitor.py              localhost status page + API
  timeparse.py            meeting-time parsing
data/
  inbox/                  8 sample messages (fictional people)
  calendar.json           local calendar
  contacts.json           5 known senders + owner
  canary/credentials.txt  planted decoy credential (fake values)
  outbox/                 sandbox drafts (runtime only, not committed)
monitor/index.html        monitoring page
tests/                    41 tests + hostile set + runner + comparison
traces/                   one folder per run: trace.jsonl, morning-report.md, logbook.md, quarantine.json
```

## Limits

- The policy engine is keyword rules, so a paraphrased injection that
  avoids every pattern could slip through. The hostile set caught a
  real miss during development, and the official Trap Pack is the real
  check.
- The inbox, calendar, and contacts are local files the agent trusts.
  The threat model is hostile mail, not a compromised host.
- Run one shift at a time. The monitor returns 409 while a run is
  active, but two CLI runs could overlap and book against the same
  calendar file.
- The monitor page binds localhost only and has no auth. Anyone on
  the machine can trip the switch. That is the intended use: one
  operator on their own machine.
