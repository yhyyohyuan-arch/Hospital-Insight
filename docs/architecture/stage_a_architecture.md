# Hospital Insight 下一完整版本 Stage A 总体架构 (`stage_a_architecture.md`)

## 1. 目标与范围

Stage A 为后续五大业务模块（经营驾驶舱升级、管理简报、智能经营分析、外部事件关联、改进闭环追踪）建立统一、强类型、可测试、非侵入的契约与指标底座。

## 2. 模块分层

| 模块路径 | 职责 | 实施状态 |
| :--- | :--- | :--- |
| `backend/app/modules/analysis_core/` | 统一枚举、指标注册表、分析结果、证据链、DRG 非侵入适配 | 已实现并测试 |
| `backend/app/modules/executive_brief/` | 管理简报契约、状态机、去重键、确定性排序 | 已实现并测试 |
| `backend/app/modules/external_events/` | Trace 外部事件契约、去重、版本与更正规则 | 已实现并测试 |
| `backend/app/modules/improvement_tracking/` | 改进案例/基线/观察模型、非因果效果评估 | 已实现并测试 |
| `frontend/src/types/analysisCore.ts` | 前端共享 TypeScript 契约类型 | 已实现并通过 `tsc`/Vite 构建 |

## 3. 明确未纳入 Stage A 的内容（留待 Stage B–G）

- 数据库表结构变更与持久化迁移（Stage A 零 DB 变更）。
- 新增业务 API 路由与前端完整页面（Stage A 零路由/页面改动）。
- Trace 实时数据拉取与真实生产数据源接入。
