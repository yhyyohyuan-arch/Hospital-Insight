"""HI 3.1 Stage 1: Frozen 16-metric specification (metric_spec_v1.0), 5-state semantics, and dual-source caliber isolation."""

from __future__ import annotations

from enum import Enum
from typing import Dict, List, Optional, Tuple

from pydantic import BaseModel, ConfigDict

from app.modules.analysis_core.metric_registry import DEFAULT_METRIC_REGISTRY, MetricDefinition

METRIC_SPEC_VERSION = "metric_spec_v1.0"
CALC_RULE_VERSION = "calc_v1.1_decimal"
SUPPORTED_CALC_RULE_VERSIONS = frozenset({CALC_RULE_VERSION})


class MetricValueState(str, Enum):
    VALID = "VALID"
    ZERO = "ZERO"
    NULL_DENOM_ZERO = "NULL_DENOM_ZERO"
    MISSING = "MISSING"
    INCOMPLETE = "INCOMPLETE"


class SourceCaliber(str, Enum):
    CALIBER_OPS_DAILY = "caliber_ops_daily"
    CALIBER_DRG_SETTLEMENT = "caliber_drg_settlement"
    CALIBER_EXTERNAL_CORR = "caliber_external_corr"
    CALIBER_REMEDIATION = "caliber_remediation"


class CrossCaliberError(ValueError):
    """Raised when attempting to mix or subtract metrics across incompatible source calibers."""


class InvalidBatchVersionError(ValueError):
    """Raised when data_batch_version does not exist in the source tables."""


class UnsupportedCalcRuleVersionError(ValueError):
    """Raised when calc_rule_version is not in SUPPORTED_CALC_RULE_VERSIONS."""


def validate_calc_rule_version(calc_rule_version: str) -> str:
    if calc_rule_version not in SUPPORTED_CALC_RULE_VERSIONS:
        raise UnsupportedCalcRuleVersionError(
            f"Unsupported calc_rule_version='{calc_rule_version}'. "
            f"Allowed versions in Stage 1: {sorted(SUPPORTED_CALC_RULE_VERSIONS)}"
        )
    return calc_rule_version


class UnsupportedMetricInStage1Error(ValueError):
    """Raised when a frozen metric is reserved for a later HI 3.1 stage or unsupported in Stage 1."""

    def __init__(self, metric_id: str, reason: str) -> None:
        self.metric_id = metric_id
        self.reason = reason
        super().__init__(f"Metric '{metric_id}' is not computable in Stage 1: {reason}")


def assert_same_caliber(caliber_a: str, caliber_b: str) -> None:
    if caliber_a != caliber_b:
        raise CrossCaliberError(
            f"Cross-caliber operation forbidden: '{caliber_a}' cannot be combined with '{caliber_b}'"
        )


class FrozenMetricSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    metric_id: str
    metric_name: str
    metric_category: str
    metric_def_version: str = METRIC_SPEC_VERSION
    source_caliber: SourceCaliber
    allowed_calibers: Tuple[SourceCaliber, ...]
    formula: str
    unit: str
    aggregation_method: str
    applicable_scope: Tuple[str, ...]
    time_granularity: Tuple[str, ...]
    comparison_methods: Tuple[str, ...]
    supports_yoy: bool
    supports_mom: bool
    additive_rule: str
    attribution_eligibility: str
    is_supported: bool
    stage1_computable: bool
    stage1_unsupported_reason: Optional[str] = None
    demo_only: bool = True


