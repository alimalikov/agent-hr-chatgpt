"""
Access Onboarding Copilot — main entry point.
Run:  streamlit run Home.py
"""

import streamlit as st

# ── Page config (must be first Streamlit call) ───────────────────────────────
st.set_page_config(
    page_title="Onboarding Copilot",
    page_icon="🏢",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Sidebar branding ────────────────────────────────────────────────────────
st.sidebar.title("Onboarding Copilot")
st.sidebar.markdown("---")

# ── Imports ──────────────────────────────────────────────────────────────────
from config.settings import validate_api_key          # noqa: E402
from services.flow_logger import reset_session, FLOW_LOG_PATH  # noqa: E402
import json as _json

# ── Landing page ─────────────────────────────────────────────────────────────
st.title("Access Onboarding Copilot")
st.markdown(
    "AI-assisted tool for analyzing and optimizing employee access provisioning.",
    unsafe_allow_html=False,
)

st.markdown("---")

# ── Capability overview ───────────────────────────────────────────────────────
st.subheader("What this tool does")

cap1, cap2 = st.columns(2)

with cap1:
    st.markdown("**SLA & Bottleneck Monitoring**")
    st.caption(
        "Tracks time-to-provision per case, flags SLA breaches, and identifies "
        "which departments or approval stages are causing delays."
    )
    st.markdown("**AI Process Analysis**")
    st.caption(
        "Sends aggregated metrics to an LLM and returns ranked, actionable "
        "recommendations for reducing onboarding cycle time."
    )
    st.markdown("**Azure SQL Integration**")
    st.caption(
        "All onboarding cases and audit records are stored in Azure SQL. "
        "New cases can be submitted directly through the Data Entry page."
    )

with cap2:
    st.markdown("**Case-Level Guidance**")
    st.caption(
        "Drill into any individual onboarding case, review its status, "
        "and get a next-best-action suggestion from the AI."
    )
    st.markdown("**Compliance & Audit Trail**")
    st.caption(
        "Every AI suggestion requires human approval before it's actioned. "
        "All decisions are logged with timestamps for full auditability."
    )
    st.markdown("**Flow Tracing**")
    st.caption(
        "Every step — data loads, AI calls, approvals — is logged to "
        "flow_trace.json for debugging and transparency."
    )

st.markdown("---")

# ── Navigation guide ──────────────────────────────────────────────────────────
st.subheader("Pages")

col1, col2, col3, col4 = st.columns(4)
with col1:
    st.page_link("pages/1_Overview.py", label="**Overview**")
    st.caption("KPIs, charts, and bottleneck analysis")
with col2:
    st.page_link("pages/2_AI_Recommendations.py", label="**AI Recommendations**")
    st.caption("LLM-generated suggestions grounded in real metrics")
with col3:
    st.page_link("pages/3_Case_Explorer.py", label="**Case Explorer**")
    st.caption("Inspect individual cases and get next-best-action guidance")
with col4:
    st.page_link("pages/4_Approval_and_Audit.py", label="**Approval & Audit**")
    st.caption("Human-in-the-loop review queue with full audit trail")

st.markdown(
    '<hr style="border: none; border-top: 1px solid #444; margin: 1.5rem 0;">',
    unsafe_allow_html=True,
)

de_col, de_desc = st.columns([1, 3])
with de_col:
    st.page_link("pages/5_Data_Entry.py", label="**Data Entry**")
with de_desc:
    st.caption("Submit new onboarding access requests directly to Azure SQL.")

st.markdown("---")

# ── Health checks ────────────────────────────────────────────────────────────
hc1, hc2 = st.columns(2)
with hc1:
    if validate_api_key():
        st.success("LLM API key configured ✓")
    else:
        st.warning(
            "**OPENROUTER_API_KEY** is not set.  \n"
            "Add it to a `.env` file — see `.env.example` for the template."
        )
with hc2:
    from config.settings import USE_AZURE_SQL
    if USE_AZURE_SQL:
        from services.db_service import test_azure_connection
        if test_azure_connection():
            st.success("Azure SQL connected ✓")
        else:
            st.error("Azure SQL configured but unreachable")
    else:
        st.info("Azure SQL not configured — using local CSV")

# ── Flow Trace controls ───────────────────────────────────────────────────────
st.markdown("---")
st.subheader("Flow Trace")
st.caption("Logs every step — data loads, AI calls, approvals — to `flow_trace.json`.")

col_reset, col_status = st.columns([1, 3])
if col_reset.button("Reset Flow Trace", type="secondary"):
    sid = reset_session()
    st.success(f"Trace reset. New session: `{sid}`")

if FLOW_LOG_PATH.exists():
    with open(FLOW_LOG_PATH, "r", encoding="utf-8") as _f:
        _events = _json.load(_f)
    col_status.info(f"`flow_trace.json` — **{len(_events)}** events recorded")
else:
    col_status.info("No trace file yet. Interact with the app to generate one.")
