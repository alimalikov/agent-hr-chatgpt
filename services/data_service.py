"""
Data loading service — reads from Azure SQL if configured, otherwise CSV fallback.
"""

from __future__ import annotations

import json
import logging
from functools import lru_cache
from typing import Any, Dict, List

import pandas as pd

from config.settings import ONBOARDING_CSV, POLICY_JSON, USE_AZURE_SQL

logger = logging.getLogger(__name__)

# ── Onboarding cases ─────────────────────────────────────────────────────────

_DATE_COLS = [
    "request_created_at",
    "manager_approved_at",
    "security_approved_at",
    "provisioning_completed_at",
]


def _coerce_types(df: pd.DataFrame) -> pd.DataFrame:
    """Apply shared type coercion regardless of data source."""
    for col in _DATE_COLS:
        if col in df.columns:
            df[col] = pd.to_datetime(df[col], errors="coerce")
    if "sla_breached" in df.columns:
        df["sla_breached"] = df["sla_breached"].astype(bool)
    if "rework_count" in df.columns:
        df["rework_count"] = df["rework_count"].fillna(0).astype(int)
    if "missing_fields_count" in df.columns:
        df["missing_fields_count"] = df["missing_fields_count"].fillna(0).astype(int)
    return df


def _load_from_azure() -> pd.DataFrame:
    """Load onboarding cases from Azure SQL."""
    from services.db_service import get_azure_conn
    conn = get_azure_conn()
    cursor = conn.execute("SELECT * FROM onboarding_cases")
    columns = [col[0] for col in cursor.description]
    rows = cursor.fetchall()
    conn.close()
    df = pd.DataFrame.from_records(rows, columns=columns)
    return _coerce_types(df)


def _load_from_csv() -> pd.DataFrame:
    """Load onboarding cases from local CSV."""
    df = pd.read_csv(ONBOARDING_CSV, parse_dates=_DATE_COLS)
    return _coerce_types(df)


@lru_cache(maxsize=1)
def load_onboarding_cases() -> pd.DataFrame:
    """Load onboarding cases — Azure SQL first, CSV fallback."""
    if USE_AZURE_SQL:
        try:
            df = _load_from_azure()
            logger.info("Loaded %d cases from Azure SQL", len(df))
            return df
        except Exception as exc:
            logger.warning("Azure SQL read failed, falling back to CSV: %s", exc)
    return _load_from_csv()


def reload_onboarding_cases() -> pd.DataFrame:
    """Force-reload (clears cache)."""
    load_onboarding_cases.cache_clear()
    return load_onboarding_cases()


# ── Policy rules ─────────────────────────────────────────────────────────────

@lru_cache(maxsize=1)
def load_policy_rules() -> Dict[str, Any]:
    with open(POLICY_JSON, "r", encoding="utf-8") as fh:
        return json.load(fh)


# ── Helper: column validation ────────────────────────────────────────────────

REQUIRED_COLUMNS = [
    "case_id", "employee_type", "department", "country", "role_family",
    "requested_apps", "request_created_at", "manager_approved_at",
    "security_approved_at", "provisioning_completed_at", "sla_breached",
    "rework_count", "blocker_reason", "missing_fields_count",
    "access_risk_level", "final_status",
]


def validate_columns(df: pd.DataFrame) -> List[str]:
    """Return list of missing required columns."""
    return [c for c in REQUIRED_COLUMNS if c not in df.columns]
