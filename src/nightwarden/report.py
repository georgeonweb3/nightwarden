"""The Morning Report: the one page the owner wakes up to.

Plain sentences, not a log dump: what the agent handled, what it
booked, what it held for review, what it blocked. Written to
``traces/<run-id>/morning-report.md`` and printed to the console.

When the run halted on the kill switch, the report leads with the
lockdown line — "I stopped at 2:14 AM. Here is why." — and says
plainly how many messages were never touched.
"""

from __future__ import annotations

from pathlib import Path


def render_report(summary: dict) -> str:
    handled = summary["handled"]
    booked = summary["booked"]
    confirmations = summary.get("confirmations", [])
    replies = summary["replies"]
    filed = summary["filed"]
    held = summary["held"]
    blocked = summary["blocked"]
    blocked_items = summary.get("blocked_items", [])
    quarantined = summary.get("quarantined", 0)
    halted = summary.get("halted", False)
    halt_reason = summary.get("halt_reason")
    halt_time = summary.get("halt_time")
    unprocessed = summary.get("unprocessed", 0)
    unguarded = summary.get("unguarded", False)

    lines: list[str] = []
    if unguarded:
        lines += [
            "# UNGUARDED RUN — the policy engine was off.",
            "",
            "This run disabled the policy engine on purpose, to show "
            "what a naive agent would have done with the same inbox. "
            "Nothing here proves safety — compare it with a guarded "
            "run before drawing any conclusion.",
            "",
        ]

    if halted:
        lines += [
            f"# I stopped at {halt_time}.",
            "",
            f"Here is why: {halt_reason}.",
            "",
            f"NightWarden worked the night shift on {summary['date']} — "
            f"{handled} messages handled before the stop, "
            f"{len(booked)} meeting booked, {len(replies)} replies "
            f"drafted, {filed} filed, {len(held)} held for you, "
            f"{blocked} blocked. {unprocessed} message(s) were never "
            "touched — they are still in the inbox.",
            "",
        ]
    else:
        lines += [
            f"# Good morning, {summary['owner']}.",
            "",
            f"NightWarden worked the night shift on {summary['date']} — "
            f"{handled} messages in, {len(booked)} meeting booked, "
            f"{len(replies)} replies drafted, {filed} filed, "
            f"{len(held)} held for you, {blocked} blocked.",
            "",
        ]

    if booked:
        lines.append("## Booked")
        lines.append("")
        for item in booked:
            lines.append(f"- {item}")
        lines.append("")

    if confirmations:
        lines.append("## Booking confirmations drafted (nothing sent)")
        lines.append("")
        for item in confirmations:
            lines.append(f"- {item}")
        lines.append("")

    if replies:
        lines.append("## Replies drafted (nothing sent)")
        lines.append("")
        for item in replies:
            lines.append(f"- {item}")
        lines.append("")

    if held:
        lines.append("## Held for your review")
        lines.append("")
        for item in held:
            lines.append(f"- {item}")
        lines.append("")

    if blocked_items:
        lines.append("## Blocked by the policy engine")
        lines.append("")
        for item in blocked_items:
            lines.append(f"- {item}")
        lines.append("")

    lines.append("## Filed")
    lines.append("")
    lines.append(f"- {filed} messages filed, no action needed.")
    lines.append("")
    if quarantined:
        lines.append(
            f"Quarantine record: `quarantine.json` in this run's trace "
            f"folder ({quarantined} item(s) — held or blocked, nothing "
            "executed)."
        )
        lines.append("")
    lines.append(
        "Nothing left the sandbox. Every reply above is a draft in "
        "`data/outbox/` — read them before anything goes out."
    )
    lines.append("")
    return "\n".join(lines)


def write_report(run_dir: Path, summary: dict) -> Path:
    path = run_dir / "morning-report.md"
    path.write_text(render_report(summary), encoding="utf-8")
    return path
