"""
Audit service — persists approval / rejection decisions.
Uses Azure SQL if configured, otherwise falls back to local SQLite.
"""

from __future__ import annotations

import sqlite3
import logging
from typing import List, Optional

from config.settings import AUDIT_DB, USE_AZURE_SQL
from models.schemas import AuditEntry
from services.flow_logger import log_flow

logger = logging.getLogger(__name__)

# ── Schema (compatible with both SQLite and Azure SQL) ───────────────────────

_SQLITE_DDL = """\
CREATE TABLE IF NOT EXISTS audit_log (
    id TEXT PRIMARY KEY,
    timestamp TEXT NOT NULL,
    action_type TEXT NOT NULL,
    case_id TEXT,
    approver TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    model_used TEXT,
    correlation_id TEXT,
    details TEXT,
    comment TEXT
);
"""

_AZURE_DDL = """\
IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'audit_log')
CREATE TABLE audit_log (
    id NVARCHAR(64) PRIMARY KEY,
    timestamp NVARCHAR(64) NOT NULL,
    action_type NVARCHAR(64) NOT NULL,
    case_id NVARCHAR(32),
    approver NVARCHAR(128),
    status NVARCHAR(32) NOT NULL DEFAULT 'pending',
    model_used NVARCHAR(128),
    correlation_id NVARCHAR(64),
    details NVARCHAR(MAX),
    comment NVARCHAR(MAX)
);
"""


def _get_conn():
    """Return a DB connection — Azure SQL if configured, else SQLite."""
    if USE_AZURE_SQL:
        from services.db_service import get_azure_conn
        conn = get_azure_conn()
        conn.execute(_AZURE_DDL)
        conn.commit()
        return conn
    else:
        AUDIT_DB.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(AUDIT_DB))
        conn.execute(_SQLITE_DDL)
        conn.commit()
        return conn


def _param_marker() -> str:
    """Return the correct SQL parameter marker for the active backend."""
    return "?" if not USE_AZURE_SQL else "?"


# ── Write ────────────────────────────────────────────────────────────────────

def log_entry(entry: AuditEntry) -> None:
    """Insert one audit entry."""
    conn = _get_conn()
    if USE_AZURE_SQL:
        conn.execute(
            """MERGE audit_log AS target
               USING (SELECT ? AS id) AS source ON target.id = source.id
               WHEN MATCHED THEN UPDATE SET
                   timestamp=?, action_type=?, case_id=?, approver=?, status=?,
                   model_used=?, correlation_id=?, details=?, comment=?
               WHEN NOT MATCHED THEN INSERT
                   (id, timestamp, action_type, case_id, approver, status,
                    model_used, correlation_id, details, comment)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);""",
            (
                entry.id,
                entry.timestamp, entry.action_type, entry.case_id, entry.approver,
                entry.status, entry.model_used, entry.correlation_id, entry.details, entry.comment,
                entry.id, entry.timestamp, entry.action_type, entry.case_id, entry.approver,
                entry.status, entry.model_used, entry.correlation_id, entry.details, entry.comment,
            ),
        )
    else:
        conn.execute(
            """INSERT OR REPLACE INTO audit_log
               (id, timestamp, action_type, case_id, approver, status,
                model_used, correlation_id, details, comment)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                entry.id, entry.timestamp, entry.action_type, entry.case_id,
                entry.approver, entry.status, entry.model_used,
                entry.correlation_id, entry.details, entry.comment,
            ),
        )
    conn.commit()
    conn.close()
    logger.info("Audit entry logged: %s  status=%s", entry.id, entry.status)
    log_flow(step="audit", box="04-Data", element="audit_service.py",
            action="DB_INSERT",
            details=f"INSERT audit_log: id={entry.id[:8]}..., type={entry.action_type}, case={entry.case_id}, status={entry.status}",
            data_snapshot={"id": entry.id, "action_type": entry.action_type,
                           "case_id": entry.case_id, "status": entry.status,
                           "correlation_id": entry.correlation_id})


def update_status(entry_id: str, new_status: str, approver: str = "", comment: str = "") -> None:
    """Update the status of an existing audit entry (approve / reject)."""
    conn = _get_conn()
    conn.execute(
        """UPDATE audit_log SET status = ?, approver = ?, comment = ? WHERE id = ?""",
        (new_status, approver, comment, entry_id),
    )
    conn.commit()
    conn.close()
    log_flow(step="audit", box="04-Data", element="audit_service.py",
            action="DB_UPDATE",
            details=f"UPDATE audit_log: id={entry_id[:8]}..., new_status={new_status}, approver={approver}",
            data_snapshot={"entry_id": entry_id, "new_status": new_status, "approver": approver})


# ── Read ─────────────────────────────────────────────────────────────────────

def get_all_entries() -> List[AuditEntry]:
    conn = _get_conn()
    cursor = conn.execute(
        "SELECT id, [timestamp], action_type, case_id, approver, status, "
        "model_used, correlation_id, details, comment "
        "FROM audit_log ORDER BY [timestamp] DESC"
    )
    rows = cursor.fetchall()
    conn.close()
    return [
        AuditEntry(
            id=r[0], timestamp=r[1], action_type=r[2], case_id=r[3],
            approver=r[4], status=r[5], model_used=r[6],
            correlation_id=r[7], details=r[8], comment=r[9],
        )
        for r in rows
    ]


def get_pending_entries() -> List[AuditEntry]:
    return [e for e in get_all_entries() if e.status == "pending"]


def get_entry_by_id(entry_id: str) -> Optional[AuditEntry]:
    entries = [e for e in get_all_entries() if e.id == entry_id]
    return entries[0] if entries else None
