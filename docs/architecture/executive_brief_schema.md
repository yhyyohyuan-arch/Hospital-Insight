# Hospital Insight 管理简报契约规范 (`executive_brief_schema.md`)

- **代码实现**: `backend/app/modules/executive_brief/schemas.py`

## 1. 简报类型与重要性/置信度分离

- `BriefType`: `risk_alert` | `opportunity_highlight` | `cost_anomaly` | `external_correlation` | `improvement_update` | `data_quality_warning`
- 明确分离 `importance`（`critical`/`high`/`medium`/`low`）与 `confidence`（`high`/`medium`/`low`/`not_evaluated`），避免将高重要性低置信度事项误判为确定结论。

## 2. 生命周期状态机 (`ALLOWED_LIFECYCLE_TRANSITIONS`)

- `new` -> `viewed` | `acknowledged` | `converted_to_case` | `dismissed` | `expired`
- `viewed` -> `acknowledged` | `converted_to_case` | `dismissed` | `expired`
- `acknowledged` -> `converted_to_case` | `dismissed` | `expired`
- 终态（不可逆转）：`converted_to_case`、`dismissed`、`expired`

## 3. 去重与可解释确定性排序

- **去重键**: `build_brief_dedup_key(source_analysis_id, brief_type)` -> `"{source_analysis_id}::{brief_type}"`。
- **确定性排序**: `compute_brief_rank_score` 按 `importance + lifecycle + confidence` 输出可解释分值与说明字符串；`rank_executive_briefs` 按分值降序、创建时间降序、`brief_id` 升序稳定排序。
