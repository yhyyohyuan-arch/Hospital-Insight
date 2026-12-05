# Trace 外部事件集成契约 (`trace_external_event_contract.md`)

- **代码实现**: `backend/app/modules/external_events/schemas.py`
- **边界声明**: 仅定义 Hospital Insight 消费侧契约，**不复制**任何 Trace 项目源码。

## 1. 事件模型与枚举

- `ExternalEventType`: `weather_extreme` | `epidemic_surge` | `public_holiday` | `policy_change` | `traffic_disruption` | `major_public_event`
- `ExternalEventStatus`: `forecast` | `observed` | `cancelled`
- `CorrectionStatus`: `original` | `corrected` | `retracted`

## 2. 校验、去重与版本更新规则

1. **时间区间校验**: 强制 `end_time >= start_time`。
2. **Demo 与生产隔离**: `demo_only=True` 不得声明 `source_system='trace_prod'`；`demo_only=False` 不得使用含 `demo` 的 `source_system`。
3. **稳定去重键**: `build_event_dedup_key(source_system, source_event_id, event_type, region_code, start_time)`，**不依赖**易变的 `event_name`。
4. **版本递增与不可逆护栏**: `apply_event_update` 每次更新自动 `version + 1`；禁止将 `observed` 降级回 `forecast`；禁止更新已 `retracted` 事件。
