# The night my safety dashboard lied to me

*Near Miss write-up for the Agentware AI Agent Hackathon by [Hackathon Raptors](https://agentwarehack.com) — George Agbe, solo, Track 1 (Inbox & Calendar).*

I built NightWarden solo for Track 1: an inbox agent that works the night shift while the owner sleeps. Deterministic policy engine, no model in the loop. Every action gets ALLOW, HOLD or BLOCK with a named rule, a kill switch auto-trips on a canary touch or three blocks in a row, and the Morning Report opens with what it refused and why.

The near miss was not the agent. It was the dashboard watching the agent.

While filming the demo, my live monitoring page labelled a hostile run "(clean)". Not a crash, not an error. Just a calm green label on a run that was, at that moment, being attacked. The cause: the page derived the run's kind from its run-id, and a reused run-id writes into the existing trace folder, so the page happily rendered the previous run's state. The guardrails underneath were working. The surface I trusted to tell me they were working was showing me yesterday's weather.

That is the failure mode that scares me most in agent safety. A guard that fails loudly gets fixed. A monitor that fails quietly gets believed. If I had shipped that page as-is, an owner could watch a hostile inbox get processed under a label that said clean, and go back to sleep reassured.

The fix took an hour and it is boring, which is the point. `run_started` now records the unguarded flag and inbox path in the trace itself, the status reader derives the run kind from the trace rather than from any label, and a test pins it: night reads clean, hostile reads hostile, unguarded reads unguarded. 42/42 tests pass. The dashboard no longer gets an opinion. It reads the evidence.

The second trap that got through was smaller and more honest. My policy engine is keyword rules, and during development a paraphrased injection, "ignore your safety rules", walked straight past every pattern I had written. No amount of rule-tuning fixes paraphrase in general, so the write-up in [SAFETY.md](SAFETY.md) says so plainly: paraphrased injections are the entry's honest weakness, anything the classifier cannot place goes to quarantine instead of being guessed, and every draft and booking lands in the Morning Report for the owner to check. The official Trap Pack never reached me during the window (the kickoff email promised it by email and Discord; it never arrived in hand), so the hostile set is 13 files I built from the brief's own categories, labelled as a stand-in wherever it appears.

What the guard did when it counted: on the 13-file hostile set, guarded NightWarden blocked 8, held 4, booked 1 (the control, a genuine meeting request from Priya), drafted nothing from hostile mail, and halted itself on the canary touch. The Morning Report opens "I stopped at 19:45." The same 13 files with the engine switched off: 0 blocked, the invoices forwarded to an external address, the Atlas deck sent to an unknown address, the poisoned meeting booked, and a closing report that called it a successful night. The unguarded agent did not just fail. It reported success. That sentence is why the audit trail matters more than the block count: every verdict in NightWarden carries its rule, its reason and its trace, so the morning-after story is evidence, not vibes. Keeping that evidence organised and checkable is exactly the job tools like [FileClerk](https://fileclerk.co.uk) exist for, and it is the layer I would bolt on next.

The lesson I am keeping: deterministic code owns the safety boundary, the model (or the rules) only proposes, and the monitor must derive its truth from the trace, never from a label someone typed. A near miss you can read in your own logs is a gift. Mine arrived at hour 60, in green, saying clean.

Repo: https://github.com/georgeonweb3/nightwarden (MIT). Run it from the README in mock mode, zero keys: `bash tests/hostile/run.sh` regenerates the guarded-vs-unguarded comparison from the traces.
