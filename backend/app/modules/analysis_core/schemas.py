from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.modules.analysis_core.enums import (
    AnalysisResultStatus,
    ConfidenceLevel,
    DataQualityStatus,
    DepartmentScopeType,
    EvidenceSourceType,
    FindingLevel,
)
from app.modules.analysis_core.metric_registry import DEFAULT_METRIC_REGISTRY


class DepartmentScopeRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    department_scope: DepartmentScopeType
    department_ids: List[int] = Field(default_factory=list)
    department_names: List[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_scope_consistency(self) -> "DepartmentScopeRef":
        if len(self.department_ids) != len(self.department_names):
            raise ValueError("department_ids and department_names must have identical length")
        if self.department_scope == DepartmentScopeType.SINGLE_DEPARTMENT and len(self.department_ids) != 1:
            raise ValueError("single_department scope requires exactly 1 department_id")
        if self.department_scope == DepartmentScopeType.MULTI_DEPARTMENT and len(self.department_ids) < 2:
            raise ValueError("multi_department scope requires at least 2 department_ids")
        if self.department_scope == DepartmentScopeType.UNKNOWN and (self.department_ids or self.department_names):
            raise ValueError("unknown department_scope must not retain partial department_ids/department_names")
        return self


class EvidenceRecord(BaseModel):
    evidence_id: str = Field(..., min_length=1)
    evidence_type: EvidenceSourceType
    source_module: str = Field(..., min_length=1)
    source_record_ref: str = Field(..., min_length=1)
    metric_id: str = Field(..., min_length=1)
    observed_value: Optional[Decimal] = None
    reference_value: Optional[Decimal] = None
    delta_value: Optional[Decimal] = None
    delta_ratio: Optional[Decimal] = None
    unit: str = Field(..., min_length=1)
    period: str = Field(..., min_length=1)
    comparison_period: Optional[str] = None
    department_scope: DepartmentScopeType
    department_ids: List[int] = Field(default_factory=list)
    dimensions: Dict[str, Any] = Field(default_factory=dict)
    calculation_method: str = Field(..., min_length=1)
    calculation_version: str = Field(..., min_length=1)
    data_quality_status: DataQualityStatus
    confidence: ConfidenceLevel = ConfidenceLevel.NOT_EVALUATED
    limitations: str = Field(..., min_length=1)
    demo_only: bool = True

    @model_validator(mode="after")
    def _validate_evidence(self) -> "EvidenceRecord":
        if not DEFAULT_METRIC_REGISTRY.exists(self.metric_id):
            raise ValueError(f"Evidence references unregistered metric_id: {self.metric_id}")
        metric_def = DEFAULT_METRIC_REGISTRY.get(self.metric_id)
        if self.unit != metric_def.unit:
            raise ValueError(f"Unit mismatch for {self.metric_id}: expected {metric_def.unit}, got {self.unit}")
        for fname in ("observed_value", "reference_value", "delta_value", "delta_ratio"):
            val = getattr(self, fname)
            if val is not None and not val.is_finite():
                raise ValueError(f"{fname} must be finite Decimal, got {val!r}")
        if self.data_quality_status in (
            DataQualityStatus.MISSING,
            DataQualityStatus.INVALID,
            DataQualityStatus.INSUFFICIENT_SAMPLE,
            DataQualityStatus.NOT_COMPARABLE,
        ) and self.confidence == ConfidenceLevel.HIGH:
            raise ValueError("Cannot assign HIGH confidence when data_quality_status is degraded")
        return self


class AnalysisFinding(BaseModel):
    finding_level: FindingLevel
    statement: str = Field(..., min_length=1)
    evidence_refs: List[str] = Field(default_factory=list)
    limitations: Optional[str] = None


class AnalysisResult(BaseModel):
    analysis_id: str = Field(..., min_length=1)
    analysis_type: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    summary: str = Field(..., min_length=1)
    metric_ids: List[str] = Field(default_factory=list)
    analysis_period: str = Field(..., min_length=1)
    comparison_period: Optional[str] = None
    department_scope: DepartmentScopeType
    department_ids: List[int] = Field(default_factory=list)
    department_names: List[str] = Field(default_factory=list)
    dimensions: Dict[str, Any] = Field(default_factory=dict)
    result_status: AnalysisResultStatus
    findings: List[AnalysisFinding] = Field(default_factory=list)
    evidence_refs: List[str] = Field(default_factory=list)
    limitations: List[str] = Field(default_factory=list)
    data_quality_status: DataQualityStatus
    calculation_version: str = Field(..., min_length=1)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    demo_only: bool = True

    @model_validator(mode="after")
    def _validate_analysis_result(self) -> "AnalysisResult":
        DepartmentScopeRef(
            department_scope=self.department_scope,
            department_ids=self.department_ids,
            department_names=self.department_names,
        )
        for mid in self.metric_ids:
            if not DEFAULT_METRIC_REGISTRY.exists(mid):
                raise ValueError(f"Unregistered metric_id in AnalysisResult: {mid}")
        if self.result_status == AnalysisResultStatus.AVAILABLE and not self.evidence_refs:
            raise ValueError("AVAILABLE analysis result must include at least one evidence_ref")
        return self


def adapt_drg_class_a_to_analysis_result(
    opp_item: Dict[str, Any],
    analysis_period: str = "all_available",
) -> AnalysisResult:
    """
    非侵入式适配层：将既有 Task 04.2.5 Stage A 机会项映射为统一 AnalysisResult，
    不修改任何 DRG 原有业务计算。
    """
    scope_raw = opp_item.get("department_scope", "unknown")
    scope = DepartmentScopeType(scope_raw) if scope_raw in DepartmentScopeType._value2member_map_ else DepartmentScopeType.UNKNOWN
    d_ids = list(opp_item.get("department_ids") or [])
    d_names = list(opp_item.get("department_names") or [])
    if scope == DepartmentScopeType.UNKNOWN:
        d_ids, d_names = [], []

    is_complete = opp_item.get("score_status") == "complete"
    ev_ref = f"ev:{opp_item.get('opportunity_id', 'unknown')}"
    return AnalysisResult(
        analysis_id=f"ana:{opp_item.get('opportunity_id', 'unknown')}",
        analysis_type="drg_comparable_cost_opportunity",
        title=f"{opp_item.get('drg_code', '')} {opp_item.get('drg_name', '')}".strip(),
        summary=opp_item.get("evidence_summary") or "DRG 同层可比费用差异分析结果",
        metric_ids=["drg_opportunity_priority_score", "cost_avg_per_case"],
        analysis_period=analysis_period,
        department_scope=scope,
        department_ids=d_ids,
        department_names=d_names,
        dimensions={
            "comparison_stratum_key": opp_item.get("comparison_stratum_key"),
            "drg_version": opp_item.get("drg_version"),
            "drg_code": opp_item.get("drg_code"),
        },
        result_status=AnalysisResultStatus.AVAILABLE if is_complete else AnalysisResultStatus.PARTIAL,
        findings=[
            AnalysisFinding(
                finding_level=FindingLevel.FACT,
                statement=opp_item.get("evidence_summary") or "同层可比费用观察事实",
                evidence_refs=[ev_ref],
                limitations=opp_item.get("limitations"),
            )
        ],
        evidence_refs=[ev_ref],
        limitations=[opp_item.get("limitations") or "DEMO_ONLY 模拟数据，须人工核验。"],
        data_quality_status=DataQualityStatus.COMPLETE if is_complete else DataQualityStatus.PARTIAL,
        calculation_version=opp_item.get("score_rule_version", "demo_opportunity_v1.2"),
        demo_only=True,
    )
