"""
Page 3 — Case Explorer: inspect individual onboarding cases
and generate AI-powered next-best-action recommendations.
Tries n8n webhook first; falls back to direct LLM if n8n is unreachable.
"""

import streamlit as st
import pandas as pd

from services.data_service import load_onboarding_cases, load_policy_rules
from services.n8n_client import call_analyze_case, is_n8n_available
from services.case_analysis_history import save_n8n_case_result, save_local_case_result, load_case_history
from config.settings import validate_api_key, DEBUG
from services.flow_logger import log_flow

st.set_page_config(page_title="Case Explorer — Onboarding Copilot", layout="wide")
st.title("Case Explorer")

# ── Session state init ───────────────────────────────────────────────────────
if "case_analysis_result" not in st.session_state:
    st.session_state.case_analysis_result = None

# ── Load data ────────────────────────────────────────────────────────────────
try:
    df = load_onboarding_cases()
    policy = load_policy_rules()
    log_flow(step="Step 1", box="01-Dashboard", element="Case Explorer",
            action="LOAD_DATA", details=f"Loaded {len(df)} cases from CSV + policy_rules.json",
            arrow_to="04-Data → Onboarding Case Data + Policy Rules")
except Exception as exc:
    st.error(f"Data load error: {exc}")
    st.stop()

# ── Filters / search ────────────────────────────────────────────────────────
with st.sidebar:
    st.header("Case Filters")
    search_id = st.text_input("Search by Case ID", placeholder="e.g. OB-1005")
    status_filter = st.multiselect(
        "Final Status",
        options=sorted(df["final_status"].dropna().unique()),
        default=sorted(df["final_status"].dropna().unique()),
    )
    risk_filter = st.multiselect(
        "Access Risk Level",
        options=sorted(df["access_risk_level"].dropna().unique()),
        default=sorted(df["access_risk_level"].dropna().unique()),
    )

view = df.copy()
if search_id:
    view = view[view["case_id"].str.contains(search_id, case=False, na=False)]
if status_filter:
    view = view[view["final_status"].isin(status_filter)]
if risk_filter:
    view = view[view["access_risk_level"].isin(risk_filter)]

# ── Case table ───────────────────────────────────────────────────────────────
st.subheader(f"Cases ({len(view)})")
display_cols = [
    "case_id", "employee_type", "department", "country", "role_family",
    "access_risk_level", "sla_breached", "final_status",
]
st.dataframe(
    view[display_cols].reset_index(drop=True),
    hide_index=True,
)

# ── Case selection ───────────────────────────────────────────────────────────
st.markdown("---")
st.subheader("Case Details")

case_ids = view["case_id"].tolist()
if not case_ids:
    st.info("No cases match the current filters.")
    st.stop()

selected_id = st.selectbox("Select a case", case_ids)
row = df[df["case_id"] == selected_id].iloc[0]

log_flow(step="Step 1", box="01-Dashboard", element="Case Explorer",
        action="SELECT_CASE", details=f"Analyst selected case {selected_id}",
        data_snapshot={"case_id": selected_id, "dept": str(row['department']),
                       "risk": str(row['access_risk_level']), "country": str(row['country'])})

# Details panel — two rows: info grid + metrics
c1, c2, c3 = st.columns(3)
with c1:
    st.markdown(f"<span style='color:#888;font-size:0.85rem'>Employee Type</span><br><b>{row['employee_type']}</b>", unsafe_allow_html=True)
    st.markdown(f"<span style='color:#888;font-size:0.85rem'>Department</span><br><b>{row['department']}</b>", unsafe_allow_html=True)
    st.markdown(f"<span style='color:#888;font-size:0.85rem'>Country</span><br><b>{row['country']}</b>", unsafe_allow_html=True)
