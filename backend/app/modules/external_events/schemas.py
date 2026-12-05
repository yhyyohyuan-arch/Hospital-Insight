"""External Event contract schemas for Trace integration (Stage A).

Defines the normalized external event contract, deduplication key, and version/correction
update rules. Never copies Trace source files; only defines Hospital Insight's consumer contract.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Dict, List, Optional

from pydantic import BaseModel, Field, model_validator

from app.modules.analysis_core.enums import ConfidenceLevel


class ExternalEventType(str, Enum):
    WEATHER_EXTREME = "weather_extreme"
    EPIDEMIC_SURGE = "epidemic_surge"
    PUBLIC_HOLIDAY = "public_holiday"
    POLICY_CHANGE = "policy_change"
    TRAFFIC_DISRUPTION = "traffic_disruption"
    MAJOR_PUBLIC_EVENT = "major_public_event"


class ExternalEventStatus(str, Enum):
    FORECAST = "forecast"
    OBSERVED = "observed"
    CANCELLED = "cancelled"


class CorrectionStatus(str, Enum):
    ORIGINAL = "original"
    CORRECTED = "corrected"
    RETRACTED = "retracted"


class ExternalEvent(BaseModel):
    """Normalized external event received from Trace or demo fixtures."""

    event_id: str = Field(..., min_length=1)
    source_system: str = Field(..., min_length=1)
    source_event_id: str = Field(..., min_length=1)
    event_type: ExternalEventType
    event_name: str = Field(..., min_length=1, max_length=200)
    region_code: str = Field(..., min_length=1)
    start_time: datetime
    end_time: datetime
    status: ExternalEventStatus
    correction_status: CorrectionStatus = CorrectionStatus.ORIGINAL
    version: int = Field(default=1, ge=1)
    severity_level: Optional[str] = None
    confidence: ConfidenceLevel = ConfidenceLevel.MEDIUM
    demo_only: bool = True
    attributes: Dict[str, str] = Field(default_factory=dict)
    notes: Optional[str] = None

    @model_validator(mode="after")
    def _validate_event_invariants(self) -> "ExternalEvent":
        if self.end_time < self.start_time:
            raise ValueError("end_time must be greater than or equal to start_time")
        if self.demo_only and self.source_system.lower() == "trace_prod":
            raise ValueError("demo_only event cannot claim source_system='trace_prod'")
        if not self.demo_only and "demo" in self.source_system.lower():
            raise ValueError("non-demo event cannot use a demo source_system")
        return self

    @property
    def dedup_key(self) -> str:
        return build_event_dedup_key(
            source_system=self.source_system,
            source_event_id=self.source_event_id,
            event_type=self.event_type,
            region_code=self.region_code,
            start_time=self.start_time,
        )


def build_event_dedup_key(
    *,
    source_system: str,
    source_event_id: str,
    event_type: ExternalEventType,
    region_code: str,
    start_time: datetime,
) -> str:
    """Stable dedup key that never relies solely on mutable event_name."""
    return (
        f"{source_system.strip().lower()}::{source_event_id.strip()}::"
        f"{event_type.value}::{region_code.strip().upper()}::{start_time.date().isoformat()}"
    )


def apply_event_update(
    existing: ExternalEvent,
    *,
    status: Optional[ExternalEventStatus] = None,
    correction_status: Optional[CorrectionStatus] = None,
    end_time: Optional[datetime] = None,
    severity_level: Optional[str] = None,
    notes: Optional[str] = None,
) -> ExternalEvent:
    """Produce a new versioned ExternalEvent without mutating the existing record."""
    if existing.correction_status == CorrectionStatus.RETRACTED:
        raise ValueError("Cannot update a retracted external event")

    next_status = status if status is not None else existing.status
    if (
        existing.status == ExternalEventStatus.OBSERVED
        and next_status == ExternalEventStatus.FORECAST
    ):
        raise ValueError("Cannot downgrade an observed event back to forecast")

    next_correction = (
        correction_status if correction_status is not None else existing.correction_status
    )
    if next_status == ExternalEventStatus.CANCELLED and correction_status is None:
        next_correction = CorrectionStatus.CORRECTED

    return existing.model_copy(
        update={
            "status": next_status,
            "correction_status": next_correction,
            "end_time": end_time if end_time is not None else existing.end_time,
            "severity_level": severity_level if severity_level is not None else existing.severity_level,
            "notes": notes if notes is not None else existing.notes,
            "version": existing.version + 1,
        }
    )
