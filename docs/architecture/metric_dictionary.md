# Hospital Insight 统一经营指标字典 (`metric_dictionary.md`)

- **代码实现**: `backend/app/modules/analysis_core/metric_registry.py`
- **注册表特性**: `MetricDefinition` 为只读（frozen）模型；`MetricRegistry` 禁止重复注册与覆盖，未知 `metric_id` 抛出 `KeyError`。

## 1. 指标分类与支持状态

`DEFAULT_METRIC_REGISTRY` 覆盖医院整体经营、科室经营、费用结构、DRG 运营与机会分析、数据质量、外部事件关联等类别（共 16+ 项标准指标），并显式区分：
- `is_supported = True`: 当前本地数据库已有数据支撑的指标（均标注 `demo_only = True`）。
- `is_supported = False`: 预留的外部事件关联等指标，防止在数据源未接入前被误用。

## 2. 强约束字段

每个 `MetricDefinition` 必须声明：`metric_id`、`metric_name`、`metric_category`、`formula`、`unit`、`aggregation_method`、`source`、`data_quality_requirements`、`missing_data_policy`（缺失返回 `None`，禁止补 0）、`comparability_requirements`、`calculation_version`、`is_supported`、`demo_only`。
