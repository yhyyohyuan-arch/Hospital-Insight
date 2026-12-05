# Hospital Insight 统一证据链标准 (`evidence_standard.md`)

- **代码实现**: `backend/app/modules/analysis_core/schemas.py` (`EvidenceRecord`)

## 1. 证据来源类型 (`EvidenceSourceType`)

`internal_metric` | `drg_analysis` | `external_event` | `historical_comparison` | `improvement_observation` | `data_quality`

## 2. 精度与质量护栏

1. **指标与单位一致性**: `metric_id` 必须在 `DEFAULT_METRIC_REGISTRY` 中存在，且 `unit` 必须与指标注册表完全一致。
2. **Decimal 有限值校验**: `observed_value`、`reference_value`、`delta_value`、`delta_ratio` 均使用 `Decimal`，拒绝 `NaN`/`Infinity`。
3. **置信度降级护栏**: 当 `data_quality_status` 为 `missing`、`invalid`、`insufficient_sample` 或 `not_comparable` 时，禁止将 `confidence` 标记为 `high`。
4. **可追溯性**: 必须提供 `source_module`、`source_record_ref`、`calculation_method`、`calculation_version` 与 `limitations`。
