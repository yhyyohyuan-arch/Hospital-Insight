"""Executive Brief contract schemas, dual-state lifecycle validation, and deterministic ranking.

Separates:
- business_status (BriefBusinessStatus): draft | active | updated | resolved | expired | dismissed
- user_read_status (BriefUserReadStatus): unread | viewed | acknowledged (per-user)
- converted_case_id: independent link to ImprovementCase (not a business lifecycle status)
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Dict, List, Optional, Sequence, Set, Tuple

from pydantic import BaseModel, Field, field_validator

from app.modules.analysis_core.enums import ConfidenceLevel
from app.modules.analysis_core.schemas import DepartmentScopeRef


class BriefType(str, Enum):
    RISK_ALERT = "risk_alert"
    OPPORTUNITY_HIGHLIGHT = "opportunity_highlight"
    COST_ANOMALY = "cost_anomaly"
    EXTERNAL_CORRELATION = "external_correlation"
    IMPROVEMENT_UPDATE = "improvement_update"
    DATA_QUALITY_WARNING = "data_quality_warning"


class ImportanceLevel(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class BriefBusinessStatus(str, Enum):
    DRAFT = "draft"
    ACTIVE = "active"
    UPDATED = "updated"
    RESOLVED = "resolved"
    EXPIRED = "expired"
    DISMISSED = "dismissed"


class BriefUserReadStatus(str, Enum):
    UNREAD = "unread"
    VIEWED = "viewed"
    ACKNOWLEDGED = "acknowledged"


ALLOWED_BUSINESS_TRANSITIONS: Dict[BriefBusinessStatus, Set[BriefBusinessStatus]] = {
    BriefBusinessStatus.DRAFT: {
        BriefBusinessStatus.ACTIVE,
        BriefBusinessStatus.DISMISSED,
        BriefBusinessStatus.EXPIRED,
    },
    BriefBusinessStatus.ACTIVE: {
        BriefBusinessStatus.UPDATED,
        BriefBusinessStatus.RESOLVED,
        BriefBusinessStatus.DISMISSED,
        BriefBusinessStatus.EXPIRED,
    },
    BriefBusinessStatus.UPDATED: {
        BriefBusinessStatus.UPDATED,
        BriefBusinessStatus.RESOLVED,
        BriefBusinessStatus.DISMISSED,
        BriefBusinessStatus.EXPIRED,
    },
    BriefBusinessStatus.RESOLVED: set(),
    BriefBusinessStatus.EXPIRED: set(),
    BriefBusinessStatus.DISMISSED: set(),
}

ALLOWED_USER_READ_TRANSITIONS: Dict[BriefUserReadStatus, Set[BriefUserReadStatus]] = {
    BriefUserReadStatus.UNREAD: {
        BriefUserReadStatus.VIEWED,
        BriefUserReadStatus.ACKNOWLEDGED,
    },
    BriefUserReadStatus.VIEWED: {
        BriefUserReadStatus.VIEWED,
        BriefUserReadStatus.ACKNOWLEDGED,
    },
    BriefUserReadStatus.ACKNOWLEDGED: {
        BriefUserReadStatus.ACKNOWLEDGED,
    },
}


def validate_business_transition(
    current: BriefBusinessStatus,
    target: BriefBusinessStatus,
) -> bool:
    """Return True if business_status transition is allowed."""
    return target in ALLOWED_BUSINESS_TRANSITIONS.get(current, set())


def validate_user_read_transition(
    current: BriefUserReadStatus,
    target: BriefUserReadStatus,
) -> bool:
    """Return True if per-user read status transition is allowed."""
    return target in ALLOWED_USER_READ_TRANSITIONS.get(current, set())


def build_brief_dedup_key(source_analysis_id: str, brief_type: BriefType) -> str:
    """Stable deduplication key for executive briefs."""
    return f"{source_analysis_id.strip()}::{brief_type.value}"


class ExecutiveBrief(BaseModel):
    """Unified executive brief contract for hospital leadership."""

    brief_id: str = Field(..., min_length=1)
    source_analysis_id: str = Field(..., min_length=1)
    brief_type: BriefType
    title: str = Field(..., min_length=1, max_length=200)
    summary: str = Field(..., min_length=1)
    importance: ImportanceLevel
    confidence: ConfidenceLevel
    business_status: BriefBusinessStatus = BriefBusinessStatus.ACTIVE
    user_read_status: BriefUserReadStatus = BriefUserReadStatus.UNREAD
    converted_case_id: Optional[str] = None
    department_scope: DepartmentScopeRef
    time_window: str = Field(..., min_length=1)
    evidence_refs: List[str] = Field(..., min_length=1)
    recommended_actions: List[str] = Field(default_factory=list)
    limitations: List[str] = Field(default_factory=list)
    demo_only: bool = True
    created_at: datetime
    expires_at: Optional[datetime] = None

    @field_validator("evidence_refs")
    @classmethod
    def _validate_evidence_refs(cls, value: List[str]) -> List[str]:
        cleaned = [item.strip() for item in value if item and item.strip()]
        if not cleaned:
            raise ValueError("evidence_refs must contain at least one non-empty reference")
        return cleaned

    @property
    def dedup_key(self) -> str:
        return build_brief_dedup_key(self.source_analysis_id, self.brief_type)


_IMPORTANCE_WEIGHT: Dict[ImportanceLevel, int] = {
    ImportanceLevel.CRITICAL: 400,
    ImportanceLevel.HIGH: 300,
    ImportanceLevel.MEDIUM: 200,
    ImportanceLevel.LOW: 100,
}

_CONFIDENCE_WEIGHT: Dict[ConfidenceLevel, int] = {
    ConfidenceLevel.HIGH: 30,
    ConfidenceLevel.MEDIUM: 20,
    ConfidenceLevel.LOW: 10,
    ConfidenceLevel.NOT_EVALUATED: 0,
}

_BUSINESS_STATUS_WEIGHT: Dict[BriefBusinessStatus, int] = {
    BriefBusinessStatus.ACTIVE: 40,
    BriefBusinessStatus.UPDATED: 35,
    BriefBusinessStatus.DRAFT: 20,
    BriefBusinessStatus.RESOLVED: 10,
    BriefBusinessStatus.DISMISSED: 0,
    BriefBusinessStatus.EXPIRED: 0,
}


def compute_brief_rank_score(brief: ExecutiveBrief) -> Tuple[int, str]:
    """Explainable deterministic ranking score (importance + business_status + confidence)."""
    imp = _IMPORTANCE_WEIGHT[brief.importance]
    biz = _BUSINESS_STATUS_WEIGHT[brief.business_status]
    conf = _CONFIDENCE_WEIGHT[brief.confidence]
    total = imp + biz + conf
    explanation = (
        f"importance({brief.importance.value}={imp}) + "
        f"business_status({brief.business_status.value}={biz}) + "
        f"confidence({brief.confidence.value}={conf}) = {total}"
    )
    return total, explanation


def rank_executive_briefs(briefs: Sequence[ExecutiveBrief]) -> List[ExecutiveBrief]:
    """Sort executive briefs deterministically without mutating input."""
    return sorted(
        briefs,
        key=lambda b: (
            -compute_brief_rank_score(b)[0],
            -b.created_at.timestamp(),
            b.brief_id,
        ),
    )
