"""
Page 5 — Data Entry: submit new onboarding cases to Azure SQL.
"""

import streamlit as st
import pyodbc
from datetime import datetime, date

from config.settings import USE_AZURE_SQL
from services.db_service import get_azure_conn
from services.data_service import load_onboarding_cases, reload_onboarding_cases
from services.flow_logger import log_flow

st.set_page_config(page_title="Data Entry — Onboarding Copilot", layout="wide")
st.title("Data Entry")

if not USE_AZURE_SQL:
    st.error("Azure SQL is not configured. Set `AZURE_SQL_CONNECTION_STRING` in `.env`.")
    st.stop()

# ── Reference data ───────────────────────────────────────────────────────────

EMPLOYEE_TYPES = ["FTE", "Contractor", "Intern"]
DEPARTMENTS = [
    "Engineering", "Finance", "HR", "Sales", "Legal",
    "Marketing", "Operations", "Security", "Data", "Product",
]
COUNTRIES = ["US", "UK", "Germany", "India"]
ROLE_FAMILIES = [
    "Software Engineer", "Data Engineer", "Data Scientist", "QA Engineer",
    "DevOps Engineer", "Cloud Architect", "Platform Engineer", "Security Engineer",
    "ML Engineer", "Backend Developer", "Frontend Developer", "Mobile Developer",
    "Site Reliability Eng", "Test Automation Eng", "Product Manager", "Staff Engineer",
    "Financial Analyst", "FP&A Manager", "Accounts Payable", "Treasury Analyst",
    "External Auditor", "HR Business Partner", "Recruiter", "L&D Specialist",
    "Payroll Specialist", "Account Executive", "Sales Operations", "Sales Engineer",
    "Pre-Sales Consultant", "Legal Counsel", "Compliance Officer", "IP Counsel",
    "Marketing Analyst", "Content Strategist", "Event Coordinator",
    "Data Analyst", "Supply Chain Analyst", "Facilities Manager", "Logistics Coordinator",
]
RISK_LEVELS = ["low", "medium", "high", "critical"]
STATUSES = ["pending", "completed", "rejected"]
BLOCKER_REASONS = [
    "", "Manager approval delayed", "Security review pending",
    "Missing cost center", "Role mismatch", "Policy exception needed",
]

# ── Generate next case_id ────────────────────────────────────────────────────

@st.cache_data(ttl=30)
def _next_case_id() -> str:
    try:
        conn = get_azure_conn()
        cursor = conn.execute("SELECT MAX(case_id) FROM onboarding_cases")
        row = cursor.fetchone()
        conn.close()
        if row and row[0]:
            num = int(row[0].replace("OB-", "")) + 1
        else:
            num = 1001
    except Exception:
        num = 9001
    return f"OB-{num}"


# ── Form ─────────────────────────────────────────────────────────────────────

st.markdown("Submit a new onboarding access request.")

with st.form("new_case_form", clear_on_submit=True):
    case_id = _next_case_id()
    st.caption(f"Case ID: **{case_id}**")

    col1, col2, col3 = st.columns(3)

    with col1:
        employee_type = st.selectbox("Employee Type", EMPLOYEE_TYPES)
        department = st.selectbox("Department", DEPARTMENTS)
        country = st.selectbox("Country", COUNTRIES)
        role_family = st.selectbox("Role Family", ROLE_FAMILIES)

    with col2:
        requested_apps = st.text_input(
            "Requested Apps",
            placeholder="e.g. Azure DevOps, GitHub, Jira",
        )
        access_risk_level = st.selectbox("Access Risk Level", RISK_LEVELS)
        blocker_reason = st.selectbox("Blocker Reason (if any)", BLOCKER_REASONS)
        missing_fields_count = st.number_input("Missing Fields Count", min_value=0, max_value=20, value=0)

    with col3:
        request_date = st.date_input("Request Created", value=date.today())
        manager_approved = st.date_input("Manager Approved", value=None)
        security_approved = st.date_input("Security Approved", value=None)
        provisioning_completed = st.date_input("Provisioning Completed", value=None)

    col_a, col_b = st.columns(2)
    with col_a:
        sla_breached = st.checkbox("SLA Breached")
        rework_count = st.number_input("Rework Count", min_value=0, max_value=20, value=0)
    with col_b:
        final_status = st.selectbox("Final Status", STATUSES)

    submitted = st.form_submit_button("Submit Case", type="primary")

# ── Insert ───────────────────────────────────────────────────────────────────

if submitted:
    if not requested_apps.strip():
        st.error("Requested Apps is required.")
    else:
        def _to_dt(d):
            return datetime.combine(d, datetime.min.time()) if d else None

        try:
            conn = get_azure_conn()
            conn.execute(
                """INSERT INTO onboarding_cases
                   (case_id, employee_type, department, country, role_family,
                    requested_apps, request_created_at, manager_approved_at,
                    security_approved_at, provisioning_completed_at, sla_breached,
                    rework_count, blocker_reason, missing_fields_count,
                    access_risk_level, final_status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                case_id,
                employee_type,
                department,
                country,
                role_family,
                requested_apps.strip(),
                _to_dt(request_date),
                _to_dt(manager_approved),
                _to_dt(security_approved),
                _to_dt(provisioning_completed),
                sla_breached,
                rework_count,
                blocker_reason or None,
                missing_fields_count,
                access_risk_level,
                final_status,
            )
            conn.commit()
            conn.close()

            # Clear the data cache so the new row shows up immediately
            reload_onboarding_cases()
            _next_case_id.clear()

            log_flow(
                step="data-entry", box="05-DataEntry", element="5_Data_Entry.py",
                action="INSERT_CASE",
                details=f"New onboarding case {case_id} submitted via Data Entry page",
                data_snapshot={"case_id": case_id, "department": department,
                               "role_family": role_family, "status": final_status},
            )

            st.success(f"Case **{case_id}** submitted successfully.")

        except Exception as exc:
            st.error(f"Insert failed: {exc}")

# ── Recent entries ───────────────────────────────────────────────────────────

st.markdown("---")
st.subheader("Recent Cases")

try:
    conn = get_azure_conn()
    import pandas as pd
    cursor = conn.execute(
        "SELECT TOP 10 case_id, employee_type, department, role_family, "
        "access_risk_level, final_status, request_created_at "
        "FROM onboarding_cases ORDER BY request_created_at DESC"
    )
    columns = [col[0] for col in cursor.description]
    rows = cursor.fetchall()
    conn.close()
    recent = pd.DataFrame.from_records(rows, columns=columns)
    if recent.empty:
        st.info("No cases in the database yet.")
    else:
        st.dataframe(recent, width="stretch", hide_index=True)
except Exception as exc:
    st.warning(f"Could not load recent cases: {exc}")
