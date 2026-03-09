"""
Deterministic metrics computation — no LLM involved.
All factual numbers are computed here; the LLM only interprets them.
"""

from __future__ import annotations

from typing import Any, Dict

import pandas as pd


def compute_kpis(df: pd.DataFrame) -> Dict[str, Any]:
    """Return top-level KPI dictionary from the onboarding dataset."""
    total = len(df)
    if total == 0:
        return {
            "total_cases": 0,
            "avg_cycle_time_hours": 0,
            "sla_breach_rate": 0.0,
            "rework_rate": 0.0,
            "high_risk_count": 0,
            "completed_count": 0,
            "pending_count": 0,
        }

    # Cycle time: request_created_at → provisioning_completed_at (hours)
    completed = df.dropna(subset=["provisioning_completed_at"])
    if len(completed) > 0:
        cycle = (
            completed["provisioning_completed_at"] - completed["request_created_at"]
        ).dt.total_seconds() / 3600
        avg_cycle = round(cycle.mean(), 1)
    else:
        avg_cycle = None

    sla_breach_rate = round(df["sla_breached"].sum() / total * 100, 1)
    rework_rate = round((df["rework_count"] > 0).sum() / total * 100, 1)
    high_risk = (df["access_risk_level"].str.lower().isin(["high", "critical"])).sum()

    return {
        "total_cases": total,
        "avg_cycle_time_hours": avg_cycle,
        "sla_breach_rate": sla_breach_rate,
        "rework_rate": rework_rate,
        "high_risk_count": int(high_risk),
        "completed_count": int((df["final_status"].str.lower() == "completed").sum()),
        "pending_count": int((df["final_status"].str.lower() != "completed").sum()),
    }


def compute_blocker_distribution(df: pd.DataFrame) -> pd.DataFrame:
    """Frequency of each blocker_reason (excludes blanks)."""
    blockers = df[df["blocker_reason"].notna() & (df["blocker_reason"] != "")]
    if blockers.empty:
        return pd.DataFrame(columns=["blocker_reason", "count"])
    return (
        blockers.groupby("blocker_reason")
        .size()
        .reset_index(name="count")
        .sort_values("count", ascending=False)
    )


def compute_approval_delays(df: pd.DataFrame) -> Dict[str, float | None]:
    """Median hours for manager-approval and security-approval legs."""
    mgr = df.dropna(subset=["manager_approved_at"])
    sec = df.dropna(subset=["security_approved_at"])

    mgr_delay = None
    if len(mgr) > 0:
        mgr_delay = round(
            (
                (mgr["manager_approved_at"] - mgr["request_created_at"])
                .dt.total_seconds()
                / 3600
            ).median(),
            1,
        )

    sec_delay = None
    if len(sec) > 0:
        sec_delay = round(
            (
                (sec["security_approved_at"] - sec["manager_approved_at"])
                .dt.total_seconds()
                / 3600
            ).median(),
            1,
        )

    return {"manager_approval_median_hours": mgr_delay, "security_approval_median_hours": sec_delay}


def compute_department_breakdown(df: pd.DataFrame) -> pd.DataFrame:
    """Cases per department with SLA breach %."""
    if df.empty:
        return pd.DataFrame(columns=["department", "cases", "sla_breach_pct"])
    grp = df.groupby("department").agg(
        cases=("case_id", "count"),
        breaches=("sla_breached", "sum"),
    ).reset_index()
    grp["sla_breach_pct"] = round(grp["breaches"] / grp["cases"] * 100, 1)
    return grp.drop(columns=["breaches"]).sort_values("cases", ascending=False)


def build_metrics_summary_for_llm(df: pd.DataFrame) -> str:
    """
    Build a compact text summary of deterministic metrics to send to the LLM
    as grounding context.  The LLM must not invent these numbers.
    """
    kpis = compute_kpis(df)
    blockers = compute_blocker_distribution(df)
    delays = compute_approval_delays(df)
    dept = compute_department_breakdown(df)

    lines = [
        "=== Onboarding Process Metrics (deterministic) ===",
        f"Total cases: {kpis['total_cases']}",
        f"Completed: {kpis['completed_count']}  |  Pending: {kpis['pending_count']}",
        f"Avg cycle time: {kpis['avg_cycle_time_hours']} hours",
        f"SLA breach rate: {kpis['sla_breach_rate']}%",
        f"Rework rate: {kpis['rework_rate']}%",
        f"High / critical risk cases: {kpis['high_risk_count']}",
        "",
        f"Manager approval median: {delays['manager_approval_median_hours']} hours",
        f"Security approval median: {delays['security_approval_median_hours']} hours",
        "",
        "Top blocker reasons:",
    ]
    for _, row in blockers.head(10).iterrows():
        lines.append(f"  - {row['blocker_reason']}: {row['count']} cases")

    lines.append("")
    lines.append("Department breakdown (cases / SLA breach %):")
    for _, row in dept.head(10).iterrows():
        lines.append(f"  - {row['department']}: {row['cases']} cases, {row['sla_breach_pct']}% SLA breach")

    return "\n".join(lines)
