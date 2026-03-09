"""
Azure SQL connection helper.
Falls back gracefully if the ODBC driver or connection string is missing.
"""

from __future__ import annotations

import logging
import pyodbc

from config.settings import AZURE_SQL_CONNECTION_STRING, USE_AZURE_SQL

logger = logging.getLogger(__name__)


def get_azure_conn() -> pyodbc.Connection:
    """Return a live Azure SQL connection with retry."""
    if not USE_AZURE_SQL:
        raise RuntimeError("AZURE_SQL_CONNECTION_STRING is not configured.")
    import time
    last_exc = None
    for attempt in range(3):
        try:
            conn = pyodbc.connect(AZURE_SQL_CONNECTION_STRING, timeout=10)
            return conn
        except Exception as exc:
            last_exc = exc
            logger.warning("Azure SQL connect attempt %d failed: %s", attempt + 1, exc)
            time.sleep(1)
    raise last_exc  # type: ignore[misc]


def test_azure_connection() -> bool:
    """Return True if Azure SQL is reachable."""
    try:
        conn = get_azure_conn()
        conn.execute("SELECT 1")
        conn.close()
        return True
    except Exception as exc:
        logger.warning("Azure SQL connection test failed: %s", exc)
        return False
