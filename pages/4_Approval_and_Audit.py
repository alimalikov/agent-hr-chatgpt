"""
Page 4 — Approval & Audit: human-in-the-loop review queue and full audit trail.
Sends approve/reject decisions through n8n webhook when available;
falls back to local SQLite audit logging otherwise.
"""

import streamlit as st
import pandas as pd
from datetime import datetime

from services.audit_service import (
    get_all_entries,
    get_pending_entries,
    log_entry,
    update_status,
)
from services.n8n_client import call_approve_action, is_n8n_available
from services.approval_history import save_decision, load_decisions, get_decision_counts
from models.schemas import AuditEntry
from services.flow_logger import log_flow

st.set_page_config(page_title="Approval & Audit — Onboarding Copilot", layout="wide")
st.title("Approval & Audit")

# ── Session state init ───────────────────────────────────────────────────────
if "approval_result" not in st.session_state:
    st.session_state.approval_result = None

n8n_up = is_n8n_available()

# ═══════════════════════════════════════════════════════════════════════════════
# Tab layout
# ═══════════════════════════════════════════════════════════════════════════════
tab_pending, tab_history, tab_audit = st.tabs(
    ["Pending Actions", "Decision History", "Audit Log"]
)

# ── helper: send approval through n8n or local ──────────────────────────────
def _handle_decision(case_id: str, decision: str, comment: str,
                     suggested_action: dict, correlation_id: str,
                     model_used: str = "", risk_level: str = "",
                     draft_subject: str = "", draft_body: str = "") -> None:
    """Route an approve/reject decision through n8n, or log locally."""
    log_flow(step="Step 5", box="01-Dashboard", element="Approval & Audit (Pending)",
            action="DECISION_CLICK",
            details=f"Analyst clicked '{decision}' for case {case_id}",
            data_snapshot={"case_id": case_id, "decision": decision,
                           "action_type": suggested_action.get('action_type'),
                           "comment": comment, "n8n_available": n8n_up},
            arrow_to="02-n8n → Approve Action Workflow (or Fallback)")
    if n8n_up:
        try:
            log_flow(step="Step 5", box="02-n8n", element="Approve Action Workflow",
                    action="N8N_CALL", path="n8n",
                    details=f"POST /webhook/approve-action case={case_id}, decision={decision}",
                    arrow_to="02-n8n → execution result")
            result = call_approve_action(
                case_id=case_id,
                approver="demo_user",
                decision=decision,
                comment=comment,
                suggested_action=suggested_action,
                correlation_id=correlation_id,
            )
            st.session_state["approval_result"] = result
            log_flow(step="Step 5", box="02-n8n", element="Approve Action Workflow",
                    action="N8N_RESULT", path="n8n",
                    details=f"n8n approval result: status={result.get('status')}, decision={result.get('decision')}",
                    arrow_to="01-Dashboard → Approval & Audit")
            if decision == "approved":
                st.success(f"Case {case_id} — **approved** via n8n workflow.")
            else:
                st.warning(f"Case {case_id} — **rejected** via n8n workflow.")
            # Write to audit_log table as well (n8n path)
            log_entry(AuditEntry(
                action_type="approval" if decision == "approved" else "rejection",
                case_id=case_id,
                approver="demo_user",
                status=decision,
                model_used=model_used,
                correlation_id=correlation_id,
                details=f"{decision.title()} action: {suggested_action.get('action_type', '?')} (via n8n)",
                comment=comment,
            ))
            # Persist to approval_decisions table
            save_decision(
                case_id=case_id,
                decision=decision,
                approver="demo_user",
                comment=comment,
                action_type=suggested_action.get("action_type", ""),
                action_target=suggested_action.get("target_group", ""),
                action_reason=suggested_action.get("reason", ""),
                correlation_id=correlation_id,
                source="n8n",
                risk_level=risk_level,
                draft_subject=draft_subject,
                draft_body=draft_body,
            )
            return
        except Exception as exc:
            log_flow(step="Step 5", box="02-n8n", element="Approve Action Workflow",
                    action="N8N_FAIL", path="n8n",
                    details=f"n8n call failed: {exc}, falling back to local audit")
            st.warning(f"n8n call failed ({exc}), logging locally…")

    # Fallback: local audit log
    log_flow(step="Step 5", box="Fallback", element="audit_service.py",
            action="FALLBACK_DECISION", path="local_fallback",
            details=f"Logging {decision} for case {case_id} to local SQLite audit_log.db",
            arrow_to="04-Data → Audit Log DB")
    log_entry(AuditEntry(
        action_type="approval" if decision == "approved" else "rejection",
        case_id=case_id,
        approver="demo_user",
        status=decision,
        model_used=model_used,
        correlation_id=correlation_id,
        details=f"{decision.title()} action: {suggested_action.get('action_type', '?')}",
        comment=comment,
    ))
    log_flow(step="Step 5", box="04-Data", element="Audit Log DB",
            action="AUDIT_WRITE", path="local_fallback",
            details=f"Written: action={decision}, case={case_id}, approver=demo_user",
            data_snapshot={"correlation_id": correlation_id})
    if decision == "approved":
        st.success(f"Case {case_id} — action **approved** (local audit).")
    else:
        st.warning(f"Case {case_id} — action **rejected** (local audit).")

    # Persist to approval_decisions table in Azure SQL
    save_decision(
        case_id=case_id,
        decision=decision,
        approver="demo_user",
        comment=comment,
        action_type=suggested_action.get("action_type", ""),
        action_target=suggested_action.get("target_group", ""),
        action_reason=suggested_action.get("reason", ""),
        correlation_id=correlation_id,
        model_used=model_used,
        source="local",
        risk_level=risk_level,
        draft_subject=draft_subject,
        draft_body=draft_body,
    )


