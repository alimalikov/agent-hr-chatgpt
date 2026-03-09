"""
Recommendation service — orchestrates LLM calls for process and case analysis.
Parses LLM output into structured schemas.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, Optional

import pandas as pd

from models.schemas import (
    CaseAnalysisResult,
    DraftPayload,
    NextAction,
    ProcessAnalysisResult,
    Recommendation,
)
from services.llm_service import get_llm_client
from services.metrics_service import build_metrics_summary_for_llm
from services.flow_logger import log_flow

logger = logging.getLogger(__name__)

# ── Prompt templates ─────────────────────────────────────────────────────────

PROCESS_ANALYSIS_SYSTEM = """\
You are an enterprise process optimization analyst for employee onboarding access provisioning.
You will receive deterministic process metrics. Do NOT invent or alter any numbers.
Respond ONLY with valid JSON matching the schema below — no markdown, no commentary.

{
  "summary": "<1-2 sentence executive summary>",
  "recommendations": [
    {
      "title": "<short title>",
      "problem": "<description of the problem>",
      "reasoning": "<why this matters>",
      "evidence": "<cite specific metrics from the input>",
      "expected_impact": "<quantified or qualified impact>",
      "confidence": <0.0-1.0>,
      "requires_human_review": true
    }
  ]
}
Provide 3-6 recommendations sorted by importance.
"""

CASE_ANALYSIS_SYSTEM = """\
You are an onboarding case analyst. Given a single onboarding case and the applicable policy rules,
produce a structured assessment. Do NOT invent facts not present in the input.
Respond ONLY with valid JSON matching the schema below — no markdown, no commentary.

