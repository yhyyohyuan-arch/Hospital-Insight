# Hospital Insight 统一分析结果标准 (`analysis_result_standard.md`)

- **代码实现**: `backend/app/modules/analysis_core/schemas.py`、`enums.py`
- **前端类型**: `frontend/src/types/analysisCore.ts`

## 1. 核心状态枚举

- `AnalysisResultStatus`: `available` | `partial` | `insufficient_data` | `not_comparable` | `blocked` | `unavailable`
- `FindingLevel`: `fact` | `statistical_association` | `hypothesis` | `interpretation` | `unknown`
- `DataQualityStatus`: `complete` | `partial` | `missing` | `invalid` | `insufficient_sample` | `not_comparable` | `unknown`

## 2. 强校验不变量

1. `department_scope` 与 `department_ids`/`department_names` 必须严格一致（`single_department` 恰有 1 个、`multi_department` 至少 2 个、`unknown` 不得残留部分科室列表）。
2. `metric_ids` 中的每一项必须已在 `DEFAULT_METRIC_REGISTRY` 注册。
3. 当 `result_status == available` 时，`evidence_refs` 不能为空。
4. 默认保留 `demo_only = True` 声明。

## 3. 非侵入式 DRG 适配

`adapt_drg_class_a_to_analysis_result(opp_item, analysis_period)` 将 Task 04.2.5 Stage A 机会项映射为标准 `AnalysisResult`，不修改任何 DRG 原有算法或接口。