# ── Tab 1: Pending actions ────────────────────────────────────────────────────
with tab_pending:
    st.subheader("Pending Actions Queue")
    if n8n_up:
        st.caption("n8n connected — decisions will be routed through n8n")
    else:
        st.caption("n8n not reachable — decisions stored in local audit log")

    pending = get_pending_entries()

    # Also merge any in-session pending case analyses (from direct LLM path)
    session_actions = st.session_state.get("pending_actions", [])

    # Also check for n8n-sourced case analysis results
    n8n_case = st.session_state.get("case_analysis_result")
    has_n8n_pending = (n8n_case and isinstance(n8n_case, dict) and n8n_case.get("status") == "ok")

    if not pending and not session_actions and not has_n8n_pending:
        st.info("No pending actions. Analyze a case in **Case Explorer** to create one.")
    else:
        # ── n8n case analysis result (pending approval) ──────────────
        if has_n8n_pending:
            ai = n8n_case.get("ai_result", {})
            nba = ai.get("recommended_next_action", {})
            case_id = ai.get("case_id", "unknown")

            st.markdown("### AI-Recommended Action (via n8n)")
            with st.container():
                cols = st.columns([2, 2, 1, 1])
                cols[0].markdown(f"**Case:** {case_id}")
                cols[1].markdown(f"**Action:** {nba.get('action_type', '—')}")
                cols[2].markdown(f"**Risk:** {ai.get('risk_level', '—')}")
                conf = ai.get("confidence", 0)
                cols[3].markdown(f"**Conf:** {conf:.0%}" if isinstance(conf, (int, float)) else f"**Conf:** {conf}")

                st.markdown(f"*Reason:* {nba.get('reason', '—')}")

                dp = ai.get("draft_payload", {})
                if dp.get("subject"):
                    with st.expander("Draft payload"):
                        st.markdown(f"**Subject:** {dp['subject']}")
                        st.text(dp.get("body", ""))

                act_cols = st.columns([2, 2, 4])
                n8n_comment = act_cols[2].text_input(
                    "Comment", key="n8n_approval_comment", placeholder="Optional approval note"
                )

                if act_cols[0].button("Approve", key="n8n_approve", type="primary"):
                    _handle_decision(
                        case_id=case_id,
                        decision="approved",
                        comment=n8n_comment,
                        suggested_action=nba,
                        correlation_id=n8n_case.get("correlation_id", f"corr-{case_id}-approved"),
                        risk_level=ai.get("risk_level", ""),
                        draft_subject=dp.get("subject", ""),
                        draft_body=dp.get("body", ""),
                    )
                    st.session_state["case_analysis_result"] = None
                    st.rerun()

                if act_cols[1].button("Reject", key="n8n_reject"):
                    _handle_decision(
                        case_id=case_id,
                        decision="rejected",
                        comment=n8n_comment,
                        suggested_action=nba,
                        correlation_id=n8n_case.get("correlation_id", f"corr-{case_id}-rejected"),
                        risk_level=ai.get("risk_level", ""),
                        draft_subject=dp.get("subject", ""),
                        draft_body=dp.get("body", ""),
                    )
                    st.session_state["case_analysis_result"] = None
                    st.rerun()

                st.markdown("---")

        # ── Session-based pending case analyses (from direct LLM) ────
        if session_actions:
            st.markdown("### AI-Recommended Actions (this session)")
            for idx, ca in enumerate(session_actions):
                with st.container():
                    cols = st.columns([2, 2, 1, 1])
                    cols[0].markdown(f"**Case:** {ca.case_id}")
                    cols[1].markdown(f"**Action:** {ca.recommended_next_action.action_type}")
                    cols[2].markdown(f"**Risk:** {ca.risk_level}")
                    cols[3].markdown(f"**Conf:** {ca.confidence:.0%}")

                    st.markdown(f"*Reason:* {ca.recommended_next_action.reason}")

                    if ca.draft_payload.subject:
                        with st.expander("Draft payload"):
                            st.markdown(f"**Subject:** {ca.draft_payload.subject}")
                            st.text(ca.draft_payload.body)

                    act_cols = st.columns([2, 2, 4])
                    approve_key = f"approve_{ca.correlation_id}"
                    reject_key = f"reject_{ca.correlation_id}"
                    comment_key = f"comment_{ca.correlation_id}"

                    comment = act_cols[2].text_input(
                        "Comment", key=comment_key, placeholder="Optional approval note"
                    )

                    suggested = {
                        "action_type": ca.recommended_next_action.action_type,
                        "target_group": ca.recommended_next_action.target_group,
                        "reason": ca.recommended_next_action.reason,
                        "requires_human_approval": ca.recommended_next_action.requires_human_approval,
                    }

                    if act_cols[0].button("Approve", key=approve_key, type="primary"):
                        _handle_decision(
                            case_id=ca.case_id,
                            decision="approved",
                            comment=comment,
                            suggested_action=suggested,
                            correlation_id=ca.correlation_id,
                            model_used=ca.model_used,
                            risk_level=ca.risk_level,
                            draft_subject=ca.draft_payload.subject if ca.draft_payload else "",
                            draft_body=ca.draft_payload.body if ca.draft_payload else "",
                        )
                        st.session_state["pending_actions"] = [
                            a for a in st.session_state["pending_actions"]
                            if a.correlation_id != ca.correlation_id
                        ]
                        st.rerun()

                    if act_cols[1].button("Reject", key=reject_key):
                        _handle_decision(
                            case_id=ca.case_id,
                            decision="rejected",
                            comment=comment,
                            suggested_action=suggested,
                            correlation_id=ca.correlation_id,
                            model_used=ca.model_used,
                            risk_level=ca.risk_level,
                            draft_subject=ca.draft_payload.subject if ca.draft_payload else "",
                            draft_body=ca.draft_payload.body if ca.draft_payload else "",
                        )
                        st.session_state["pending_actions"] = [
                            a for a in st.session_state["pending_actions"]
                            if a.correlation_id != ca.correlation_id
                        ]
                        st.rerun()

                    st.markdown("---")

        # ── DB-level pending entries ─────────────────────────────────
        if pending:
            st.markdown("### Pending Audit Entries")
            for entry in pending:
                with st.container():
                    ecols = st.columns([2, 2, 2, 1])
                    ecols[0].markdown(f"**ID:** {entry.id[:8]}…")
                    ecols[1].markdown(f"**Type:** {entry.action_type}")
                    ecols[2].markdown(f"**Case:** {entry.case_id or '—'}")
                    ecols[3].markdown(f"**Status:** {entry.status}")

                    e_act = st.columns([2, 2, 4])
                    e_comment = e_act[2].text_input("Comment", key=f"ec_{entry.id}")

                    if e_act[0].button("Approve", key=f"ea_{entry.id}", type="primary"):
                        update_status(entry.id, "approved", approver="demo_user", comment=e_comment)
                        st.success(f"Entry {entry.id[:8]}… approved.")
                        st.rerun()

                    if e_act[1].button("Reject", key=f"er_{entry.id}"):
                        update_status(entry.id, "rejected", approver="demo_user", comment=e_comment)
                        st.warning(f"Entry {entry.id[:8]}… rejected.")
                        st.rerun()

                    st.markdown("---")

