"""
Application settings — loaded from environment variables / .env file.
Design: provider-agnostic so the LLM backend can be swapped with one config change.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# ── Load .env from project root ──────────────────────────────────────────────
_project_root = Path(__file__).resolve().parent.parent
load_dotenv(_project_root / ".env")

# ── LLM Provider ─────────────────────────────────────────────────────────────
OPENROUTER_API_KEY: str = os.getenv("OPENROUTER_API_KEY", "")
OPENROUTER_BASE_URL: str = os.getenv(
    "OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1/chat/completions"
)
OPENROUTER_MODEL: str = os.getenv("OPENROUTER_MODEL", "minimax/minimax-m2")

# ── Azure SQL ─────────────────────────────────────────────────────────────────
AZURE_SQL_CONNECTION_STRING: str = os.getenv("AZURE_SQL_CONNECTION_STRING", "")
USE_AZURE_SQL: bool = bool(AZURE_SQL_CONNECTION_STRING)

# ── Debug ─────────────────────────────────────────────────────────────────────
DEBUG: bool = os.getenv("DEBUG", "false").lower() in ("true", "1", "yes")

# ── Data paths ────────────────────────────────────────────────────────────────
DATA_DIR: Path = _project_root / "data"
ONBOARDING_CSV: Path = DATA_DIR / "onboarding_cases.csv"
POLICY_JSON: Path = DATA_DIR / "policy_rules.json"
AUDIT_DB: Path = DATA_DIR / "audit_log.db"

# ── Validation helper ────────────────────────────────────────────────────────
def validate_api_key() -> bool:
    """Return True if the API key looks set."""
    return bool(OPENROUTER_API_KEY) and OPENROUTER_API_KEY != "your_openrouter_key_here"
