"""Improvement Tracking contract schemas and non-causal observation evaluation (Stage A).

Models ImprovementCase, ImprovementBaseline, and ImprovementObservation with explicit
Decimal precision, comparability checks, and non-causal effect classification.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field, model_validator

from app.modules.analysis_core.enums import ConfidenceLevel, DataQualityStatus
from app.modules.analysis_core.schemas import DepartmentScopeRef


class ImprovementCaseStatus(str, Enum):
    DRAFT = "draft"
    ACTIVE = "active"
    OBSERVING = "observing"
    CLOSED = "closed"
    CANCELLED = "cancelled"


class ImprovementDirection(str, Enum):
    LOWER_IS_BETTER = "lower_is_better"
    HIGHER_IS_BETTER = "higher_is_better"


class ImprovementEffectStatus(str, Enum):
    IMPROVED = "improved"
    UNCHANGED = "unchanged"
    WORSENED = "worsened"
    INCONCLUSIVE = "inconclusive"
    NOT_COMPARABLE = "not_comparable"


class ImprovementCase(BaseModel):
    """Tracked management improvement initiative linked to an analysis or brief."""

    case_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1, max_length=200)
    source_analysis_id: str = Field(..., min_length=1)
    source_brief_id: Optional[str] = None
    target_metric_id: str = Field(..., min_length=1)
    improvement_direction: ImprovementDirection
    department_scope: DepartmentScopeRef
    owner_role: str = Field(..., min_length=1)
    status: ImprovementCaseStatus = ImprovementCaseStatus.DRAFT
    created_at: datetime
    demo_only: bool = True


class ImprovementBaseline(BaseModel):
    """Frozen baseline snapshot captured before or at the start of an improvement case."""

    baseline_id: str = Field(..., min_length=1)
    case_id: str = Field(..., min_length=1)
    metric_id: str = Field(..., min_length=1)
    unit: str = Field(..., min_length=1)
    window_label: str = Field(..., min_length=1)
    baseline_value: Decimal
    sample_size: int = Field(..., ge=0)
    data_quality: DataQualityStatus = DataQualityStatus.COMPLETE
    captured_at: datetime

    @model_validator(mode="after")
    def _validate_finite(self) -> "ImprovementBaseline":
        if not self.baseline_value.is_finite():
            raise ValueError("baseline_value must be finite")
        return self


class ImprovementObservation(BaseModel):
    """Follow-up observation compared against an ImprovementBaseline (non-causal)."""

    observation_id: str = Field(..., min_length=1)
    case_id: str = Field(..., min_length=1)
    baseline_id: str = Field(..., min_length=1)
    metric_id: str = Field(..., min_length=1)
    unit: str = Field(..., min_length=1)
    window_label: str = Field(..., min_length=1)
    observed_value: Decimal
    sample_size: int = Field(..., ge=0)
    delta_value: Optional[Decimal] = None
    delta_ratio: Optional[Decimal] = None
    effect_status: ImprovementEffectStatus
    confidence: ConfidenceLevel = ConfidenceLevel.LOW
    data_quality: DataQualityStatus = DataQualityStatus.COMPLETE
    non_causal_note: str = Field(
        default="Observed change is correlational only and does not prove causal attribution."
    )
    limitations: List[str] = Field(default_factory=list)
    observed_at: datetime

    @model_validator(mode="after")
    def _validate_finite(self) -> "ImprovementObservation":
        if not self.observed_value.is_finite():
            raise ValueError("observed_value must be finite")
        if self.delta_value is not None and not self.delta_value.is_finite():
            raise ValueError("delta_value must be finite")
        if self.delta_ratio is not None and not self.delta_ratio.is_finite():
            raise ValueError("delta_ratio must be finite")
        return self


def _q4(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def evaluate_improvement_observation(
    *,
    observation_id: str,
    case: ImprovementCase,
    baseline: ImprovementBaseline,
    window_label: str,
    observed_value: Decimal,
    observed_unit: str,
    sample_size: int,
    observed_at: datetime,
    data_quality: DataQualityStatus = DataQualityStatus.COMPLETE,
    min_sample_size: int = 10,
    neutral_band_ratio: Decimal = Decimal("0.02"),
) -> ImprovementObservation:
    """Evaluate a follow-up observation against a baseline with strict comparability guards."""
    limitations: List[str] = []

    if baseline.case_id != case.case_id or baseline.metric_id != case.target_metric_id:
        raise ValueError("Baseline does not match case_id or target_metric_id")

    # Unit mismatch -> not_comparable
    if observed_unit != baseline.unit:
        limitations.append(
            f"Unit mismatch: baseline={baseline.unit}, observed={observed_unit}"
        )
        return ImprovementObservation(
            observation_id=observation_id,
            case_id=case.case_id,
            baseline_id=baseline.baseline_id,
            metric_id=baseline.metric_id,
            unit=observed_unit,
            window_label=window_label,
            observed_value=observed_value,
            sample_size=sample_size,
            delta_value=None,
            delta_ratio=None,
            effect_status=ImprovementEffectStatus.NOT_COMPARABLE,
            confidence=ConfidenceLevel.NOT_EVALUATED,
            data_quality=data_quality,
            limitations=limitations,
            observed_at=observed_at,
        )

    delta_value = _q4(observed_value - baseline.baseline_value)
    delta_ratio: Optional[Decimal] = None
    if baseline.baseline_value != Decimal("0"):
        delta_ratio = _q4(delta_value / abs(baseline.baseline_value))

    # Insufficient sample or degraded data quality -> inconclusive
    if (
        sample_size < min_sample_size
        or baseline.sample_size < min_sample_size
        or data_quality in {DataQualityStatus.INSUFFICIENT_SAMPLE, DataQualityStatus.MISSING}
        or baseline.data_quality in {DataQualityStatus.INSUFFICIENT_SAMPLE, DataQualityStatus.MISSING}
    ):
        limitations.append("Sample size or data quality insufficient for directional conclusion")
        return ImprovementObservation(
            observation_id=observation_id,
            case_id=case.case_id,
            baseline_id=baseline.baseline_id,
            metric_id=baseline.metric_id,
            unit=observed_unit,
            window_label=window_label,
            observed_value=observed_value,
            sample_size=sample_size,
            delta_value=delta_value,
            delta_ratio=delta_ratio,
            effect_status=ImprovementEffectStatus.INCONCLUSIVE,
            confidence=ConfidenceLevel.LOW,
            data_quality=data_quality,
            limitations=limitations,
            observed_at=observed_at,
        )

    if delta_ratio is None:
        if delta_value == Decimal("0"):
            status = ImprovementEffectStatus.UNCHANGED
        elif case.improvement_direction == ImprovementDirection.LOWER_IS_BETTER:
            status = (
                ImprovementEffectStatus.IMPROVED
                if delta_value < 0
                else ImprovementEffectStatus.WORSENED
            )
        else:
            status = (
                ImprovementEffectStatus.IMPROVED
                if delta_value > 0
                else ImprovementEffectStatus.WORSENED
            )
    elif abs(delta_ratio) <= neutral_band_ratio:
        status = ImprovementEffectStatus.UNCHANGED
    elif case.improvement_direction == ImprovementDirection.LOWER_IS_BETTER:
        status = (
            ImprovementEffectStatus.IMPROVED
            if delta_value < 0
            else ImprovementEffectStatus.WORSENED
        )
    else:
        status = (
            ImprovementEffectStatus.IMPROVED
            if delta_value > 0
            else ImprovementEffectStatus.WORSENED
        )

    confidence = (
        ConfidenceLevel.MEDIUM
        if data_quality == DataQualityStatus.COMPLETE and baseline.data_quality == DataQualityStatus.COMPLETE
        else ConfidenceLevel.LOW
    )

    return ImprovementObservation(
        observation_id=observation_id,
        case_id=case.case_id,
        baseline_id=baseline.baseline_id,
        metric_id=baseline.metric_id,
        unit=observed_unit,
        window_label=window_label,
        observed_value=observed_value,
        sample_size=sample_size,
        delta_value=delta_value,
        delta_ratio=delta_ratio,
        effect_status=status,
        confidence=confidence,
        data_quality=data_quality,
        limitations=limitations,
        observed_at=observed_at,
    )