# Authoritative Stage 0.3 frozen metadata for all 16 metrics in DEFAULT_METRIC_REGISTRY.
_FROZEN_METADATA: Dict[str, dict] = {
    "hosp_medical_revenue": {
        "source_caliber": SourceCaliber.CALIBER_OPS_DAILY,
        "allowed_calibers": (SourceCaliber.CALIBER_OPS_DAILY,),
        "additive_rule": "additive_sum_department",
        "attribution_eligibility": "additive_department",
        "stage1_computable": True,
    },
    "hosp_operating_balance": {
        "source_caliber": SourceCaliber.CALIBER_OPS_DAILY,
        "allowed_calibers": (SourceCaliber.CALIBER_OPS_DAILY,),
        "additive_rule": "additive_sum_department",
        "attribution_eligibility": "additive_department",
        "stage1_computable": True,
    },
    "hosp_outpatient_visits": {
        "source_caliber": SourceCaliber.CALIBER_OPS_DAILY,
        "allowed_calibers": (SourceCaliber.CALIBER_OPS_DAILY,),
        "additive_rule": "additive_sum_department",
        "attribution_eligibility": "additive_department",
        "stage1_computable": True,
    },
    "hosp_discharges": {
        "source_caliber": SourceCaliber.CALIBER_OPS_DAILY,
        "allowed_calibers": (SourceCaliber.CALIBER_OPS_DAILY, SourceCaliber.CALIBER_DRG_SETTLEMENT),
        "additive_rule": "additive_sum_department_or_drg",
        "attribution_eligibility": "additive_department_or_drg",
        "stage1_computable": True,
    },
    "hosp_avg_los": {
        "source_caliber": SourceCaliber.CALIBER_DRG_SETTLEMENT,
        "allowed_calibers": (SourceCaliber.CALIBER_DRG_SETTLEMENT,),
        "additive_rule": "non_additive_recompute_ratio",
        "attribution_eligibility": "structure_and_mean_only",
        "stage1_computable": True,
    },
    "hosp_bed_occupancy_rate": {
        "source_caliber": SourceCaliber.CALIBER_OPS_DAILY,
        "allowed_calibers": (SourceCaliber.CALIBER_OPS_DAILY,),
        "additive_rule": "non_additive_recompute_ratio",
        "attribution_eligibility": "trend_only",
        "stage1_computable": True,
    },
    "cost_total_actual": {
        "source_caliber": SourceCaliber.CALIBER_DRG_SETTLEMENT,
        "allowed_calibers": (SourceCaliber.CALIBER_DRG_SETTLEMENT,),
        "additive_rule": "additive_sum_drg_and_category",
        "attribution_eligibility": "bennet_volume_mix_price",
        "stage1_computable": True,
    },
    "cost_avg_per_case": {
        "source_caliber": SourceCaliber.CALIBER_DRG_SETTLEMENT,
        "allowed_calibers": (SourceCaliber.CALIBER_DRG_SETTLEMENT,),
        "additive_rule": "non_additive_recompute_ratio",
        "attribution_eligibility": "category_and_drg_mix",
        "stage1_computable": True,
    },
    "cost_category_share_pct": {
        "source_caliber": SourceCaliber.CALIBER_DRG_SETTLEMENT,
        "allowed_calibers": (SourceCaliber.CALIBER_DRG_SETTLEMENT,),
        "additive_rule": "non_additive_recompute_ratio",
        "attribution_eligibility": "trend_only",
        "stage1_computable": True,
    },
    "drg_settled_balance": {
        "source_caliber": SourceCaliber.CALIBER_DRG_SETTLEMENT,
        "allowed_calibers": (SourceCaliber.CALIBER_DRG_SETTLEMENT,),
        "additive_rule": "additive_sum_department_or_drg",
        "attribution_eligibility": "additive_department_or_drg",
        "stage1_computable": True,
    },
    "drg_high_complexity_ratio_pct": {
        "source_caliber": SourceCaliber.CALIBER_DRG_SETTLEMENT,
        "allowed_calibers": (SourceCaliber.CALIBER_DRG_SETTLEMENT,),
        "additive_rule": "non_additive_recompute_ratio",
        "attribution_eligibility": "trend_only",
        "stage1_computable": True,
    },
    "drg_opportunity_priority_score": {
        "source_caliber": SourceCaliber.CALIBER_DRG_SETTLEMENT,
        "allowed_calibers": (SourceCaliber.CALIBER_DRG_SETTLEMENT,),
        "additive_rule": "non_additive_custom_score",
        "attribution_eligibility": "forbidden",
        "stage1_computable": False,
        "stage1_unsupported_reason": "同层可比排序分仅支持组内排序，不参与 Stage 1 通用周期快照计算。",
    },
    "drg_data_quality_blocker_groups": {
        "source_caliber": SourceCaliber.CALIBER_DRG_SETTLEMENT,
        "allowed_calibers": (SourceCaliber.CALIBER_DRG_SETTLEMENT,),
        "additive_rule": "non_additive_count_distinct",
        "attribution_eligibility": "forbidden",
        "stage1_computable": True,
    },
    "dept_case_volume": {
        "source_caliber": SourceCaliber.CALIBER_DRG_SETTLEMENT,
        "allowed_calibers": (SourceCaliber.CALIBER_DRG_SETTLEMENT,),
        "additive_rule": "additive_sum_department",
        "attribution_eligibility": "additive_department",
        "stage1_computable": True,
    },
    "ext_event_period_volume_delta": {
        "source_caliber": SourceCaliber.CALIBER_EXTERNAL_CORR,
        "allowed_calibers": (SourceCaliber.CALIBER_EXTERNAL_CORR,),
        "additive_rule": "non_additive_window_delta",
        "attribution_eligibility": "statistical_association_only",
        "stage1_computable": False,
        "stage1_unsupported_reason": "外部事件关联指标（is_supported=False）预留至 Stage 4 实施。",
    },
    "imp_metric_delta_ratio_pct": {
        "source_caliber": SourceCaliber.CALIBER_REMEDIATION,
        "allowed_calibers": (SourceCaliber.CALIBER_REMEDIATION,),
        "additive_rule": "non_additive_remediation_ratio",
        "attribution_eligibility": "forbidden",
        "stage1_computable": False,
        "stage1_unsupported_reason": "改善观察期指标变化率依赖 Stage 5 多周期整改观察表实施。",
    },
}