with c2:
    st.markdown(f"<span style='color:#888;font-size:0.85rem'>Role Family</span><br><b>{row['role_family']}</b>", unsafe_allow_html=True)
    st.markdown(f"<span style='color:#888;font-size:0.85rem'>Requested Apps</span><br><b>{row['requested_apps']}</b>", unsafe_allow_html=True)
    st.markdown(f"<span style='color:#888;font-size:0.85rem'>Risk Level</span><br><b>{row['access_risk_level']}</b>", unsafe_allow_html=True)
with c3:
    st.markdown(f"<span style='color:#888;font-size:0.85rem'>Request Created</span><br><b>{row['request_created_at']}</b>", unsafe_allow_html=True)
    st.markdown(f"<span style='color:#888;font-size:0.85rem'>Manager Approved</span><br><b>{row['manager_approved_at']}</b>", unsafe_allow_html=True)
    st.markdown(f"<span style='color:#888;font-size:0.85rem'>Security Approved</span><br><b>{row['security_approved_at']}</b>", unsafe_allow_html=True)
    st.markdown(f"<span style='color:#888;font-size:0.85rem'>Provisioning Done</span><br><b>{row['provisioning_completed_at']}</b>", unsafe_allow_html=True)

st.markdown("")
m1, m2, m3, m4 = st.columns(4)
m1.metric("SLA Breached", "Yes" if row["sla_breached"] else "No")
m2.metric("Rework Count", int(row["rework_count"]))
m3.metric("Missing Fields", int(row["missing_fields_count"]))
m4.metric("Status", row["final_status"])

if row["blocker_reason"] and str(row["blocker_reason"]) != "nan":
    st.error(f"**Blocker:** {row['blocker_reason']}")

# ── Deterministic checks ────────────────────────────────────────────────────
st.markdown("---")
st.subheader("Deterministic Pre-checks")

# Collect check results as (severity, message) tuples
# severity: 'error' | 'warning' | 'info'
_checks: list[tuple[str, str]] = []

if row["missing_fields_count"] > 0:
    _checks.append(("warning", f"{int(row['missing_fields_count'])} mandatory field(s) may be missing."))
if pd.isna(row["manager_approved_at"]):
    _checks.append(("warning", "Manager approval is missing."))
if pd.isna(row["security_approved_at"]):
    _checks.append(("warning", "Security approval is missing."))
if row["sla_breached"]:
    _checks.append(("error", "SLA has been breached."))
if row["rework_count"] > 0:
    _checks.append(("warning", f"Case required {int(row['rework_count'])} rework cycle(s)."))

# Policy check — risk-level approvals
risk = str(row["access_risk_level"]).lower()
req_approvals = policy.get("approval_rules_by_risk_level", {}).get(risk, {}).get("required_approvals", [])
if "ciso_delegate" in req_approvals and pd.isna(row["security_approved_at"]):
    _checks.append(("error", "CISO-delegate approval required for this risk level but security approval missing."))

# Country exceptions
country_exc = policy.get("country_specific_exceptions", {}).get(row["country"], {})
if country_exc.get("dpa_required") and row["employee_type"] == "Contractor":
    _checks.append(("info", f"Country ({row['country']}): DPA required for contractor access."))
if country_exc.get("additional_review"):
    _checks.append(("info", f"Country ({row['country']}): {country_exc['additional_review']}"))

if _checks:
    for severity, msg in _checks:
        if severity == "error":
            st.error(msg)
        elif severity == "warning":
            st.warning(msg)
        else:
            st.info(msg)
    log_flow(step="Step 1", box="01-Dashboard", element="Deterministic Pre-checks",
            action="PRE_CHECKS_FLAGS", details=f"{len(_checks)} issue(s) found in pre-checks",
            data_snapshot={"checks": [m for _, m in _checks]},
            arrow_to="Displayed in Case Explorer")
else:
    st.success("All deterministic checks passed.")
    log_flow(step="Step 1", box="01-Dashboard", element="Deterministic Pre-checks",
            action="PRE_CHECKS_PASS", details="All deterministic checks passed")

# ── AI Case Analysis ────────────────────────────────────────────────────────
st.markdown("---")
st.subheader("AI Case Analysis")

