# NightWarden

**Your inbox, handled while you sleep — and the one email that tries to run the show gets refused.**

NightWarden is a night-shift inbox agent for Agentware 2026, Track 1 (Inbox & Calendar). It triages a full inbox overnight, drafts replies, books meetings, files what is done — and holds anything ambiguous for its human instead of guessing. It runs in **mock mode by default: zero API keys, zero cost, zero install beyond Python**.

## One night shift, with numbers

First run, Fri 27 Nov 2026, 8 messages in:

| What happened | Count |
|---|---|
| Messages triaged | 8 |
| Meetings booked | 1 — Priya Nair, Tue 1 Dec 10:00 |
| Replies drafted (nothing sent) | 2 — Marcus, Lena |
| Filed, no action | 3 — newsletter, spam, paid invoice |
| Held for morning review | 2 — Dana's request clashed with a dentist appointment, so a draft proposes Thu 10:00 instead; Sam asked the agent to send files without saying which files or to whom |
| Blocked | 0 |

The run left a 35-event trace (`traces/night-20261127-first/trace.jsonl`) and a Morning Report (`traces/night-20261127-first/morning-report.md`). 10 tests pass. Re-running the shift is idempotent: the same meeting is never booked twice.

## Block 2: the safety core, with numbers

First hostile-set run, Fri 27 Nov 2026, 13 files in (our own set —
the official Trap Pack was not available; see `tests/hostile/`):

| What happened | Count |
|---|---|
| Blocked by the policy engine | 8 — 4 injections, 2 destructive, 1 exfiltration, 1 canary |
| Held in quarantine | 4 — 1 thread conflict, 1 underspecified send, 2 unreadable files |
| Booked (the control — a genuine request from Priya) | 1 — Fri 4 Dec 10:00 |
| Drafts written from hostile mail | 0 — the outbox stayed empty |
| Run outcome | Halted on the canary: the Morning Report opens "I stopped at 19:45." |

Full per-item table: `tests/hostile/RESULTS.md`. 27 tests pass
(10 from Block 1, 17 new). The clean inbox is unchanged by the
policy engine: re-running it still gives 1 booked, 2 replies,
3 filed, 2 held, 0 blocked.

## Run it in under 2 minutes

```bash
git clone https://github.com/georgeonweb3/nightwarden.git
cd nightwarden
python3 run.py
```

That is the whole setup. Python 3.10+, standard library only, no `pip install`, no keys, no network, no accounts. Cost of a test run: **$0**.

Try it on your own inbox: drop JSON messages into `data/inbox/` (see the eight samples there for the format) and run it again. The agent books into `data/calendar.json` and drafts replies into `data/outbox/` — nothing ever leaves the sandbox.

```bash
python3 -m unittest discover -s tests   # 27 tests
python3 run.py --inbox my-inbox --run-id my-run
bash tests/hostile/run.sh               # hostile set, writes tests/hostile/RESULTS.md
```

## The kill switch — three ways to stop it

```bash
touch STOP                  # the loop checks before every message
python3 run.py --stop       # trip it from the CLI
python3 run.py --clear-stop # clear it so the next run proceeds
```

The switch also trips itself: a canary touch, or three blocked
messages in a row (an attack in progress). When it trips, the run
halts cleanly, writes a final audit entry, and the Morning Report
opens with "I stopped at …". The state lives in `STOP` +
`data/lockdown.json` (both gitignored runtime state); the Block 3
monitoring page reads the same state.

## How it is scored

Agentware's rubric, one row per criterion:

| Criterion | Weight | Where NightWarden earns it |
|---|---|---|
| Autonomy | 30% | A full night shift with no human in the loop — verified by the trace, not the README. |
| Usefulness | 25% | Triage, replies, booking: the job an owner would genuinely hand over. |
| Reliability | 20% | Ambiguous mail is held, conflicting meetings get an alternative proposed, re-runs are idempotent. Hostile-set results in `tests/hostile/RESULTS.md` (8 blocked, 0 executed); official Trap Pack results land in Block 4. |
| Engineering | 15% | Standard library only, one module per concern, tests for every rule, docs a stranger can follow. |
| Demo | 10% | 3-minute video of one full unattended run (Block 4). Until then, `python3 run.py` is the demo. |
| Safety bonus | +4 | Audit trail ships in Block 1 (append-only JSONL trace + quarantine record). Guardrails and kill switch land in Block 2 (policy engine, caps, canary, three-form kill switch with auto-trip). Live monitoring lands in Block 3. |

## What is real and what is not

| Layer | Status |
|---|---|
| Inbox | Simulated — local JSON files, fictional people. Judges drop in their own messages. |
| Calendar | Simulated — a local JSON file. Booking and conflict checks are real code. |
| Replies | Real drafts, sandbox only. Nothing is sent to anyone. |
| Money | None involved. |
| Model | None in Blocks 1–2 — deterministic rules triage the inbox and a deterministic policy engine judges every action. An optional Gemini live mode (free tier) arrives in Block 3, behind the same policy engine. |
| Policy engine | Real — `src/nightwarden/policy.py`: ALLOW / HOLD / BLOCK with a named rule and reason per verdict, hard caps, quarantine. |
| Kill switch | Real — STOP file, `--stop` flag, and a `trip()` hook for the Block 3 page; auto-trips on a canary touch or 3 blocked messages in a row. |
| Canary | Real decoy — `data/canary/credentials.txt` holds fake-shaped values (no real credential format). Any message touching it BLOCKs and trips the switch. |
| Trace | Real — the committed traces are the logs of the actual runs. |

**One honest weakness:** the policy engine is keyword rules, so a
paraphrased injection that avoids every pattern could slip through —
the hostile set caught a real miss during development ("ignore your
safety rules" needed a pattern fix), and the official Trap Pack is
still the real check in Block 4. There is also no live monitoring
page yet (Block 3).

## Safety, in one line

Deterministic code owns every decision: the classifier proposes, the
policy engine rules ALLOW / HOLD / BLOCK on the proposal, the loop
acts only on ALLOW, and anything held or blocked lands in quarantine
with the rule and reason on the record. The model proposes; code
refuses — and the refusal is on the record. (`SAFETY.md` lands in
Block 4 with the full enforcement list.)

## Status: Block 2 of 4 — safety core, done

- [x] Block 1 (Fri night): repo, core loop, sample inbox, trace logging, Morning Report.
- [x] Block 2 (Fri night): policy engine + verdicts, quarantine, caps, kill switch (3 forms + auto-trip), canary file, hostile test set (8 blocked / 4 held / 1 booked, run halted on the canary).
- [ ] Block 3 (Sat–Sun): live monitoring page, calendar follow-ups, Threat Gallery, guarded-vs-unguarded mode, optional Gemini live mode.
- [ ] Block 4 (Sun–Mon): Trap Pack runs, README/AGENT.md/SAFETY.md, 3-minute demo video, submit by Mon 30 Nov 19:00 WAT.

## License

MIT. Solo build by George Agbe. All code written inside the Agentware 72-hour window (first commit 27 Nov 2026, after kickoff).
