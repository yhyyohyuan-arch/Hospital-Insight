# Hospital Insight 改进闭环追踪模型 (`improvement_tracking_model.md`)

- **代码实现**: `backend/app/modules/improvement_tracking/schemas.py`

## 1. 三层实体模型

1. `ImprovementCase`: 关联 `source_analysis_id`（及可选 `source_brief_id`）、`target_metric_id`、`improvement_direction`（`lower_is_better` / `higher_is_better`）、`department_scope` 与 `owner_role`。
2. `ImprovementBaseline`: 冻结的改进前基线快照（`Decimal` `baseline_value`、`unit`、`sample_size`、`data_quality`）。
3. `ImprovementObservation`: 改进后观察记录，强制附带 `non_causal_note`（明确声明仅代表前后对比相关性，不构成因果归因证明）。

## 2. 非因果评估引擎 (`evaluate_improvement_observation`)

- **单位不一致** -> `not_comparable`（`delta_value=None`, `confidence=not_evaluated`）。
- **样本量不足（默认 `< 10`）或数据质量缺失/不足** -> `inconclusive`（`confidence=low`）。
- **变化幅度在中性带内（默认 `<= 2%`）** -> `unchanged`。
- **超出中性带** -> 依据 `improvement_direction` 判定 `improved` 或 `worsened`，`delta_value` 与 `delta_ratio` 统一使用 `Decimal` 四位小数 `ROUND_HALF_UP`。
