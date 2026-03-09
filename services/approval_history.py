"""
Persist and retrieve approval/rejection decisions with full context in Azure SQL.
Stores the draft payload, suggested action details, risk level, and reviewer comments.
Falls back silently if Azure SQL is unavailable.
"""

from __future__ import annotations

import json
import logging

from services.db_service import get_azure_conn
from config.settings import USE_AZURE_SQL

logger = logging.getLogger(__name__)

# ── DDL ──────────────────────────────────────────────────────────────────────
_CREATE_TABLE = """
IF NOT EXISTS (
    SELECT * FROM sys.tables WHERE name = 'approval_decisions'
)
CREATE TABLE approval_decisions (
    id                  INT IDENTITY(1,1) PRIMARY KEY,
    decided_at          DATETIME2       NOT NULL DEFAULT SYSUTCDATETIME(),
    case_id             NVARCHAR(30)    NOT NULL,
    decision            NVARCHAR(20)    NOT NULL,       -- 'approved' or 'rejected'
    approver            NVARCHAR(120)   NOT NULL DEFAULT 'demo_user',
    comment             NVARCHAR(MAX)   NULL,
    risk_level          NVARCHAR(20)    NULL,
    action_type         NVARCHAR(60)    NULL,
    action_target       NVARCHAR(120)   NULL,
    action_reason       NVARCHAR(MAX)   NULL,
    draft_subject       NVARCHAR(500)   NULL,
    draft_body          NVARCHAR(MAX)   NULL,
    correlation_id      NVARCHAR(50)    NULL,
    model_used          NVARCHAR(120)   NULL,
    source              NVARCHAR(20)    NULL            -- 'n8n' or 'llm'
);
"""


def _ensure_table() -> None:
    conn = get_azure_conn()
    try:
        conn.execute(_CREATE_TABLE)
        conn.commit()
    finally:
        conn.close()


# ── Save ─────────────────────────────────────────────────────────────────────

def save_decision(
    case_id: str,
    decision: str,
    approver: str = "demo_user",
    comment: str = "",
    risk_level: str = "",
    action_type: str = "",
    action_target: str = "",
    action_reason: str = "",
    draft_subject: str = "",
    draft_body: str = "",
    correlation_id: str = "",
    model_used: str = "",
    source: str = "",
) -> bool:
    """Persist an approval/rejection decision. Returns True on success."""
    if not USE_AZURE_SQL:
        return False
    try:
        _ensure_table()
        conn = get_azure_conn()
        try:
            conn.execute(
                """
                INSERT INTO approval_decisions
                    (case_id, decision, approver, comment, risk_level,
                     action_type, action_target, action_reason,
                     draft_subject, draft_body, correlation_id, model_used, source)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                case_id, decision, approver, comment, risk_level,
                action_type, action_target, action_reason,
                draft_subject, draft_body, correlation_id, model_used, source,
            )
            conn.commit()
        finally:
            conn.close()
        return True
    except Exception as exc:
        logger.warning("Failed to save approval decision: %s", exc)
        return False


# ── Load history ─────────────────────────────────────────────────────────────

def load_decisions(
    status_filter: str | None = None,
    limit: int = 50,
) -> list[dict]:
    """Return recent decisions (newest first). Optional filter: 'approved' or 'rejected'."""
    if not USE_AZURE_SQL:
        return []
    try:
        _ensure_table()
        conn = get_azure_conn()
        try:
            if status_filter:
                cursor = conn.execute(
                    f"""
                    SELECT TOP {limit}
                        id, decided_at, case_id, decision, approver, comment,
                        risk_level, action_type, action_target, action_reason,
                        draft_subject, draft_body, correlation_id, model_used, source
                    FROM approval_decisions
                    WHERE decision = ?
                    ORDER BY decided_at DESC
                    """,
                    status_filter,
                )
            else:
                cursor = conn.execute(
                    f"""
                    SELECT TOP {limit}
                        id, decided_at, case_id, decision, approver, comment,
                        risk_level, action_type, action_target, action_reason,
                        draft_subject, draft_body, correlation_id, model_used, source
                    FROM approval_decisions
                    ORDER BY decided_at DESC
                    """
                )
            cols = [desc[0] for desc in cursor.description]
            rows = cursor.fetchall()
        finally:
            conn.close()
        return [dict(zip(cols, row)) for row in rows]
    except Exception as exc:
        logger.warning("Failed to load approval decisions: %s", exc)
        return []


def get_decision_counts() -> dict:
    """Return counts: {'approved': N, 'rejected': N, 'total': N}."""
    if not USE_AZURE_SQL:
        return {"approved": 0, "rejected": 0, "total": 0}
    try:
        _ensure_table()
        conn = get_azure_conn()
        try:
            cursor = conn.execute(
                "SELECT decision, COUNT(*) FROM approval_decisions GROUP BY decision"
            )
            rows = cursor.fetchall()
        finally:
            conn.close()
        counts = {r[0]: r[1] for r in rows}
        approved = counts.get("approved", 0)
        rejected = counts.get("rejected", 0)
        return {"approved": approved, "rejected": rejected, "total": approved + rejected}
    except Exception as exc:
        logger.warning("Failed to get decision counts: %s", exc)
        return {"approved": 0, "rejected": 0, "total": 0}
