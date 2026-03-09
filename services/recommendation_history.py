"""
Persist and retrieve AI recommendation runs in Azure SQL.
Falls back silently if Azure SQL is unavailable.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime

from services.db_service import get_azure_conn
from config.settings import USE_AZURE_SQL

logger = logging.getLogger(__name__)

# ── DDL ──────────────────────────────────────────────────────────────────────
_CREATE_TABLE = """
IF NOT EXISTS (
    SELECT * FROM sys.tables WHERE name = 'ai_recommendations'
)
CREATE TABLE ai_recommendations (
    id              INT IDENTITY(1,1) PRIMARY KEY,
    run_timestamp   DATETIME2       NOT NULL DEFAULT SYSUTCDATETIME(),
    source          NVARCHAR(20)    NOT NULL,          -- 'n8n' or 'llm'
    model_used      NVARCHAR(120)   NULL,
    correlation_id  NVARCHAR(50)    NULL,
    case_count      INT             NULL,
    summary         NVARCHAR(MAX)   NULL,
    recommendations NVARCHAR(MAX)   NULL,              -- JSON array
    latency_ms      INT             NULL
);
"""


def _ensure_table() -> None:
    """Create the ai_recommendations table if it doesn't exist."""
    conn = get_azure_conn()
    try:
        conn.execute(_CREATE_TABLE)
        conn.commit()
    finally:
        conn.close()


# ── Save ─────────────────────────────────────────────────────────────────────

def save_n8n_result(result: dict, case_count: int = 0) -> bool:
    """Persist an n8n-sourced analysis result. Returns True on success."""
    if not USE_AZURE_SQL:
        return False
    try:
        _ensure_table()
        ai = result.get("ai_result", result)
        recs_json = json.dumps(ai.get("recommendations", []), default=str)
        conn = get_azure_conn()
        try:
            conn.execute(
                """
                INSERT INTO ai_recommendations
                    (source, model_used, correlation_id, case_count, summary, recommendations)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                "n8n",
                result.get("model_used", ""),
                result.get("correlation_id", ""),
                case_count,
                ai.get("summary", ""),
                recs_json,
            )
            conn.commit()
        finally:
            conn.close()
        return True
    except Exception as exc:
        logger.warning("Failed to save n8n recommendation: %s", exc)
        return False


def save_local_result(result, case_count: int = 0) -> bool:
    """Persist a local-LLM ProcessAnalysisResult. Returns True on success."""
    if not USE_AZURE_SQL:
        return False
    try:
        _ensure_table()
        recs = [
            {
                "title": r.title,
                "problem": r.problem,
                "reasoning": r.reasoning,
                "expected_impact": r.expected_impact,
                "requires_human_review": r.requires_human_review,
            }
            for r in result.recommendations
        ]
        recs_json = json.dumps(recs, default=str)
        conn = get_azure_conn()
        try:
            conn.execute(
                """
                INSERT INTO ai_recommendations
                    (source, model_used, correlation_id, case_count, summary, recommendations, latency_ms)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                "llm",
                result.model_used,
                result.correlation_id,
                case_count,
                result.summary,
                recs_json,
                result.latency_ms,
            )
            conn.commit()
        finally:
            conn.close()
        return True
    except Exception as exc:
        logger.warning("Failed to save local recommendation: %s", exc)
        return False


# ── Load history ─────────────────────────────────────────────────────────────

def load_history(limit: int = 20) -> list[dict]:
    """Return the most recent recommendation runs (newest first)."""
    if not USE_AZURE_SQL:
        return []
    try:
        _ensure_table()
        conn = get_azure_conn()
        try:
            cursor = conn.execute(
                f"""
                SELECT TOP {limit}
                    id, run_timestamp, source, model_used, correlation_id,
                    case_count, summary, recommendations, latency_ms
                FROM ai_recommendations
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
            # Parse recommendations JSON
            try:
                d["recommendations"] = json.loads(d["recommendations"] or "[]")
            except (json.JSONDecodeError, TypeError):
                d["recommendations"] = []
            results.append(d)
        return results
    except Exception as exc:
        logger.warning("Failed to load recommendation history: %s", exc)
        return []
