"""
Flow Logger — records every step in the application flow to a structured JSON file.

Run the app, click through all AI buttons, then open flow_trace.json
or run `python view_flow.py` to see the complete trace with arrows.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

# ── Config ───────────────────────────────────────────────────────────────────
_project_root = Path(__file__).resolve().parent.parent
FLOW_LOG_PATH = _project_root / "flow_trace.json"

_lock = threading.Lock()
_session_id: Optional[str] = None


def _get_session_id() -> str:
    global _session_id
    if _session_id is None:
        _session_id = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    return _session_id


def reset_session() -> str:
    """Start a fresh session — clears the trace file."""
    global _session_id
    _session_id = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    with _lock:
        if FLOW_LOG_PATH.exists():
            FLOW_LOG_PATH.unlink()
    return _session_id


def log_flow(
    step: str,
    box: str,
    element: str,
    action: str,
    details: Optional[str] = None,
    path: Optional[str] = None,
    data_snapshot: Optional[dict] = None,
    arrow_to: Optional[str] = None,
) -> None:
    """
    Append one flow event to the trace file.

    Args:
        step:       e.g. "Step 1", "Step 2", "Step 3a", "Step 5"
        box:        e.g. "01-Dashboard", "02-n8n", "03-LLM", "04-Data", "Fallback"
        element:    e.g. "Case Explorer", "Analyze Case Workflow", "llm_service.py"
        action:     short verb, e.g. "LOAD_DATA", "TRIGGER_ANALYSIS", "LLM_CALL"
        details:    human-readable description of what happened
        path:       "n8n" or "local_fallback" or None
        data_snapshot: optional dict of key data at this point (case_id, risk, etc.)
        arrow_to:   what this step sends data to, e.g. "02-n8n → Analyze Case Workflow"
    """
    event = {
        "session": _get_session_id(),
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "step": step,
        "box": box,
        "element": element,
        "action": action,
        "details": details,
        "path": path,
        "arrow_to": arrow_to,
        "data_snapshot": data_snapshot,
    }

    with _lock:
        # Read existing events
        events = []
        if FLOW_LOG_PATH.exists():
            try:
                with open(FLOW_LOG_PATH, "r", encoding="utf-8") as f:
                    events = json.load(f)
            except (json.JSONDecodeError, Exception):
                events = []

        events.append(event)

        with open(FLOW_LOG_PATH, "w", encoding="utf-8") as f:
            json.dump(events, f, indent=2, default=str)