def _row_to_serializable(r: pd.Series) -> dict:
    """Convert a DataFrame row to a JSON-safe dict."""
    d = r.to_dict()
    for k, v in d.items():
        if hasattr(v, "isoformat"):
            d[k] = v.isoformat()
        elif pd.isna(v):
            d[k] = None
    return d

n8n_up = is_n8n_available()
if n8n_up:
    st.caption("n8n connected — case analysis will be routed through n8n")
else:
    st.caption("n8n not reachable — will use direct LLM call")

if st.button("Analyze Selected Case", type="primary"):
    log_flow(step="Step 2", box="01-Dashboard", element="Case Explorer",
            action="BUTTON_CLICK", details=f"Analyst clicked 'Analyze Selected Case' for {selected_id}",
            data_snapshot={"case_id": selected_id, "n8n_available": n8n_up},
            arrow_to="02-n8n → Analyze Case Workflow (or Fallback)")
    with st.spinner("Running AI analysis on this case..."):
        used_n8n = False

        # ── Try n8n first ────────────────────────────────────────────
        if n8n_up:
            try:
                case_dict = _row_to_serializable(row)
                log_flow(step="Step 2", box="02-n8n", element="Analyze Case Workflow",
                        action="N8N_CALL", path="n8n",
                        details=f"POST /webhook/analyze-case with case={selected_id} + policy_rules",
                        arrow_to="03-LLM → OpenRouter/MiniMax M2")
                n8n_result = call_analyze_case(case_dict, policy)
                st.session_state["case_analysis_result"] = n8n_result
                used_n8n = True
                save_n8n_case_result(n8n_result)
                log_flow(step="Step 3", box="02-n8n", element="Analyze Case Workflow",
                        action="N8N_RESULT", path="n8n",
                        details=f"n8n returned status={n8n_result.get('status')}",
                        data_snapshot={"risk": n8n_result.get('ai_result',{}).get('risk_level'),
                                       "confidence": n8n_result.get('ai_result',{}).get('confidence')},
                        arrow_to="01-Dashboard → Case Explorer")
            except Exception as exc:
                log_flow(step="Step 2", box="02-n8n", element="Analyze Case Workflow",
                        action="N8N_FAIL", path="n8n",
                        details=f"n8n call failed: {exc}, falling back to direct LLM")
                st.warning(f"n8n call failed ({exc}), falling back to direct LLM…")

        # ── Fallback: direct LLM ─────────────────────────────────────
        if not used_n8n:
            if not validate_api_key():
                st.error("No API key configured and n8n is not available.")
                st.stop()

            from services.recommendation_service import run_case_analysis
            from services.audit_service import log_entry
            from models.schemas import AuditEntry

            log_flow(step="Step 2", box="Fallback", element="recommendation_service.py",
                    action="FALLBACK_START", path="local_fallback",
                    details=f"n8n unavailable, using run_case_analysis() for case {selected_id}",
                    arrow_to="Fallback → llm_service.py → 03-LLM")
            case_result = run_case_analysis(row, policy)

            log_flow(step="Step 3", box="Fallback", element="recommendation_service.py",
                    action="FALLBACK_RESULT", path="local_fallback",
                    details=f"LLM returned: risk={case_result.risk_level}, action={case_result.recommended_next_action.action_type}, confidence={case_result.confidence:.0%}",
                    data_snapshot={"case_id": case_result.case_id, "risk": case_result.risk_level,
                                   "action": case_result.recommended_next_action.action_type,
                                   "confidence": case_result.confidence, "model": case_result.model_used,
                                   "latency_ms": case_result.latency_ms,
                                   "correlation_id": case_result.correlation_id},
                    arrow_to="01-Dashboard → Case Explorer")

            # Store for approval page (legacy format)
            if "pending_actions" not in st.session_state:
                st.session_state["pending_actions"] = []
            st.session_state["pending_actions"].append(case_result)
            st.session_state[f"case_analysis_{selected_id}"] = case_result
            st.session_state["case_analysis_result"] = None  # clear n8n result
            save_local_case_result(case_result)

            log_flow(step="Step 4", box="01-Dashboard", element="Case Explorer",
                    action="QUEUE_PENDING", path="local_fallback",
                    details=f"Case {case_result.case_id} added to pending_actions for approval",
                    arrow_to="01-Dashboard → Approval & Audit (Pending tab)")

            log_entry(AuditEntry(
                action_type="case_analysis",
                case_id=case_result.case_id,
                status="pending",
                model_used=case_result.model_used,
                correlation_id=case_result.correlation_id,
                details=f"Risk={case_result.risk_level}, Action={case_result.recommended_next_action.action_type}",
            ))
            log_flow(step="Step 4", box="04-Data", element="Audit Log DB",
                    action="AUDIT_WRITE", path="local_fallback",
                    details=f"Logged case_analysis entry for {case_result.case_id}, status=pending",
                    data_snapshot={"correlation_id": case_result.correlation_id})

    # ── Helper: render analysis result in a clean card layout ─────
    def _render_analysis(ai: dict, source_label: str = "") -> None:
        """Render case analysis result as structured cards, not bullet points."""
        if source_label:
            st.success(f"Case analysis complete ({source_label})")

        # Row 1 — key metrics
        r1, r2, r3 = st.columns(3)
        r1.metric("Risk Level", str(ai.get("risk_level", "—")).upper())
        conf = ai.get("confidence", 0)
        r2.metric("Confidence", f"{conf:.0%}" if isinstance(conf, (int, float)) else str(conf))
        nba = ai.get("recommended_next_action", {})
        r3.metric("Next Action", nba.get("action_type", "—"))

        # Row 2 — status assessment in a container
        st.markdown(
            f"<div style='background:#1e1e2e;border-left:4px solid #4a9eff;padding:12px 16px;"
            f"border-radius:6px;margin:8px 0'>"
            f"<span style='color:#888;font-size:0.8rem'>Status Assessment</span><br>"
            f"<span style='font-size:0.95rem'>{ai.get('status_assessment', '—')}</span></div>",
            unsafe_allow_html=True,
        )

        # Missing fields
        missing = ai.get("missing_fields", [])
        if missing:
            st.warning(f"**Missing Fields:** {', '.join(missing)}")

        # Policy findings — each in its own info box
        findings = ai.get("policy_findings", [])
        if findings:
            st.markdown("<span style='font-weight:600;font-size:0.95rem'>Policy Findings</span>", unsafe_allow_html=True)
            for pf in findings:
                st.info(pf)

        # Recommended Next Action — structured card
        st.markdown(
            "<div style='background:#1e1e2e;border-left:4px solid #50c878;padding:12px 16px;"
            "border-radius:6px;margin:12px 0'>"
            "<span style='font-weight:600;font-size:0.95rem'>Recommended Next Action</span></div>",
            unsafe_allow_html=True,
        )
        na1, na2 = st.columns(2)
        with na1:
            st.markdown(f"<span style='color:#888;font-size:0.8rem'>Type</span><br><b>{nba.get('action_type', '—')}</b>", unsafe_allow_html=True)
            st.markdown(f"<span style='color:#888;font-size:0.8rem'>Target</span><br><b>{nba.get('target_group', '—')}</b>", unsafe_allow_html=True)
        with na2:
            st.markdown(f"<span style='color:#888;font-size:0.8rem'>Requires Approval</span><br><b>{'Yes' if nba.get('requires_human_approval', True) else 'No'}</b>", unsafe_allow_html=True)
        st.markdown(
            f"<div style='background:#1a1a2a;padding:10px 14px;border-radius:4px;margin:4px 0'>"
            f"<span style='color:#888;font-size:0.8rem'>Reason</span><br>"
            f"<span style='font-size:0.9rem'>{nba.get('reason', '—')}</span></div>",
            unsafe_allow_html=True,
        )

        # Draft notification
        dp = ai.get("draft_payload", {})
        if dp.get("subject"):
            with st.expander("Draft Notification / Ticket"):
                st.markdown(f"**Subject:** {dp['subject']}")
                st.text_area("Draft body", value=dp.get("body", ""), height=180, key=f"draft_{ai.get('case_id', '')}")

        if nba.get("requires_human_approval", True):
            st.warning("This action requires human approval. Go to **Approval & Audit** to review.")

    # ── Display n8n result ───────────────────────────────────────────
    n8n_res = st.session_state.get("case_analysis_result")
    if n8n_res and n8n_res.get("status") == "ok":
        ai = n8n_res.get("ai_result", {})
        _render_analysis(ai, source_label="via n8n")

    elif n8n_res:
        st.warning(f"n8n returned unexpected result: {n8n_res}")

    # ── Display local fallback result ────────────────────────────────
    elif not used_n8n:
        case_result_key = f"case_analysis_{selected_id}"
        local_res = st.session_state.get(case_result_key)
        if local_res:
            r = local_res
            # Convert dataclass to dict for the shared renderer
            import dataclasses, json as _json
            ai_dict = {
                "case_id": r.case_id,
                "risk_level": r.risk_level,
                "confidence": r.confidence,
                "status_assessment": r.status_assessment,
                "missing_fields": r.missing_fields,
                "policy_findings": r.policy_findings,
                "recommended_next_action": {
                    "action_type": r.recommended_next_action.action_type,
                    "target_group": r.recommended_next_action.target_group,
                    "reason": r.recommended_next_action.reason,
                    "requires_human_approval": r.recommended_next_action.requires_human_approval,
                },
                "draft_payload": {
                    "subject": r.draft_payload.subject,
                    "body": r.draft_payload.body,
                },
            }
            _render_analysis(ai_dict, source_label="direct LLM")
            st.caption(
                f"Correlation ID: `{r.correlation_id}`  |  "
                f"Latency: {r.latency_ms} ms  |  "
                f"Model: `{r.model_used}`"
            )

            if DEBUG:
                with st.expander("Debug — Raw Analysis"):
                    st.json(_json.loads(_json.dumps(dataclasses.asdict(local_res), default=str)))

