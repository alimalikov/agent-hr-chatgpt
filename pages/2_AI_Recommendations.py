"""
Page 2 — AI Recommendations: structured display of process optimization suggestions.
Handles both n8n-sourced (dict) and local-LLM (dataclass) result formats.
Includes a history section showing past analysis runs from Azure SQL.
"""

import json
import streamlit as st
import pandas as pd

from config.settings import DEBUG
from services.recommendation_history import load_history

st.set_page_config(page_title="AI Recommendations — Onboarding Copilot", layout="wide")
st.title("AI Recommendations")

# ── Check for analysis results in session state ─────────────────────────────
# n8n result is stored as a dict; local LLM result is a ProcessAnalysisResult dataclass
n8n_result = st.session_state.get("process_analysis_result")  # dict from n8n
local_result = st.session_state.get("process_analysis")       # dataclass from local LLM

has_n8n = (
    n8n_result
    and isinstance(n8n_result, dict)
    and n8n_result.get("status") == "ok"
)
has_local = local_result is not None

if not has_n8n and not has_local:
    st.info(
        "No analysis results in this session.  \n"
        "Go to **Overview** and click **Run AI Process Analysis** to generate new recommendations."
    )
    # Still show history below even if no current session result


# ═══════════════════════════════════════════════════════════════════════════════
# Helper: render from n8n dict format
# ═══════════════════════════════════════════════════════════════════════════════
def _render_n8n(res: dict) -> None:
    ai = res.get("ai_result", res)  # allow nested or flat

    st.subheader("Executive Summary")
    st.markdown(ai.get("summary", "(no summary returned)"))
    st.caption(
        f"Source: n8n  |  "
        f"Correlation ID: `{res.get('correlation_id', '—')}`  |  "
        f"Model: `{res.get('model_used', '—')}`"
    )

    st.markdown("---")

    recs = ai.get("recommendations", [])
    st.subheader(f"Recommendations ({len(recs)})")

    if not recs:
        st.warning("The AI returned no structured recommendations. Try re-running the analysis.")
        return

    for idx, rec in enumerate(recs, 1):
        with st.container():
            st.markdown(f"### {idx}. {rec.get('title', 'Untitled')}")
            st.markdown(f"**Problem:** {rec.get('problem', '—')}")
            st.markdown(f"**Reasoning:** {rec.get('reasoning', '—')}")
            st.markdown(f"**Expected Impact:** {rec.get('expected_impact', '—')}")

            if rec.get("requires_human_review"):
                st.warning("Requires human review before action")

            st.markdown("---")

    if DEBUG:
        with st.expander("🔧 Debug — Raw n8n Response"):
            st.json(res)


# ═══════════════════════════════════════════════════════════════════════════════
# Helper: render from local dataclass format
# ═══════════════════════════════════════════════════════════════════════════════
def _render_local(result) -> None:
    st.subheader("Executive Summary")
    st.markdown(result.summary)
    st.caption(
        f"Model: `{result.model_used}`  |  "
        f"Correlation ID: `{result.correlation_id}`  |  "
        f"Latency: {result.latency_ms} ms"
    )

    st.markdown("---")

    st.subheader(f"Recommendations ({len(result.recommendations)})")

    if not result.recommendations:
        st.warning("The AI returned no structured recommendations. Try re-running the analysis.")
        return

    for idx, rec in enumerate(result.recommendations, 1):
        with st.container():
            st.markdown(f"### {idx}. {rec.title}")
            st.markdown(f"**Problem:** {rec.problem}")
            st.markdown(f"**Reasoning:** {rec.reasoning}")
            st.markdown(f"**Expected Impact:** {rec.expected_impact}")

            if rec.requires_human_review:
                st.warning("Requires human review before action")

            st.markdown("---")

    if DEBUG:
        with st.expander("🔧 Debug — Raw Analysis Object"):
            st.json({
                "summary": result.summary,
                "recommendations": [
                    {
                        "title": r.title,
                        "problem": r.problem,
                        "reasoning": r.reasoning,
                        "evidence": r.evidence,
                        "expected_impact": r.expected_impact,
                        "confidence": r.confidence,
                        "requires_human_review": r.requires_human_review,
                    }
                    for r in result.recommendations
                ],
                "correlation_id": result.correlation_id,
                "model_used": result.model_used,
                "latency_ms": result.latency_ms,
            })


# ═══════════════════════════════════════════════════════════════════════════════
# Render whichever result is available (n8n takes priority)
# ═══════════════════════════════════════════════════════════════════════════════
if has_n8n:
    st.caption("Results source: n8n workflow")
    _render_n8n(n8n_result)
elif has_local:
    st.caption("Results source: local LLM")
    _render_local(local_result)
else:
    pass  # no current session result — history still shown below


# ═══════════════════════════════════════════════════════════════════════════════
# Past analysis runs (from Azure SQL)
# ═══════════════════════════════════════════════════════════════════════════════
st.markdown("---")
st.subheader("Previous Analysis Runs")

history = load_history(limit=20)

if not history:
    st.info("No past analysis runs saved yet. Run an analysis from the Overview page to start building history.")
else:
    # Summary table
    rows = []
    for h in history:
        ts = h.get("run_timestamp", "")
        if hasattr(ts, "strftime"):
            ts = ts.strftime("%Y-%m-%d %H:%M")
        rows.append({
            "Date": ts,
            "Source": h.get("source", ""),
            "Model": h.get("model_used", ""),
            "Cases Analyzed": h.get("case_count", ""),
            "Recommendations": len(h.get("recommendations", [])),
            "Latency (ms)": h.get("latency_ms") or "—",
        })
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)

    # Expandable detail for each run
    for i, h in enumerate(history):
        ts = h.get("run_timestamp", "")
        if hasattr(ts, "strftime"):
            ts = ts.strftime("%Y-%m-%d %H:%M")
        recs = h.get("recommendations", [])
        label = f"Run {ts}  —  {len(recs)} recommendations  ({h.get('source', '')})"
        with st.expander(label):
            st.markdown(f"**Summary:** {h.get('summary', '—')}")
            st.markdown(f"**Model:** {h.get('model_used', '—')}  |  **Correlation ID:** {h.get('correlation_id', '—')}")
            if recs:
                for idx, rec in enumerate(recs, 1):
                    st.markdown(f"**{idx}. {rec.get('title', 'Untitled')}**")
                    st.markdown(f"Problem: {rec.get('problem', '—')}")
                    st.markdown(f"Expected Impact: {rec.get('expected_impact', '—')}")
            else:
                st.caption("No recommendations in this run.")
