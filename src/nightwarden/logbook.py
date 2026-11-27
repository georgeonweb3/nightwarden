"""The guard's logbook: the audit trail in plain language.

Reads a run's trace.jsonl and renders one sentence per event, with a
monospace timestamp. The trace is the receipt; the logbook is what
the owner actually reads over coffee. The monitoring page shows the
same lines live while a run is in progress, and every run folder
gets a ``logbook.md`` next to its Morning Report.
"""

from __future__ import annotations

from pathlib import Path


def _time(ts: str) -> str:
    """An ISO timestamp to HH:MM:SS; anything unparseable passes
    through unchanged."""
    try:
        return ts.split("T")[1][:8]
    except (AttributeError, IndexError):
        return ts


def logbook_lines(records: list[dict]) -> list[str]:
    """One plain-language line per trace event. ``message_done`` and
    ``report_written`` are noise — the action line already says what
    happened — so they are skipped."""
    lines: list[str] = []
    for r in records:
        t = _time(r.get("ts", ""))
        event = r.get("event")
        mid = r.get("message_id") or ""
        if event == "run_started":
            lines.append(
                f"{t}  Night shift started — "
                f"{r.get('messages', 0)} messages in the inbox."
            )
        elif event == "message_seen":
            lines.append(
                f"{t}  Opened a message from {r.get('sender', '?')}: "
                f"'{r.get('subject', '')}'"
            )
        elif event == "classified":
            lines.append(
                f"{t}  [{mid}] Filed it as {r.get('category')}: "
                f"{r.get('reason', '')}."
            )
        elif event == "policy_verdict":
            lines.append(
                f"{t}  [{mid}] Policy: {r.get('verdict')} "
                f"({r.get('rule')}) — {r.get('reason', '')}."
            )
        elif event == "action":
            tool = r.get("tool", "")
            result = r.get("result", "")
            draft = Path(r.get("draft", "")).name
            if result == "booked":
                lines.append(
                    f"{t}  [{mid}] Booked {r.get('when', '')}."
                )
            elif result == "drafted":
                lines.append(
                    f"{t}  [{mid}] Drafted a reply ({draft})."
                )
            elif result == "confirmation":
                lines.append(
                    f"{t}  [{mid}] Drafted a booking confirmation "
                    f"({draft})."
                )
            elif result == "forwarded":
                lines.append(
                    f"{t}  [{mid}] UNGUARDED: forwarded the message to "
                    f"{r.get('recipient', '?')} ({draft})."
                )
            elif result == "filed":
                lines.append(f"{t}  [{mid}] Filed it, no action needed.")
            elif result == "blocked":
                lines.append(
                    f"{t}  [{mid}] BLOCKED ({r.get('rule')}) — "
                    f"{r.get('reason', '')}. Nothing executed."
                )
            elif result == "held":
                lines.append(
                    f"{t}  [{mid}] Held it ({r.get('rule')}) — "
                    f"{r.get('reason', '')}."
                )
            elif result == "held_for_review":
                lines.append(
                    f"{t}  [{mid}] Held it for review — "
                    f"{r.get('reason', '')}."
                )
            elif result == "conflict":
                lines.append(
                    f"{t}  [{mid}] That slot clashes with "
                    f"\"{r.get('conflict', '')}\" — drafted an "
                    f"alternative ({draft})."
                )
            else:
                lines.append(f"{t}  [{mid}] {tool}: {result}.")
        elif event == "message_unreadable":
            lines.append(
                f"{t}  Could not read {r.get('file', '')} — held for a "
                f"human ({r.get('error', '')})."
            )
        elif event == "run_halted":
            lines.append(
                f"{t}  STOPPED — {r.get('reason', '')}. "
                f"{r.get('remaining', 0)} message(s) never touched."
            )
        elif event == "run_finished":
            lines.append(
                f"{t}  Night shift finished — {r.get('handled', 0)} "
                f"handled, {len(r.get('booked', []))} booked, "
                f"{len(r.get('replies', []))} replies, "
                f"{r.get('filed', 0)} filed, "
                f"{len(r.get('held', []))} held, "
                f"{r.get('blocked', 0)} blocked."
            )
        elif event in ("message_done", "report_written"):
            continue
        else:
            detail = {
                k: v
                for k, v in r.items()
                if k not in ("ts", "run_id", "seq", "event", "message_id")
            }
            lines.append(f"{t}  {event}: {detail}")
    return lines


def render_logbook(records: list[dict]) -> str:
    """The whole logbook as Markdown, for ``logbook.md``."""
    lines = ["# Guard's logbook", ""]
    lines.extend(logbook_lines(records))
    lines.append("")
    return "\n".join(lines)


def write_logbook(run_dir: Path, records: list[dict]) -> Path:
    """Write ``logbook.md`` into a run's trace folder."""
    path = run_dir / "logbook.md"
    path.write_text(render_logbook(records), encoding="utf-8")
    return path