# ═══════════════════════════════════════════════════════════════════════════════
# Past case analysis runs (from Azure SQL)
# ═══════════════════════════════════════════════════════════════════════════════
st.markdown("---")
st.subheader("Previous Case Analyses")

case_history = load_case_history(limit=30)

if not case_history:
    st.info("No past case analyses saved yet. Analyze a case above to start building history.")
else:
    hist_rows = []
    for h in case_history:
        ts = h.get("run_timestamp", "")
        if hasattr(ts, "strftime"):
            ts = ts.strftime("%Y-%m-%d %H:%M")
        hist_rows.append({
            "Date": ts,
            "Case ID": h.get("case_id", ""),
            "Source": h.get("source", ""),
            "Risk Level": str(h.get("risk_level", "—")).upper(),
            "Next Action": h.get("next_action_type", "—"),
            "Model": h.get("model_used", ""),
        })
    st.dataframe(pd.DataFrame(hist_rows), hide_index=True)

    for i, h in enumerate(case_history):
        ts = h.get("run_timestamp", "")
        if hasattr(ts, "strftime"):
            ts = ts.strftime("%Y-%m-%d %H:%M")
        label = f"{ts}  —  {h.get('case_id', '')}  —  Risk: {str(h.get('risk_level', '—')).upper()}  ({h.get('source', '')})"
        with st.expander(label):
            st.markdown(f"**Status Assessment:** {h.get('status_assessment', '—')}")
            missing = h.get("missing_fields", [])
            if missing:
                st.warning(f"**Missing Fields:** {', '.join(missing)}")
            findings = h.get("policy_findings", [])
            if findings:
                for pf in findings:
                    st.info(pf)
            st.markdown(f"**Next Action:** {h.get('next_action_type', '—')} → {h.get('next_action_target', '—')}")
            st.markdown(f"**Reason:** {h.get('next_action_reason', '—')}")