# ── Show last n8n approval result ────────────────────────────────────────────
approval_res = st.session_state.get("approval_result")
if approval_res and isinstance(approval_res, dict) and approval_res.get("status") == "ok":
    with tab_pending:
        st.subheader("Last n8n Approval Result")
        st.write("**Workflow:**", approval_res.get("workflow", "—"))
        st.write("**Decision:**", approval_res.get("decision", "—"))
        st.write("**Execution Status:**", approval_res.get("execution_status", "—"))
        st.write("**Execution Message:**", approval_res.get("execution_message", "—"))
        st.write("**Completed At:**", approval_res.get("completed_at", "—"))


# ── Tab 2: Decision History (Azure SQL) ──────────────────────────────────────
with tab_history:
    st.subheader("Decision History")
    st.caption("All approval and rejection decisions persisted in Azure SQL.")

    # Filter controls
    filter_col1, filter_col2 = st.columns([1, 3])
    with filter_col1:
        decision_filter = st.selectbox(
            "Filter by decision",
            options=["All", "Approved", "Rejected"],
            key="decision_filter",
        )

    status_arg = None
    if decision_filter == "Approved":
        status_arg = "approved"
    elif decision_filter == "Rejected":
        status_arg = "rejected"

    # Counts
    counts = get_decision_counts()
    c1, c2, c3 = st.columns(3)
    c1.metric("Total Decisions", counts["total"])
    c2.metric("Approved", counts["approved"])
    c3.metric("Rejected", counts["rejected"])

    decisions = load_decisions(status_filter=status_arg, limit=50)

    if not decisions:
        st.info("No decisions recorded yet. Approve or reject a pending action to see history here.")
    else:
        # Summary table
        tbl_rows = []
        for d in decisions:
            ts = d.get("decided_at", "")
            if hasattr(ts, "strftime"):
                ts = ts.strftime("%Y-%m-%d %H:%M")
            tbl_rows.append({
                "Date": ts,
                "Case ID": d.get("case_id", ""),
                "Decision": str(d.get("decision", "")).title(),
                "Action": d.get("action_type", "—"),
                "Risk": str(d.get("risk_level", "—")).upper(),
                "Comment": d.get("comment", "") or "—",
                "Source": d.get("source", ""),
            })
        st.dataframe(pd.DataFrame(tbl_rows), hide_index=True)

        # Expandable detail per decision
        for d in decisions:
            ts = d.get("decided_at", "")
            if hasattr(ts, "strftime"):
                ts = ts.strftime("%Y-%m-%d %H:%M")
            decision_label = str(d.get("decision", "")).title()
            label = f"{ts}  —  {d.get('case_id', '')}  —  {decision_label}  ({d.get('source', '')})"
            with st.expander(label):
                # Decision info card
                st.markdown(
                    f"<div style='background:#1e1e2e;border-left:4px solid "
                    f"{'#50c878' if d.get('decision') == 'approved' else '#ff6b6b'};"
                    f"padding:12px 16px;border-radius:6px;margin:4px 0'>"
                    f"<span style='font-weight:600;font-size:0.95rem'>{decision_label}</span>"
                    f"<span style='color:#888;margin-left:16px'>by {d.get('approver', '—')}</span></div>",
                    unsafe_allow_html=True,
                )
                if d.get("comment"):
                    st.markdown(f"**Comment:** {d['comment']}")

                d1, d2 = st.columns(2)
                with d1:
                    st.markdown(f"<span style='color:#888;font-size:0.8rem'>Action Type</span><br><b>{d.get('action_type', '—')}</b>", unsafe_allow_html=True)
                    st.markdown(f"<span style='color:#888;font-size:0.8rem'>Target</span><br><b>{d.get('action_target', '—')}</b>", unsafe_allow_html=True)
                with d2:
                    st.markdown(f"<span style='color:#888;font-size:0.8rem'>Risk Level</span><br><b>{str(d.get('risk_level', '—')).upper()}</b>", unsafe_allow_html=True)
                    st.markdown(f"<span style='color:#888;font-size:0.8rem'>Model</span><br><b>{d.get('model_used', '—')}</b>", unsafe_allow_html=True)

                if d.get("action_reason"):
                    st.markdown(
                        f"<div style='background:#1a1a2a;padding:10px 14px;border-radius:4px;margin:8px 0'>"
                        f"<span style='color:#888;font-size:0.8rem'>Reason</span><br>"
                        f"<span style='font-size:0.9rem'>{d['action_reason']}</span></div>",
                        unsafe_allow_html=True,
                    )

                if d.get("draft_subject"):
                    st.markdown("---")
                    st.markdown(f"**Draft Subject:** {d['draft_subject']}")
                    if d.get("draft_body"):
                        st.text(d["draft_body"])


# ── Tab 3: Full audit log ───────────────────────────────────────────────────
with tab_audit:
    st.subheader("Full Audit Trail")

    all_entries = get_all_entries()
    if not all_entries:
        st.info("No audit entries yet. Run an analysis or approve/reject an action.")
    else:
        audit_data = []
        for e in all_entries:
            audit_data.append({
                "Timestamp": e.timestamp,
                "Action Type": e.action_type,
                "Case ID": e.case_id or "—",
                "Approver": e.approver or "—",
                "Status": e.status,
                "Model": e.model_used or "—",
                "Correlation ID": e.correlation_id[:12] + "…" if e.correlation_id else "—",
                "Details": e.details or "—",
                "Comment": e.comment or "—",
            })

        audit_df = pd.DataFrame(audit_data)
        st.dataframe(audit_df, hide_index=True)

        # Status summary
        st.markdown("**Status Summary**")
        summary = audit_df["Status"].value_counts()
        st.bar_chart(summary)