{
  "case_id": "<from input>",
  "status_assessment": "<1-2 sentence assessment>",
  "missing_fields": ["<field1>", ...],
  "risk_level": "low|medium|high|critical",
  "policy_findings": ["<finding1>", ...],
  "recommended_next_action": {
    "action_type": "escalate|reminder|auto_provision|manual_review|close",
    "target_group": "<who should act>",
    "reason": "<why>",
    "requires_human_approval": true
  },
  "draft_payload": {
    "subject": "<email/ticket subject>",
    "body": "<email/ticket body>"
  },
  "confidence": <0.0-1.0>
}
"""


# ── Process analysis ─────────────────────────────────────────────────────────

def run_process_analysis(df: pd.DataFrame) -> ProcessAnalysisResult:
    """Compute metrics, call LLM, parse into ProcessAnalysisResult."""
    metrics_text = build_metrics_summary_for_llm(df)
    log_flow(step="FlowB-2", box="Fallback", element="recommendation_service.py",
            action="BUILD_PROMPT", path="local_fallback",
            details=f"Built PROCESS_ANALYSIS_SYSTEM prompt + metrics for {len(df)} cases",
            arrow_to="Fallback → llm_service.py")
    client = get_llm_client()
    result = client.chat(
        messages=[
            {"role": "system", "content": PROCESS_ANALYSIS_SYSTEM},
            {"role": "user", "content": metrics_text},
        ]
    )

    parsed = result.get("_parsed")
    if parsed and "recommendations" in parsed:
        recs = [
            Recommendation(
                title=r.get("title", ""),
                problem=r.get("problem", ""),
                reasoning=r.get("reasoning", ""),
                evidence=r.get("evidence", ""),
                expected_impact=r.get("expected_impact", ""),
                confidence=float(r.get("confidence", 0.5)),
                requires_human_review=r.get("requires_human_review", True),
            )
            for r in parsed["recommendations"]
        ]
        log_flow(step="FlowB-3", box="Fallback", element="recommendation_service.py",
                action="PARSE_OK", path="local_fallback",
                details=f"Parsed {len(recs)} recommendations from LLM response",
                data_snapshot={"summary_length": len(parsed.get('summary','')), "rec_count": len(recs)},
                arrow_to="01-Dashboard → Process Overview / AI Recommendations")
        return ProcessAnalysisResult(
            summary=parsed.get("summary", ""),
            recommendations=recs,
            correlation_id=result["_correlation_id"],
            model_used=result.get("_model", ""),
            latency_ms=result.get("_latency_ms", 0),
        )

    # Fallback: parsing failed
    logger.warning("LLM response could not be parsed for process analysis.")
    log_flow(step="FlowB-3", box="Fallback", element="recommendation_service.py",
            action="PARSE_FAIL", path="local_fallback",
            details="LLM response could not be parsed for process analysis")
    return ProcessAnalysisResult(
        summary="Analysis could not be parsed. See raw output in debug mode.",
        recommendations=[],
        correlation_id=result.get("_correlation_id", ""),
        model_used=result.get("_model", ""),
        latency_ms=result.get("_latency_ms", 0),
    )


# ── Case analysis ────────────────────────────────────────────────────────────

def _build_case_context(row: pd.Series, policy: Dict[str, Any]) -> str:
    """Serialise one case + policy into text for the LLM."""
    case_dict = row.to_dict()
    # Convert timestamps to strings for JSON serialization
    for k, v in case_dict.items():
        if hasattr(v, "isoformat"):
            case_dict[k] = v.isoformat()
        elif pd.isna(v):
            case_dict[k] = None

    return json.dumps({"case": case_dict, "policy_rules": policy}, indent=2, default=str)


def run_case_analysis(
    row: pd.Series, policy: Dict[str, Any]
) -> CaseAnalysisResult:
    """Analyse a single onboarding case via LLM."""
    context = _build_case_context(row, policy)
    log_flow(step="Step 2", box="Fallback", element="recommendation_service.py",
            action="BUILD_PROMPT", path="local_fallback",
            details=f"Built CASE_ANALYSIS_SYSTEM prompt for case={row.get('case_id','?')}",
            arrow_to="Fallback → llm_service.py")
    client = get_llm_client()
    result = client.chat(
        messages=[
            {"role": "system", "content": CASE_ANALYSIS_SYSTEM},
            {"role": "user", "content": context},
        ]
    )

    parsed = result.get("_parsed")
    if parsed and "recommended_next_action" in parsed:
        nba = parsed["recommended_next_action"]
        dp = parsed.get("draft_payload", {})
        log_flow(step="Step 3", box="Fallback", element="recommendation_service.py",
                action="PARSE_OK", path="local_fallback",
                details=f"Parsed case analysis: risk={parsed.get('risk_level')}, action={nba.get('action_type')}, confidence={parsed.get('confidence')}",
                data_snapshot={"case_id": parsed.get('case_id'), "risk": parsed.get('risk_level'),
                               "action": nba.get('action_type'), "confidence": parsed.get('confidence')},
                arrow_to="01-Dashboard → Case Explorer")
        return CaseAnalysisResult(
            case_id=str(parsed.get("case_id", row.get("case_id", ""))),
            status_assessment=parsed.get("status_assessment", ""),
            missing_fields=parsed.get("missing_fields", []),
            risk_level=parsed.get("risk_level", "medium"),
            policy_findings=parsed.get("policy_findings", []),
            recommended_next_action=NextAction(
                action_type=nba.get("action_type", "manual_review"),
                target_group=nba.get("target_group", ""),
                reason=nba.get("reason", ""),
                requires_human_approval=nba.get("requires_human_approval", True),
            ),
            draft_payload=DraftPayload(
                subject=dp.get("subject", ""),
                body=dp.get("body", ""),
            ),
            confidence=float(parsed.get("confidence", 0.5)),
            correlation_id=result["_correlation_id"],
            model_used=result.get("_model", ""),
            latency_ms=result.get("_latency_ms", 0),
        )

    logger.warning("LLM response could not be parsed for case analysis.")
    log_flow(step="Step 3", box="Fallback", element="recommendation_service.py",
            action="PARSE_FAIL", path="local_fallback",
            details=f"LLM response could not be parsed for case {row.get('case_id','?')}")
    return CaseAnalysisResult(
        case_id=str(row.get("case_id", "")),
        status_assessment="Analysis could not be parsed.",
        missing_fields=[],
        risk_level="unknown",
        policy_findings=[],
        recommended_next_action=NextAction("manual_review", "IT Ops", "Parse failure", True),
        draft_payload=DraftPayload("", ""),
        confidence=0.0,
        correlation_id=result.get("_correlation_id", ""),
        model_used=result.get("_model", ""),
        latency_ms=result.get("_latency_ms", 0),
    )
