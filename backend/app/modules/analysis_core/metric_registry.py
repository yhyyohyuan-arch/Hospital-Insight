from typing import Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field


class MetricDefinition(BaseModel):
    model_config = ConfigDict(frozen=True)

    metric_id: str = Field(..., min_length=2, pattern=r"^[a-z0-9_]+$")
    metric_name: str = Field(..., min_length=1)
    metric_category: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    formula: str = Field(..., min_length=1)
    unit: str = Field(..., min_length=1)
    aggregation_method: str = Field(..., min_length=1)
    source: str = Field(..., min_length=1)
    applicable_scope: List[str] = Field(default_factory=list)
    supported_dimensions: List[str] = Field(default_factory=list)
    time_granularity: List[str] = Field(default_factory=list)
    comparison_methods: List[str] = Field(default_factory=list)
    data_quality_requirements: str = Field(..., min_length=1)
    missing_data_policy: str = Field(..., min_length=1)
    comparability_requirements: str = Field(..., min_length=1)
    calculation_version: str = Field(..., min_length=1)
    is_supported: bool = True
    demo_only: bool = True


class MetricRegistry:
    """集中式、不可随意覆盖的统一经营指标注册表。"""

    def __init__(self) -> None:
        self._metrics: Dict[str, MetricDefinition] = {}

    def register(self, metric: MetricDefinition) -> None:
        if metric.metric_id in self._metrics:
            raise ValueError(f"Duplicate metric_id registration forbidden: {metric.metric_id}")
        self._metrics[metric.metric_id] = metric

    def get(self, metric_id: str) -> MetricDefinition:
        if metric_id not in self._metrics:
            raise KeyError(f"Unknown metric_id: {metric_id}")
        return self._metrics[metric_id]

    def exists(self, metric_id: str) -> bool:
        return metric_id in self._metrics

    def list_all(self, category: Optional[str] = None) -> List[MetricDefinition]:
        items = list(self._metrics.values())
        if category:
            items = [m for m in items if m.metric_category == category]
        return items


