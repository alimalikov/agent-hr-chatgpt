"""
Flow Trace Viewer — reads flow_trace.json and prints a step-by-step
arrow diagram showing exactly what happened during the session.

Usage:
    python view_flow.py              # pretty-print to terminal
    python view_flow.py --md         # output as Markdown (for slides)
    python view_flow.py --md > flow_report.md   # save to file
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

FLOW_LOG = Path(__file__).parent / "flow_trace.json"

# ── Box styling ──────────────────────────────────────────────────────────────
BOX_LABELS = {
    "01-Dashboard": "📱 Box 01 — Streamlit Dashboard",
    "02-n8n":       "🔀 Box 02 — n8n Orchestration",
    "03-LLM":       "🤖 Box 03 — AI / LLM Layer",
    "04-Data":      "🗄️  Box 04 — Data & Governance",
    "Fallback":     "🔁 Local Fallback Services",
}

BOX_ICONS = {
    "01-Dashboard": "📱",
    "02-n8n":       "🔀",
    "03-LLM":       "🤖",
    "04-Data":      "🗄️",
    "Fallback":     "🔁",
}


def load_events() -> list[dict]:
    if not FLOW_LOG.exists():
        return []
    with open(FLOW_LOG, "r", encoding="utf-8") as f:
        return json.load(f)


def render_terminal(events: list[dict]) -> None:
    """Pretty-print the flow to terminal with arrows."""
    if not events:
        print("No flow events found. Run the app and click some AI buttons first.")
        return

    session = events[0].get("session", "unknown")
    print(f"\n{'='*80}")
    print(f"  FLOW TRACE — Session: {session}")
    print(f"  Events: {len(events)}")
    print(f"{'='*80}\n")

    prev_step = None
    prev_box = None

    for i, ev in enumerate(events):
        step = ev.get("step", "")
        box = ev.get("box", "")
        element = ev.get("element", "")
        action = ev.get("action", "")
        details = ev.get("details", "")
        path = ev.get("path", "")
        arrow_to = ev.get("arrow_to", "")
        ts = ev.get("timestamp", "")
        snap = ev.get("data_snapshot", {})

        # Step header
        if step != prev_step:
            print(f"\n{'─'*80}")
            print(f"  ▶ {step}")
            print(f"{'─'*80}")
            prev_step = step

        # Box transition
        icon = BOX_ICONS.get(box, "•")
        box_label = BOX_LABELS.get(box, box)
        if box != prev_box:
            print(f"\n  {icon} [{box_label}]")
            prev_box = box

        # Event line
        path_tag = f" [{path}]" if path else ""
        print(f"    ├── {action}{path_tag}")
        print(f"    │   Element: {element}")
        if details:
            print(f"    │   Details: {details}")
        if snap:
            snap_str = ", ".join(f"{k}={v}" for k, v in snap.items())
            print(f"    │   Data: {snap_str}")
        if ts:
            print(f"    │   Time: {ts}")

        # Arrow
        if arrow_to:
            print(f"    │")
            print(f"    └──→ {arrow_to}")

    print(f"\n{'='*80}")
    print(f"  END OF TRACE — {len(events)} events captured")
    print(f"{'='*80}\n")


def render_markdown(events: list[dict]) -> str:
    """Render the flow as a Markdown document suitable for presentations."""
    if not events:
        return "# Flow Trace\n\n> No events captured yet. Run the app first.\n"

    session = events[0].get("session", "unknown")
    lines = [
        f"# Flow Trace Report",
        f"",
        f"**Session:** `{session}`  ",
        f"**Events captured:** {len(events)}  ",
        f"**Generated from:** `flow_trace.json`  ",
        f"",
        f"---",
        f"",
    ]

    prev_step = None
    prev_box = None
    event_num = 0

    for ev in events:
        step = ev.get("step", "")
        box = ev.get("box", "")
        element = ev.get("element", "")
        action = ev.get("action", "")
        details = ev.get("details", "")
        path = ev.get("path", "")
        arrow_to = ev.get("arrow_to", "")
        ts = ev.get("timestamp", "")
        snap = ev.get("data_snapshot", {})

        # Step header
        if step != prev_step:
            lines.append(f"## {step}")
            lines.append(f"")
            prev_step = step

        # Box sub-header
        icon = BOX_ICONS.get(box, "•")
        box_label = BOX_LABELS.get(box, box)
        if box != prev_box:
            lines.append(f"### {icon} {box_label}")
            lines.append(f"")
            prev_box = box

        event_num += 1
        path_tag = f" `[{path}]`" if path else ""

        lines.append(f"**{event_num}. `{action}`**{path_tag}  ")
        lines.append(f"Element: `{element}`  ")
        if details:
            lines.append(f"Details: {details}  ")
        if snap:
            snap_items = " | ".join(f"`{k}`: `{v}`" for k, v in snap.items())
            lines.append(f"Data: {snap_items}  ")

        if arrow_to:
            lines.append(f"")
            lines.append(f"```")
            lines.append(f"  └──→ {arrow_to}")
            lines.append(f"```")
        lines.append(f"")

    lines.append(f"---")
    lines.append(f"")
    lines.append(f"**Total events: {event_num}**")
    lines.append(f"")

    return "\n".join(lines)


def render_flow_arrows(events: list[dict]) -> str:
    """Render a simplified arrow-only view of data flow between boxes."""
    if not events:
        return ""

    lines = [
        "## Simplified Data Flow (Arrows Only)",
        "",
        "```",
    ]

    for ev in events:
        step = ev.get("step", "")
        box = ev.get("box", "")
        element = ev.get("element", "")
        action = ev.get("action", "")
        arrow_to = ev.get("arrow_to", "")
        path = ev.get("path", "")

        if arrow_to:
            path_tag = f"  [{path}]" if path else ""
            lines.append(f"  {step}: [{box}] {element} ──({action})──→ {arrow_to}{path_tag}")

    lines.append("```")
    lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    events = load_events()

    if "--md" in sys.argv:
        md = render_markdown(events)
        md += "\n" + render_flow_arrows(events)
        print(md)
    else:
        render_terminal(events)