def _build_frozen_specs() -> Dict[str, FrozenMetricSpec]:
    registry_metrics: List[MetricDefinition] = DEFAULT_METRIC_REGISTRY.list_all()
    if len(registry_metrics) != 16:
        raise RuntimeError(f"Expected 16 metrics in DEFAULT_METRIC_REGISTRY, found {len(registry_metrics)}")
    specs: Dict[str, FrozenMetricSpec] = {}
    for m in registry_metrics:
        if m.metric_id not in _FROZEN_METADATA:
            raise RuntimeError(f"Missing frozen metadata for metric_id={m.metric_id}")
        meta = _FROZEN_METADATA[m.metric_id]
        specs[m.metric_id] = FrozenMetricSpec(
            metric_id=m.metric_id,
            metric_name=m.metric_name,
            metric_category=m.metric_category,
            metric_def_version=METRIC_SPEC_VERSION,
            source_caliber=meta["source_caliber"],
            allowed_calibers=meta["allowed_calibers"],
            formula=m.formula,
            unit=m.unit,
            aggregation_method=m.aggregation_method,
            applicable_scope=tuple(m.applicable_scope),
            time_granularity=tuple(m.time_granularity),
            comparison_methods=tuple(m.comparison_methods),
            supports_yoy="yoy" in m.comparison_methods,
            supports_mom="mom" in m.comparison_methods,
            additive_rule=meta["additive_rule"],
            attribution_eligibility=meta["attribution_eligibility"],
            is_supported=m.is_supported,
            stage1_computable=meta["stage1_computable"],
            stage1_unsupported_reason=meta.get("stage1_unsupported_reason"),
            demo_only=m.demo_only,
        )
    return specs


FROZEN_METRIC_SPECS: Dict[str, FrozenMetricSpec] = _build_frozen_specs()


def get_frozen_metric_spec(metric_id: str) -> FrozenMetricSpec:
    if metric_id not in FROZEN_METRIC_SPECS:
        raise KeyError(f"Unknown metric_id: {metric_id}")
    return FROZEN_METRIC_SPECS[metric_id]


def list_frozen_metric_specs(category: Optional[str] = None) -> List[FrozenMetricSpec]:
    items = list(FROZEN_METRIC_SPECS.values())
    if category:
        items = [item for item in items if item.metric_category == category]
    return items
