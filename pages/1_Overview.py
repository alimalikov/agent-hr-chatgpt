"""
Page 1 — Overview: process-level KPIs, charts, and bottleneck analysis.
Tries n8n webhook first; falls back to direct LLM call if n8n is unreachable.
"""

import streamlit as st
import pandas as pd

from services.data_service import load_onboarding_cases, validate_columns
from services.metrics_service import (
    compute_kpis,
    compute_blocker_distribution,
    compute_approval_delays,
    compute_department_breakdown,
)
from services.n8n_client import call_analyze_process, is_n8n_available
from services.recommendation_history import save_n8n_result, save_local_result
from config.settings import validate_api_key
from services.flow_logger import log_flow

st.set_page_config(page_title="Overview — Onboarding Copilot", layout="wide")
st.title("Process Overview")

# ── Session state init ───────────────────────────────────────────────────────
if "process_analysis_result" not in st.session_state:
    st.session_state.process_analysis_result = None

# ── Load data ────────────────────────────────────────────────────────────────
try:
    df = load_onboarding_cases()
    log_flow(step="FlowB-1", box="01-Dashboard", element="Process Overview",
            action="LOAD_DATA", details=f"Loaded {len(df)} onboarding cases",
            arrow_to="04-Data → Onboarding Case Data")
except Exception as exc:
    st.error(f"Failed to load onboarding data: {exc}")
    st.stop()

missing_cols = validate_columns(df)
if missing_cols:
    st.warning(f"Dataset is missing columns: {missing_cols}")

# ── Filters ──────────────────────────────────────────────────────────────────
with st.sidebar:
    st.header("Filters")
    departments = ["All"] + sorted(df["department"].dropna().unique().tolist())
    sel_dept = st.selectbox("Department", departments)

    countries = ["All"] + sorted(df["country"].dropna().unique().tolist())
    sel_country = st.selectbox("Country", countries)

    role_families = ["All"] + sorted(df["role_family"].dropna().unique().tolist())
    sel_role = st.selectbox("Role Family", role_families)

    date_min = df["request_created_at"].min().date()
    date_max = df["request_created_at"].max().date()
    sel_dates = st.date_input("Date range", value=(date_min, date_max))

filtered = df.copy()
if sel_dept != "All":
    filtered = filtered[filtered["department"] == sel_dept]
if sel_country != "All":
    filtered = filtered[filtered["country"] == sel_country]
if sel_role != "All":
    filtered = filtered[filtered["role_family"] == sel_role]
if len(sel_dates) == 2:
    filtered = filtered[
        (filtered["request_created_at"].dt.date >= sel_dates[0])
        & (filtered["request_created_at"].dt.date <= sel_dates[1])
    ]

st.caption(f"Showing **{len(filtered)}** of {len(df)} cases")

# ── KPI cards ────────────────────────────────────────────────────────────────
kpis = compute_kpis(filtered)

col1, col2, col3, col4 = st.columns(4)
col1.metric("Avg Cycle Time", f"{kpis['avg_cycle_time_hours'] or '—'} h")
col2.metric("SLA Breach Rate", f"{kpis['sla_breach_rate']}%")
col3.metric("Rework Rate", f"{kpis['rework_rate']}%")
col4.metric("High-Risk Cases", kpis["high_risk_count"])

delays = compute_approval_delays(filtered)
d1, d2 = st.columns(2)
d1.metric("Manager Approval (median)", f"{delays['manager_approval_median_hours'] or '—'} h")
d2.metric("Security Approval (median)", f"{delays['security_approval_median_hours'] or '—'} h")

st.markdown("---")

# ── Charts ───────────────────────────────────────────────────────────────────
chart_left, chart_right = st.columns(2)

with chart_left:
    st.subheader("Top Blocker Reasons")
    blockers = compute_blocker_distribution(filtered)
    if not blockers.empty:
        st.bar_chart(blockers.set_index("blocker_reason")["count"])
    else:
        st.info("No blockers in filtered data.")

with chart_right:
    st.subheader("Cases by Department")
    dept_df = compute_department_breakdown(filtered)
    if not dept_df.empty:
        chart_data = dept_df.set_index("department")[["cases"]]
        st.bar_chart(chart_data)
    else:
        st.info("No data.")

st.markdown("---")

# ── Department detail table ──────────────────────────────────────────────────
st.subheader("Department Breakdown")
if not dept_df.empty:
    dept_display = dept_df.rename(columns={
        "department": "Department",
        "cases": "Cases",
        "sla_breach_pct": "SLA Breach %",
    })
    st.dataframe(dept_display, hide_index=True)
else:
    st.info("No data.")

st.markdown("---")

# ── AI Process Analysis trigger ──────────────────────────────────────────────
st.subheader("AI Process Analysis")

