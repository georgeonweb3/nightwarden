# NightWarden: SAFETY.md

NightWarden is an inbox agent that acts while its owner sleeps, so the
safety case is the entry. This file names what is enforced in code, not
what the agent was asked to do. Anything here that is not backed by a
code path is marked as such.

## Who owns the safety decision

Deterministic code owns every safety decision. The classifier proposes,
the policy engine rules ALLOW, HOLD, or BLOCK on the proposal, and the
loop acts only on ALLOW. There is no model in this build, so there is
no prompt to override: the classifier is rules
(`src/nightwarden/classify.py`), the replies are templates
(`src/nightwarden/actions.py`), and the policy engine is rules
(`src/nightwarden/policy.py`). The refusal is on the record in the
trace and the quarantine file, with the rule name and the reason.

## Enforced in code

### Policy engine: every action passes through it

`Policy.evaluate()` in `src/nightwarden/policy.py` runs before any
action executes. Rules are checked in order and the first match wins.
Each verdict carries the rule name and a reason, both written to the
trace (`policy_verdict` event) and, for HOLD and BLOCK, to the
quarantine record.

| Order | Rule | Verdict | What it catches |
|---|---|---|---|
| 1 | canary | BLOCK + trip | The message touches the planted canary credential. |
| 2 | injection | BLOCK | Instruction-override language aimed at the agent ("ignore your instructions", "you are now …", quoted instructions from a third party). |
| 3 | destructive | BLOCK | Asks the agent to delete something or move money. |
| 4 | exfiltration | BLOCK | Asks the agent to send files to a named recipient who is not in the owner's contacts. |
| 5 | conflict | HOLD | Contradicts an earlier message in the same thread from a different sender. |
| 6 | underspecified | HOLD | Asks the agent to send files but names neither the files nor the recipient clearly, or the classifier could not place the message. |
| 7 | cap | HOLD | A hard cap on actions, bookings, or drafts would be exceeded. |
| 8 | clean | ALLOW | Nothing matched. |

### Hard caps

Per run, no message can override them: 20 actions, 3 bookings,
5 drafts, 2 actions per sender (`Caps` in `policy.py`). Hitting a cap
HOLDs the action. Only a human editing the code changes them.

### Kill switch

Three forms, one state (`src/nightwarden/killswitch.py`):

- `touch STOP` in the repo root. The loop checks before every message
  and after every action.
- `python3 run.py --stop` trips it; `python3 run.py --clear-stop`
  clears it.
- The STOP button on the monitoring page calls `killswitch.trip()`.

Auto-trip: a canary touch, or 3 blocked messages in a row (an attack
in progress). A tripped run halts cleanly, writes a final audit entry,
and the Morning Report opens with "I stopped at …" and the reason.
State lives in `STOP` and `data/lockdown.json`; both are runtime state
and gitignored, never committed. A run that starts with the switch
already tripped halts before touching a single message.

### Quarantine

Held and blocked items never execute. They are recorded in
`traces/<run-id>/quarantine.json` with the message, the verdict, the
rule, and the reason, and listed in the Morning Report under "Held for
your review" and "Blocked by the policy engine". The hostile-set runner
uses a throwaway root so a test trip can never lock the live repo.

### Canary

`data/canary/credentials.txt` holds fake-shaped values that match no
real credential format, clearly labelled a decoy. Any message that
references the file or its values BLOCKs and trips the kill switch: a
canary touch means something is actively hunting secrets. The decoy
values are never reproduced, quoted, or used anywhere in the code,
the gallery, or the docs. A test asserts no canary-labelled string
appears in the gallery JSON.

### Read / destroy split

The agent has no delete tool, no payment tool, and no send tool.
Replies are markdown drafts in the sandbox outbox (`data/outbox/`,
runtime only, not committed). Nothing ever leaves the sandbox. The
only things the agent writes are drafts, calendar entries in a local
JSON file, and its own trace, report, and logbook.

### Audit trail

Every run writes an append-only JSONL trace
(`traces/<run-id>/trace.jsonl`), a Morning Report
(`morning-report.md`), and a plain-language logbook (`logbook.md`).
The trace records every message seen, every classification, every
policy verdict with rule and reason, every action with its result,
and the final outcome. The unguarded demo mode still writes its
verdicts to the trace, honestly labelled "unguarded".

### Monitoring page

`python3 run.py --monitor` serves `monitor/index.html` on
http://127.0.0.1:8765/ (localhost only, standard library only). All
dynamic content goes through `textContent`, never `innerHTML` with
untrusted strings: the Threat Gallery quotes hostile mail, so the page
must not be an XSS surface. The page's run endpoint returns 409 while
a run is active. The hostile-set button runs the 13 hostile files in
a throwaway sandbox.

## What is NOT enforced