def _build_default_registry() -> MetricRegistry:
    reg = MetricRegistry()
    defaults = [
        # A. 医院整体经营指标
        MetricDefinition(
            metric_id="hosp_medical_revenue",
            metric_name="医疗收入",
            metric_category="hospital_overall",
            description="统计周期内全院或科室实际发生的医疗业务总收入。",
            formula="SUM(medical_revenue)",
            unit="yuan",
            aggregation_method="sum_decimal",
            source="monthly_metrics / department_metrics",
            applicable_scope=["all_hospital", "single_department"],
            supported_dimensions=["month", "department"],
            time_granularity=["month", "quarter", "year"],
            comparison_methods=["yoy", "mom"],
            data_quality_requirements="收入记录完整且非空",
            missing_data_policy="缺失返回 None，禁止补 0",
            comparability_requirements="同口径同周期可比",
            calculation_version="metric_v1.0",
        ),
        MetricDefinition(
            metric_id="hosp_operating_balance",
            metric_name="医疗业务结余",
            metric_category="hospital_overall",
            description="医疗收入扣除对应医疗成本/费用后的业务结余。",
            formula="SUM(medical_revenue) - SUM(medical_cost)",
            unit="yuan",
            aggregation_method="sum_decimal",
            source="monthly_metrics / department_metrics",
            applicable_scope=["all_hospital", "single_department"],
            supported_dimensions=["month", "department"],
            time_granularity=["month", "quarter", "year"],
            comparison_methods=["yoy", "mom"],
            data_quality_requirements="收入与成本均完整",
            missing_data_policy="任一项缺失返回 None",
            comparability_requirements="同成本分摊口径",
            calculation_version="metric_v1.0",
        ),
        MetricDefinition(
            metric_id="hosp_outpatient_visits",
            metric_name="门急诊业务量",
            metric_category="hospital_overall",
            description="统计周期内门急诊就诊总人次。",
            formula="SUM(outpatient_visits)",
            unit="visits",
            aggregation_method="sum_int",
            source="monthly_metrics / department_metrics",
            applicable_scope=["all_hospital", "single_department"],
            supported_dimensions=["month", "department"],
            time_granularity=["month", "quarter", "year"],
            comparison_methods=["yoy", "mom"],
            data_quality_requirements="就诊计数非负整数",
            missing_data_policy="缺失返回 None",
            comparability_requirements="同周期天数可比",
            calculation_version="metric_v1.0",
        ),
        MetricDefinition(
            metric_id="hosp_discharges",
            metric_name="出院人次",
            metric_category="hospital_overall",
            description="统计周期内住院出院患者总人次。",
            formula="SUM(discharges)",
            unit="cases",
            aggregation_method="sum_int",
            source="monthly_metrics / drg_intel_cases",
            applicable_scope=["all_hospital", "single_department"],
            supported_dimensions=["month", "department"],
            time_granularity=["month", "quarter", "year"],
            comparison_methods=["yoy", "mom"],
            data_quality_requirements="病例主键唯一",
            missing_data_policy="缺失返回 None",
            comparability_requirements="同统计口径",
            calculation_version="metric_v1.0",
        ),
        MetricDefinition(
            metric_id="hosp_avg_los",
            metric_name="平均住院日",
            metric_category="hospital_overall",
            description="出院患者总住院天数除以出院人次（加权均值，严禁对子均值简单平均）。",
            formula="SUM(los_days) / COUNT(cases)",
            unit="days",
            aggregation_method="weighted_mean_decimal",
            source="drg_intel_cases / department_metrics",
            applicable_scope=["all_hospital", "single_department", "drg_group"],
            supported_dimensions=["month", "department", "drg_code"],
            time_granularity=["month", "quarter"],
            comparison_methods=["yoy", "mom"],
            data_quality_requirements="分母 > 0 且住院日非负",
            missing_data_policy="分母为 0 返回 None",
            comparability_requirements="跨病组比较需考虑病例复杂度结构",
            calculation_version="metric_v1.0",
        ),
        MetricDefinition(
            metric_id="hosp_bed_occupancy_rate",
            metric_name="床位使用率",
            metric_category="hospital_overall",
            description="实际占用总床日数占实际开放总床日数的百分比。",
            formula="SUM(occupied_bed_days) / SUM(open_bed_days) * 100",
            unit="pct",
            aggregation_method="weighted_ratio_decimal",
            source="departments.open_beds + inpatient_days",
            applicable_scope=["all_hospital", "single_department"],
            supported_dimensions=["month", "department"],
            time_granularity=["month"],
            comparison_methods=["yoy", "mom"],
            data_quality_requirements="开放床位数 > 0",
            missing_data_policy="开放床位缺失或为 0 返回 None",
            comparability_requirements="同统计天数",
            calculation_version="metric_v1.0",
        ),
        # B. 收入和费用指标
        MetricDefinition(
            metric_id="cost_total_actual",
            metric_name="实际医疗总费用",
            metric_category="revenue_and_cost",
            description="病例费用明细全口径汇总金额（精确 Decimal 对账）。",
            formula="SUM(drg_intel_expense_items.raw_amount)",
            unit="yuan",
            aggregation_method="sum_decimal",
            source="drg_intel_expense_items / drg_intel_settlements",
            applicable_scope=["all_hospital", "single_department", "drg_group"],
            supported_dimensions=["month", "department", "drg_code", "expense_category"],
            time_granularity=["month"],
            comparison_methods=["yoy", "mom"],
            data_quality_requirements="明细之和与结算总费用误差 0.00 元",
            missing_data_policy="缺失返回 None",
            comparability_requirements="同费用分类规则版本",
            calculation_version="calc_v1.1_decimal",
        ),
        MetricDefinition(
            metric_id="cost_avg_per_case",
            metric_name="次均住院费用",
            metric_category="revenue_and_cost",
            description="有效病例实际医疗总费用除以有效病例数。",
            formula="SUM(actual_total_cost) / COUNT(valid_cases)",
            unit="yuan",
            aggregation_method="weighted_mean_decimal",
            source="drg_intel_settlements",
            applicable_scope=["all_hospital", "single_department", "drg_group"],
            supported_dimensions=["month", "department", "drg_code"],
            time_granularity=["month"],
            comparison_methods=["yoy", "mom"],
            data_quality_requirements="分母 > 0",
            missing_data_policy="无有效病例返回 None",
            comparability_requirements="同 DRG 及同复杂度分层",
            calculation_version="calc_v1.1_decimal",
        ),
        MetricDefinition(
            metric_id="cost_category_share_pct",
            metric_name="费用结构占比",
            metric_category="revenue_and_cost",
            description="8 大官方费用类别各自金额占实际医疗总费用的百分比。",
            formula="SUM(category_amount) / SUM(actual_total_cost) * 100",
            unit="pct",
            aggregation_method="weighted_ratio_decimal",
            source="drg_intel_expense_items + drg_intel_expense_categories",
            applicable_scope=["all_hospital", "single_department", "drg_group"],
            supported_dimensions=["month", "department", "drg_code", "expense_category"],
            time_granularity=["month"],
            comparison_methods=["mom"],
            data_quality_requirements="总费用 > 0，保留 CAT_OTHER 桶",
            missing_data_policy="总费用为 0 返回 None",
            comparability_requirements="同 expense_cat_v1.0 分类口径",
            calculation_version="expense_cat_v1.0",
        ),
        # C. DRG 经营指标（复用既有 Task 04.2.1–04.2.5）
        MetricDefinition(
            metric_id="drg_settled_balance",
            metric_name="DRG 已结算收支差额",
            metric_category="drg_operation",
            description="已结算且拨付与费用均有效病例的 DRG 拨付减实际总费用（复用 Stage B 口径）。",
            formula="SUM(drg_payable - actual_total_cost) WHERE settled AND valid",
            unit="yuan",
            aggregation_method="sum_decimal",
            source="drg_intel_settlements",
            applicable_scope=["all_hospital", "single_department", "drg_group"],
            supported_dimensions=["month", "drg_version", "drg_code"],
            time_granularity=["month"],
            comparison_methods=["mom"],
            data_quality_requirements="区分 missing_payable 与 zero_payable",
            missing_data_policy="无有效已结算病例返回 None",
            comparability_requirements="按 (drg_version, drg_code) 聚合",
            calculation_version="demo_high_complexity_pressure_v1.2",
        ),
        MetricDefinition(
            metric_id="drg_high_complexity_ratio_pct",
            metric_name="DRG 高复杂度病例占比（A 口径）",
            metric_category="drg_operation",
            description="高复杂度病例占已判定复杂度病例（high+medium+low）的百分比。",
            formula="high / (high + medium + low) * 100",
            unit="pct",
            aggregation_method="weighted_ratio_decimal",
            source="drg_intel_clinical_profiles + complexity_service",
            applicable_scope=["all_hospital", "single_department", "drg_group"],
            supported_dimensions=["month", "drg_version", "drg_code"],
            time_granularity=["month"],
            comparison_methods=["mom"],
            data_quality_requirements="undetermined 不进入分子分母",
            missing_data_policy="全 undetermined 返回 None，严禁返回 0%",
            comparability_requirements="复用 demo_complexity_v1.1",
            calculation_version="demo_high_complexity_pressure_v1.2",
        ),
        MetricDefinition(
            metric_id="drg_opportunity_priority_score",
            metric_name="A 类同层可比费用机会优先级评分",
            metric_category="drg_operation",
            description="基于未舍入 Decimal 的四维综合排序分（0~100，仅演示排序参数）。",
            formula="cost_gap_score(35) + scale_score(25) + dispersion_score(20) + concentration_score(20)",
            unit="score",
            aggregation_method="custom_decimal",
            source="opportunity_service.score_comparable_cost_opportunity",
            applicable_scope=["all_hospital", "single_department", "comparison_stratum"],
            supported_dimensions=["month", "drg_version", "drg_code", "comparison_stratum_key"],
            time_granularity=["month"],
            comparison_methods=["rank_within_scope"],
            data_quality_requirements="四维均可计算且样本量 >= 5",
            missing_data_policy="任一维度不可计算返回 None（不补分、不归一化）",
            comparability_requirements="同 comparison_stratum_key 内可比",
            calculation_version="demo_opportunity_v1.2",
        ),
        MetricDefinition(
            metric_id="drg_data_quality_blocker_groups",
            metric_name="C1 数据质量阻断病组数",
            metric_category="drg_operation",
            description="至少命中六类数据质量阻断原因之一的去重 DRG 病组数量。",
            formula="COUNT(DISTINCT (drg_version, drg_code) WHERE is_blocked)",
            unit="groups",
            aggregation_method="count_distinct",
            source="opportunity_service.identify_data_quality_blockers",
            applicable_scope=["all_hospital", "single_department"],
            supported_dimensions=["month", "drg_version", "drg_code"],
            time_granularity=["month"],
            comparison_methods=["mom"],
            data_quality_requirements="CAT_OTHER 不计入 unmapped_expense",
            missing_data_policy="无阻断返回 0",
            comparability_requirements="与 C2 样本不足独立共存",
            calculation_version="demo_data_quality_blocker_v1.2",
        ),
        # D. 科室经营指标
        MetricDefinition(
            metric_id="dept_case_volume",
            metric_name="科室出院病例数",
            metric_category="department_operation",
            description="指定科室统计周期内的出院病例总数。",
            formula="COUNT(DISTINCT case_id)",
            unit="cases",
            aggregation_method="count_distinct",
            source="drg_intel_cases",
            applicable_scope=["single_department", "multi_department"],
            supported_dimensions=["month", "department"],
            time_granularity=["month"],
            comparison_methods=["yoy", "mom"],
            data_quality_requirements="case_id 唯一且科室归属完整",
            missing_data_policy="无病例返回 0",
            comparability_requirements="科室权限隔离受控",
            calculation_version="metric_v1.0",
        ),
        # E. 外部环境关联指标（预留，当前数据源尚不支持真实接入）
        MetricDefinition(
            metric_id="ext_event_period_volume_delta",
            metric_name="外部事件期间业务量变化",
            metric_category="external_environment",
            description="外部事件发生窗口期与对照期医院业务量的统计差异（预留，尚无真实 Trace 数据源）。",
            formula="observed_event_period_volume - reference_period_volume",
            unit="visits",
            aggregation_method="delta_decimal",
            source="external_events + monthly_metrics (reserved)",
            applicable_scope=["all_hospital", "single_department"],
            supported_dimensions=["region_code", "event_type", "department"],
            time_granularity=["day", "week", "month"],
            comparison_methods=["historical_same_period", "pre_post_window"],
            data_quality_requirements="外部事件时间窗与业务周期精确对齐",
            missing_data_policy="缺少有效对照或外部事件时返回 None",
            comparability_requirements="时间相关不等于因果关系",
            calculation_version="ext_metric_v1.0_reserved",
            is_supported=False,
        ),
        # F. 改善效果指标
        MetricDefinition(
            metric_id="imp_metric_delta_ratio_pct",
            metric_name="改善观察期指标变化率",
            metric_category="improvement_effect",
            description="改善观察值相对改善前基线的百分比变化（非因果证明）。",
            formula="(observed_value - baseline_value) / ABS(baseline_value) * 100",
            unit="pct",
            aggregation_method="ratio_decimal",
            source="improvement_tracking",
            applicable_scope=["all_hospital", "single_department", "multi_department"],
            supported_dimensions=["improvement_id", "metric_id", "period"],
            time_granularity=["month", "quarter"],
            comparison_methods=["baseline_vs_observation"],
            data_quality_requirements="基线与观察值均有效且基线 != 0",
            missing_data_policy="基线为 0 或任一值缺失返回 None",
            comparability_requirements="需满足可比性校验，否则标记 not_comparable",
            calculation_version="imp_v1.0",
        ),
    ]
    for m in defaults:
        reg.register(m)
    return reg


DEFAULT_METRIC_REGISTRY = _build_default_registry()