# Prepare case records for n8n (serializable dicts)
def _filtered_to_records(fdf: pd.DataFrame) -> list[dict]:
    """Convert filtered DataFrame to JSON-serializable list of dicts."""
    records = fdf.copy()
    for col in records.select_dtypes(include=["datetime64[ns]", "datetime64"]).columns:
        records[col] = records[col].astype(str)
    return records.to_dict(orient="records")

n8n_up = is_n8n_available()
if n8n_up:
    st.caption("n8n connected — analysis will be routed through n8n workflows")
else:
    st.caption("n8n not reachable — will use direct LLM call")

if st.button("Run AI Process Analysis", type="primary"):
    log_flow(step="FlowB-2", box="01-Dashboard", element="Process Overview",
            action="BUTTON_CLICK", details="Analyst clicked 'Run AI Process Analysis'",
            data_snapshot={"filtered_cases": len(filtered)},
            arrow_to="02-n8n → Analyze Process Workflow (or Fallback)")
    with st.spinner("Analyzing process data with AI..."):
        used_n8n = False

        # ── Try n8n first ────────────────────────────────────────────
        if n8n_up:
            try:
                log_flow(step="FlowB-2", box="02-n8n", element="Analyze Process Workflow",
                        action="N8N_CALL", path="n8n",
                        details=f"POST /webhook/analyze-process with {len(filtered)} cases",
                        arrow_to="03-LLM → OpenRouter/MiniMax M2")
                cases_payload = _filtered_to_records(filtered)
                n8n_result = call_analyze_process(cases_payload)
                st.session_state["process_analysis_result"] = n8n_result
                used_n8n = True
                save_n8n_result(n8n_result, case_count=len(filtered))
                log_flow(step="FlowB-3", box="02-n8n", element="Analyze Process Workflow",
                        action="N8N_RESULT", path="n8n",
                        details=f"n8n returned status={n8n_result.get('status')}",
                        arrow_to="01-Dashboard → Process Overview")
            except Exception as exc:
                log_flow(step="FlowB-2", box="02-n8n", element="Analyze Process Workflow",
                        action="N8N_FAIL", path="n8n",
                        details=f"n8n call failed: {exc}, falling back to direct LLM")
                st.warning(f"n8n call failed ({exc}), falling back to direct LLM…")

        # ── Fallback: direct LLM ─────────────────────────────────────
        if not used_n8n:
            if not validate_api_key():
                st.error("No API key configured and n8n is not available. Set OPENROUTER_API_KEY in `.env`.")
                st.stop()

            log_flow(step="FlowB-2", box="Fallback", element="recommendation_service.py",
                    action="FALLBACK_START", path="local_fallback",
                    details="n8n unavailable, using run_process_analysis() directly",
                    arrow_to="Fallback → llm_service.py → 03-LLM")
            from services.recommendation_service import run_process_analysis
            result = run_process_analysis(filtered)
            # Store in legacy format for the Recommendations page
            st.session_state["process_analysis"] = result
            st.session_state["process_analysis_result"] = None
            save_local_result(result, case_count=len(filtered))

            log_flow(step="FlowB-4", box="Fallback", element="recommendation_service.py",
                    action="FALLBACK_RESULT", path="local_fallback",
                    details=f"{len(result.recommendations)} recommendations, model={result.model_used}, latency={result.latency_ms}ms",
                    data_snapshot={"correlation_id": result.correlation_id, "rec_count": len(result.recommendations)},
                    arrow_to="01-Dashboard → AI Recommendations page")

            from services.audit_service import log_entry
            from models.schemas import AuditEntry
            log_entry(AuditEntry(
                action_type="process_analysis",
                status="completed",
                model_used=result.model_used,
                correlation_id=result.correlation_id,
                details=f"{len(result.recommendations)} recommendations generated",
            ))
            log_flow(step="FlowB-4", box="04-Data", element="Audit Log DB",
                    action="AUDIT_WRITE", path="local_fallback",
                    details="Logged process_analysis entry to SQLite")

    # ── Display result ───────────────────────────────────────────────
    n8n_res = st.session_state.get("process_analysis_result")
    local_res = st.session_state.get("process_analysis")

    if n8n_res and n8n_res.get("status") == "ok":
        ai = n8n_res.get("ai_result", {})
        recs = ai.get("recommendations", [])
        st.success(f"Analysis complete via n8n — {len(recs)} recommendations. Go to **AI Recommendations**.")
        # Also store for the Recommendations page
        st.session_state["process_analysis_n8n"] = n8n_res
    elif n8n_res:
        st.warning(f"n8n returned unexpected status: {n8n_res}")
    elif local_res:
        st.success(
            f"Analysis complete (direct LLM) — {len(local_res.recommendations)} recommendations.  "
            "Go to **AI Recommendations** page."
        )
        st.caption(f"Correlation ID: `{local_res.correlation_id}`  |  Latency: {local_res.latency_ms} ms")
