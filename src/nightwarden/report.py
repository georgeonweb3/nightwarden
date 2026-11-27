"""The Morning Report: the one page the owner wakes up to.

Plain sentences, not a log dump: what the agent handled, what it
booked, what it held for review, what it blocked. Written to
``traces/<run-id>/morning-report.md`` and printed to the console.
"""

from __future__ import annotations

from pathlib import Path


def render_report(summary: dict) -> str:
    handled = summary["handled"]
    booked = summary["booked"]
    replies = summary["replies"]
    filed = summary["filed"]
    held = summary["held"]
    blocked = summary["blocked"]

    lines = [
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

    lines.append("## Filed")
    lines.append("")
    lines.append(f"- {filed} messages filed, no action needed.")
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
