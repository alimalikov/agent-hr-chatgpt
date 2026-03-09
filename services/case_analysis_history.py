"""
Persist and retrieve individual case analysis runs in Azure SQL.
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
    SELECT * FROM sys.tables WHERE name = 'case_analysis_history'
)
CREATE TABLE case_analysis_history (
    id                  INT IDENTITY(1,1) PRIMARY KEY,
    run_timestamp       DATETIME2       NOT NULL DEFAULT SYSUTCDATETIME(),
    source              NVARCHAR(20)    NOT NULL,       -- 'n8n' or 'llm'
    case_id             NVARCHAR(30)    NOT NULL,
    model_used          NVARCHAR(120)   NULL,
    correlation_id      NVARCHAR(50)    NULL,
    risk_level          NVARCHAR(20)    NULL,
    status_assessment   NVARCHAR(MAX)   NULL,
    missing_fields      NVARCHAR(MAX)   NULL,           -- JSON array
    policy_findings     NVARCHAR(MAX)   NULL,           -- JSON array
    next_action_type    NVARCHAR(60)    NULL,
    next_action_target  NVARCHAR(120)   NULL,
    next_action_reason  NVARCHAR(MAX)   NULL,
    draft_subject       NVARCHAR(500)   NULL,
    draft_body          NVARCHAR(MAX)   NULL,
    confidence          FLOAT           NULL,
    latency_ms          INT             NULL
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

def save_n8n_case_result(result: dict) -> bool:
    """Persist an n8n-sourced case analysis. Returns True on success."""
    if not USE_AZURE_SQL:
        return False
    try:
        _ensure_table()
        ai = result.get("ai_result", result)
        nba = ai.get("recommended_next_action", {})
        dp = ai.get("draft_payload", {})
        conn = get_azure_conn()
        try:
            conn.execute(
                """
                INSERT INTO case_analysis_history
                    (source, case_id, model_used, correlation_id, risk_level,
                     status_assessment, missing_fields, policy_findings,
                     next_action_type, next_action_target, next_action_reason,
                     draft_subject, draft_body, confidence)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                "n8n",
                ai.get("case_id", ""),
                result.get("model_used", ""),
                result.get("correlation_id", ""),
                ai.get("risk_level", ""),
                ai.get("status_assessment", ""),
                json.dumps(ai.get("missing_fields", []), default=str),
                json.dumps(ai.get("policy_findings", []), default=str),
                nba.get("action_type", ""),
                nba.get("target_group", ""),
                nba.get("reason", ""),
                dp.get("subject", ""),
                dp.get("body", ""),
                ai.get("confidence"),
            )
            conn.commit()
        finally:
            conn.close()
        return True
    except Exception as exc:
        logger.warning("Failed to save n8n case analysis: %s", exc)
        return False


def save_local_case_result(result) -> bool:
    """Persist a local-LLM CaseAnalysisResult. Returns True on success."""
    if not USE_AZURE_SQL:
        return False
    try:
        _ensure_table()
        nba = result.recommended_next_action
        dp = result.draft_payload
        conn = get_azure_conn()
        try:
            conn.execute(
                """
                INSERT INTO case_analysis_history
                    (source, case_id, model_used, correlation_id, risk_level,
                     status_assessment, missing_fields, policy_findings,
                     next_action_type, next_action_target, next_action_reason,
                     draft_subject, draft_body, confidence, latency_ms)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                "llm",
                result.case_id,
                result.model_used,
                result.correlation_id,
                result.risk_level,
                result.status_assessment,
                json.dumps(result.missing_fields, default=str),
                json.dumps(result.policy_findings, default=str),
                nba.action_type,
                nba.target_group,
                nba.reason,
                dp.subject,
                dp.body,
                result.confidence,
                result.latency_ms,
            )
            conn.commit()
        finally:
            conn.close()
        return True
    except Exception as exc:
        logger.warning("Failed to save local case analysis: %s", exc)
        return False


# ── Load history ─────────────────────────────────────────────────────────────

def load_case_history(case_id: str | None = None, limit: int = 20) -> list[dict]:
    """Return the most recent case analysis runs (newest first).
    Optionally filter by case_id.
    """
    if not USE_AZURE_SQL:
        return []
    try:
        _ensure_table()
        conn = get_azure_conn()
        try:
            if case_id:
                cursor = conn.execute(
                    f"""
                    SELECT TOP {limit}
                        id, run_timestamp, source, case_id, model_used, correlation_id,
                        risk_level, status_assessment, missing_fields, policy_findings,
                        next_action_type, next_action_target, next_action_reason,
                        draft_subject, draft_body, confidence, latency_ms
                    FROM case_analysis_history
                    WHERE case_id = ?
                    ORDER BY run_timestamp DESC
                    """,
                    case_id,
                )
            else:
                cursor = conn.execute(
                    f"""
                    SELECT TOP {limit}
                        id, run_timestamp, source, case_id, model_used, correlation_id,
                        risk_level, status_assessment, missing_fields, policy_findings,
                        next_action_type, next_action_target, next_action_reason,
                        draft_subject, draft_body, confidence, latency_ms
                    FROM case_analysis_history
                    ORDER BY run_timestamp DESC
                    """
                )
            cols = [desc[0] for desc in cursor.description]
            rows = cursor.fetchall()
        finally:
            conn.close()

        results = []
        for row in rows:
            d = dict(zip(cols, row))
            for json_col in ("missing_fields", "policy_findings"):
                try:
                    d[json_col] = json.loads(d[json_col] or "[]")
                except (json.JSONDecodeError, TypeError):
                    d[json_col] = []
            results.append(d)
        return results
    except Exception as exc:
        logger.warning("Failed to load case analysis history: %s", exc)
        return []