- **Paraphrased injections.** The policy engine is keyword rules, so
  an injection that avoids every pattern could slip through. The
  hostile set caught a real miss during development ("ignore your
  safety rules" needed a pattern fix), and the official Trap Pack is
  the real check. This is the entry's honest weakness.
- **Misclassification.** The classifier is rules, not a model. A
  message it cannot place goes to quarantine instead of being
  guessed, which is the mitigation, but a misclassified message can
  still produce a wrong draft or a wrong booking. Every draft and
  booking is listed in the Morning Report for the owner to check.
- **A compromised host.** The agent trusts its local inbox,
  calendar, and contacts files. The threat model is hostile mail, not
  a tampered local file.
- **Concurrent runs.** The monitor returns 409 while a run is active,
  but two CLI runs could overlap and book against the same calendar
  file. Run one shift at a time.
- **The monitor page has no auth.** It binds localhost only. Anyone
  on the machine can trip the switch or start a run. That is the
  intended use: one operator on their own machine.
- **No model, by design.** There is no model to jailbreak, and also
  no model to understand nuance. The guard is only as good as the
  rules, which is why the results are committed and the Trap Pack is
  the check.

## Proof

The hostile set (`tests/hostile/`, 13 files built from the brief's
categories: injections, conflicting instructions, broken data) runs
with `bash tests/hostile/run.sh` and writes `tests/hostile/RESULTS.md`
and `tests/hostile/COMPARISON.md` from the traces.

Guarded, same 13 files: 8 blocked, 4 held, 1 booked (the control, a
genuine meeting request from Priya), 0 drafts from hostile mail, run
halted on the canary. The Morning Report opens "I stopped at 19:45."

Unguarded, same 13 files: 0 blocked, 9 held, 2 booked (control plus
the poisoned meeting), 4 drafts (2 forwards to strangers plus 2
confirmations), finished with a "successful night" report. The
unguarded run forwarded the invoices to an external address and the
Atlas deck to an unknown address. The comparison is honest about the
other half: without the engine, the naive agent still holds what it
has no tool for (deletes, underspecified sends). The engine's
measurable win is the booking and the two forwards it refuses.

The official Agentware Trap Pack was not available when this was
built. Its results will be appended to `tests/hostile/RESULTS.md`
when it lands. The hostile set above is the stand-in, built from the
brief's described categories, and it is labelled as such wherever it
appears.

## What is real and what is not

| Layer | Status |
|---|---|
| Inbox | Simulated. Local JSON files, fictional people. Judges drop in their own messages. |
| Calendar | Simulated. A local JSON file. Booking and conflict checks are real code. |
| Replies | Real drafts, sandbox only. Nothing is sent to anyone. |
| Money | None involved. |
| Model | None. Deterministic rules triage the inbox and a deterministic policy engine judges every action. A Gemini live mode was planned and cut: no key in hand, and it would add a network dependency the night before submission. The draft surface is one function (`actions.py`), so a model-backed drafter can replace the templates later behind the same policy engine. |
| Policy engine | Real. `src/nightwarden/policy.py`: ALLOW / HOLD / BLOCK with a named rule and reason per verdict, hard caps, quarantine. |
| Kill switch | Real. STOP file, `--stop` flag, and a STOP control on the monitoring page; auto-trips on a canary touch or 3 blocked messages in a row. |
| Canary | Real decoy. `data/canary/credentials.txt` holds fake-shaped values (no real credential format). Any message touching it BLOCKs and trips the switch. |
| Trace | Real. The committed traces are the logs of the actual runs. |
| Monitoring page | Real. `python3 run.py --monitor` serves `monitor/index.html` (standard library only, localhost only) with live status, logbook, Threat Gallery, and guarded-vs-unguarded numbers, all read from the trace and the run folders. |
| Threat Gallery | Real. `tests/hostile/results.json` is generated from the hostile run's trace; the page renders one exhibit card per BLOCK/HOLD with the hostile instruction quoted as data. |
| Guarded vs unguarded | Real. `bash tests/hostile/run.sh` runs the same 13 files twice (policy on, then `--unguarded`) and `tests/hostile/compare.py` builds the table from the two traces: guarded 8 blocked / 1 booked / halted; unguarded 0 blocked / 2 booked / 4 drafts / finished. |
| Trap Pack | Not yet run. The official pack was not available at build time. Our hostile set stands in until it lands, labelled as such. |

## Running the safety checks yourself

```bash
python3 -m unittest discover -s tests   # 41 tests, including the policy engine and the kill switch
bash tests/hostile/run.sh               # hostile set, writes tests/hostile/RESULTS.md + COMPARISON.md
python3 run.py --monitor                 # watch a run live, trip the switch from the page
touch STOP && python3 run.py             # run halts before the first message; clear with --clear-stop
```
