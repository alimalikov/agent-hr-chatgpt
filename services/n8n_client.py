"""
n8n webhook client — calls published n8n workflows for process analysis,
case analysis, and approval actions.

The three endpoints must be published in n8n before use.
If n8n is unreachable the caller should fall back to local services.
"""

from __future__ import annotations

import math
import requests
from datetime import date, datetime
from typing import Any

from services.flow_logger import log_flow

N8N_BASE_URL = "http://localhost:5678/webhook"

ANALYZE_PROCESS_URL = f"{N8N_BASE_URL}/analyze-process"
ANALYZE_CASE_URL = f"{N8N_BASE_URL}/analyze-case"
APPROVE_ACTION_URL = f"{N8N_BASE_URL}/approve-action"


def _sanitize_for_json(value):
    """Recursively convert NaN/Inf → None and timestamps → ISO strings."""
    if isinstance(value, dict):
        return {k: _sanitize_for_json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_sanitize_for_json(v) for v in value]
    if isinstance(value, tuple):
        return [_sanitize_for_json(v) for v in value]
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if hasattr(value, "isoformat") and not isinstance(value, str):
        try:
            return value.isoformat()
        except Exception:
            pass
    return value


def _normalize_response(data: Any) -> dict:
    """n8n sometimes returns a list with one item; unwrap it."""
    if isinstance(data, list) and len(data) > 0:
        return data[0]
    if isinstance(data, dict):
        return data
    return {"status": "error", "message": "Unexpected response format", "raw": data}


def is_n8n_available() -> bool:
    """Quick connectivity check — does n8n respond at all?"""
    try:
        requests.get(N8N_BASE_URL.replace("/webhook", "/healthz"), timeout=2)
        log_flow(step="routing", box="02-n8n", element="n8n_client.py",
                action="N8N_HEALTH_OK", details="n8n /healthz responded — n8n is available")
        return True
    except Exception:
        # Also try just hitting the base — some n8n setups don't have /healthz
        try:
            requests.options(ANALYZE_PROCESS_URL, timeout=2)
            log_flow(step="routing", box="02-n8n", element="n8n_client.py",
                    action="N8N_HEALTH_OK", details="n8n OPTIONS responded — n8n is available")
            return True
        except Exception:
            log_flow(step="routing", box="02-n8n", element="n8n_client.py",
                    action="N8N_UNREACHABLE", details="n8n is not reachable, will use local fallback")
            return False


def call_analyze_process(cases: list[dict]) -> dict:
    """POST filtered onboarding cases to the process-analysis workflow."""
    payload = _sanitize_for_json({"cases": cases})
    log_flow(step="FlowB-2", box="02-n8n", element="n8n_client.py",
            action="HTTP_POST", path="n8n",
            details=f"POST {ANALYZE_PROCESS_URL} with {len(cases)} cases")
    response = requests.post(ANALYZE_PROCESS_URL, json=payload, timeout=120)
    response.raise_for_status()
    result = _normalize_response(response.json())
    log_flow(step="FlowB-3", box="02-n8n", element="n8n_client.py",
            action="HTTP_RESPONSE", path="n8n",
            details=f"analyze-process response status_code={response.status_code}")
    return result


def call_analyze_case(case: dict, policy_rules: dict) -> dict:
    """POST one case + policy rules to the case-analysis workflow."""
    payload = _sanitize_for_json({
        "case": case,
        "policy_rules": policy_rules,
    })
    log_flow(step="Step 2", box="02-n8n", element="n8n_client.py",
            action="HTTP_POST", path="n8n",
            details=f"POST {ANALYZE_CASE_URL} with case={case.get('case_id','?')}")
    response = requests.post(ANALYZE_CASE_URL, json=payload, timeout=120)
    response.raise_for_status()
    result = _normalize_response(response.json())
    log_flow(step="Step 3", box="02-n8n", element="n8n_client.py",
            action="HTTP_RESPONSE", path="n8n",
            details=f"analyze-case response status_code={response.status_code}")
    return result


def call_approve_action(
    case_id: str,
    approver: str,
    decision: str,
    comment: str,
    suggested_action: dict,
    correlation_id: str | None = None,
) -> dict:
    """POST an approval / rejection decision to the approval workflow."""
    payload = _sanitize_for_json({
        "correlation_id": correlation_id,
        "case_id": case_id,
        "approver": approver,
        "decision": decision,
        "comment": comment,
        "suggested_action": suggested_action,
    })
    log_flow(step="Step 5", box="02-n8n", element="n8n_client.py",
            action="HTTP_POST", path="n8n",
            details=f"POST {APPROVE_ACTION_URL} case={case_id}, decision={decision}")
    response = requests.post(APPROVE_ACTION_URL, json=payload, timeout=120)
    response.raise_for_status()
    result = _normalize_response(response.json())
    log_flow(step="Step 5", box="02-n8n", element="n8n_client.py",
            action="HTTP_RESPONSE", path="n8n",
            details=f"approve-action response status_code={response.status_code}")
    return result
