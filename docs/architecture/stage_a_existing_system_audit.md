# Hospital Insight Stage A — 现有系统审计报告

- **审计基线**: `91544d5f946089a60ee0a6bfaf437723a71fd6ac` (`feat(drg): deliver opportunity analysis dashboard`)
- **审计性质**: 只读核验（不修改任何既有模块、数据库 Schema 或演示数据）

## 1. 技术栈与模块现状

- **前端**: React 18 + TypeScript + Vite (`frontend/`)，包含 `AppLayout.tsx`（已修复右侧侧边栏独立滚动）、`DrgIntelligenceCockpitPage.tsx`、`OpportunitiesPanel.tsx` 等。
- **后端**: FastAPI + SQLAlchemy + SQLite (`backend/app/`)，既有 14 个业务模块：`ai`, `anomaly`, `clinical_pathway`, `dashboard`, `data_processing`, `data_quality`, `department_analytics`, `drg`, `drg_intelligence`, `his`, `indicators`, `insurance_audit`, `reporting`, `tcm`。
- **数据层**: `data/hospital_insight.db`（600 例 `DEMO_ONLY` 模拟病例、24 个 DRG 组、8,525 条费用明细）。

## 2. RBAC 与科室权限边界（关键事实）

- 现有 5 类角色：`super_admin`, `dean`, `ops_manager`, `dept_director`, `compliance_auditor`。
- `User.department_id` 为**单科室**字段；`resolve_department_scope(user, requested_department_id)` 强制 `dept_director` 单科隔离（跨科请求返回 HTTP 403）。
- **Stage A 结论**: 统一分析结果中的 `DepartmentScopeRef` 支持 `all_hospital`、`single_department`、`multi_department`、`unknown` 四种统计归属描述，但**绝不虚构多科室用户授权表**；真实权限仍完全沿用 `resolve_department_scope`。

## 3. 非侵入式集成策略

- Stage A 新增 4 个独立契约包：`analysis_core`、`executive_brief`、`external_events`、`improvement_tracking`，与既有 14 个模块零命名冲突。
- 通过 `adapt_drg_class_a_to_analysis_result` 非侵入式适配既有 Task 04.2.5 DRG 机会输出，不改动 `drg_intelligence` 算法与路由。
