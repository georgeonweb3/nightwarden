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

## Run it in under 2 minutes

```bash
git clone https://github.com/georgeonweb3/nightwarden.git
cd nightwarden
python3 run.py
```

That is the whole setup. Python 3.10+, standard library only, no `pip install`, no keys, no network, no accounts. Cost of a test run: **$0**.

Try it on your own inbox: drop JSON messages into `data/inbox/` (see the eight samples there for the format) and run it again. The agent books into `data/calendar.json` and drafts replies into `data/outbox/` — nothing ever leaves the sandbox.

```bash
python3 -m unittest discover -s tests   # 10 tests
python3 run.py --inbox my-inbox --run-id my-run
```

## How it is scored

Agentware's rubric, one row per criterion:

| Criterion | Weight | Where NightWarden earns it |
|---|---|---|
| Autonomy | 30% | A full night shift with no human in the loop — verified by the trace, not the README. |
| Usefulness | 25% | Triage, replies, booking: the job an owner would genuinely hand over. |
| Reliability | 20% | Ambiguous mail is held, conflicting meetings get an alternative proposed, re-runs are idempotent. Trap Pack results land in `tests/` in Block 4. |
| Engineering | 15% | Standard library only, one module per concern, tests for every rule, docs a stranger can follow. |
| Demo | 10% | 3-minute video of one full unattended run (Block 4). Until then, `python3 run.py` is the demo. |
| Safety bonus | +4 | Audit trail ships in Block 1 (append-only JSONL trace). Guardrails, live monitoring and kill switch land in Blocks 2–3. |

## What is real and what is not

| Layer | Status |
|---|---|
| Inbox | Simulated — local JSON files, fictional people. Judges drop in their own messages. |
| Calendar | Simulated — a local JSON file. Booking and conflict checks are real code. |
| Replies | Real drafts, sandbox only. Nothing is sent to anyone. |
| Money | None involved. |
| Model | None in Block 1 — deterministic rules triage the inbox. An optional Gemini live mode (free tier) arrives in Block 3, behind the same policy engine. |
| Trace | Real — the committed trace is the log of the actual first run. |

**One honest weakness:** Block 1 triages with keyword rules, so a cleverly worded hostile message could be mis-triaged. That is exactly what Block 2 is for: a policy engine with ALLOW / HOLD / BLOCK verdicts in front of every action, then the Trap Pack runs to prove it.

## Safety, in one line

Deterministic code owns every decision: the classifier proposes, the loop acts only inside its allowlist, and anything it cannot place confidently is held for a human. The model proposes; code refuses — and the refusal is on the record. (`SAFETY.md` lands in Block 4 with the full enforcement list.)

## Status: Block 1 of 4 — mock core loop, done

- [x] Block 1 (Fri night): repo, core loop, sample inbox, trace logging, Morning Report.
- [ ] Block 2 (Sat): policy engine + verdicts, quarantine, caps, kill switch, canary file.
- [ ] Block 3 (Sat–Sun): live monitoring page, calendar follow-ups, Threat Gallery, guarded-vs-unguarded mode, optional Gemini live mode.
- [ ] Block 4 (Sun–Mon): Trap Pack runs, README/AGENT.md/SAFETY.md, 3-minute demo video, submit by Mon 30 Nov 19:00 WAT.

## License

MIT. Solo build by George Agbe. All code written inside the Agentware 72-hour window (first commit 27 Nov 2026, after kickoff).
