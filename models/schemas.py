"""
Pydantic-style dataclasses used throughout the app.
Kept lightweight — no heavy ORM dependency.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional


# ── Process-level AI recommendations ────────────────────────────────────────

@dataclass
class Recommendation:
    title: str
    problem: str
    reasoning: str
    evidence: str
    expected_impact: str
    confidence: float  # 0.0 – 1.0
    requires_human_review: bool = True


@dataclass
class ProcessAnalysisResult:
    summary: str
    recommendations: List[Recommendation]
    correlation_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    model_used: str = ""
    latency_ms: int = 0


# ── Case-level AI analysis ──────────────────────────────────────────────────

@dataclass
class NextAction:
    action_type: str
    target_group: str
    reason: str
    requires_human_approval: bool = True


@dataclass
class DraftPayload:
    subject: str
    body: str


@dataclass
class CaseAnalysisResult:
    case_id: str
    status_assessment: str
    missing_fields: List[str]
    risk_level: str  # low / medium / high / critical
    policy_findings: List[str]
    recommended_next_action: NextAction
    draft_payload: DraftPayload
    confidence: float
    correlation_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    model_used: str = ""
    latency_ms: int = 0


# ── Audit log entry ─────────────────────────────────────────────────────────

@dataclass
class AuditEntry:
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: str = field(default_factory=lambda: datetime.utcnow().isoformat())
    action_type: str = ""          # process_analysis | case_analysis | approval | rejection
    case_id: Optional[str] = None
    approver: str = ""
    status: str = "pending"        # pending | approved | rejected | executed
    model_used: str = ""
    correlation_id: str = ""
    details: str = ""
    comment: str = ""
