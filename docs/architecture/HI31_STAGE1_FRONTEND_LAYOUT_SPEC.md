# HI 3.1 Stage 1 前端架构规范：`AppLayout` 滚动壳体与 `SplitWorkbench` 边界规范

- **文档版本**：`hi31_frontend_layout_spec_v1.0`
- **适用阶段**：Stage 1 规范冻结 → Stage 2 异常发现中心首次原型落地 → Stage 7 全站约 20 个页面平滑推广
- **本阶段边界**：本规范为 Stage 1 架构基线，**不在 Stage 1 修改现有 `AppLayout.tsx` 或既有 20 个业务页面**。

---

## 一、现状审查与根因定位（基于 `frontend/src/components/AppLayout.tsx`）

1. **现有结构**：
   - 外层 `<Layout style={{ minHeight: '100vh' }}>` 使用窗口级 `window` 滚动。
   - 左侧 `<Sider>` 宽度 `236px`（折叠态 `80px`），采用 `position: sticky; top: 0; height: 100vh; overflowY: auto`。
   - 顶部 `<Header>` 最小高度 `64px`，采用 `position: sticky; top: 0; zIndex: 10`。
   - `<Content>` 直接承载 `<Outlet />`，无固定高度壳体，导致页面级内容撑开 `window`。
2. **根因**：
   - 当业务页面采用“左侧主工作区 + 右侧工具栏/详情抽屉”双栏布局时，由于外层共享 `window` 滚动，左侧长列表滚动会连带推动右侧工具栏随页面整体滚动，破坏对照阅读与操作稳定性。

---

## 二、页面整体滚动容器与区域边界

| 区域 | 定位与高度约束 | 滚动归属 | 宽度约束 |
| :--- | :--- | :--- | :--- |
| **外层壳体 (`AppLayout`)** | 启用工作台模式时锁定 `height: 100vh; overflow: hidden`；传统页面保持 `minHeight: 100vh` | 外层禁止出现双滚动条 | `100vw`（无横向溢出 `overflow-x: hidden`） |
| **左侧导航 (`Sider`)** | `height: 100vh; flex-shrink: 0` | 独立 `overflow-y: auto` | 展开 `236px`，折叠 `80px` |
| **顶部栏 (`Header`)** | `height: 64px; flex-shrink: 0`（窄屏允许 `min-height: 64px`） | 无滚动 | 占满右侧主列 `100%` |
| **主内容壳体 (`Content`)** | `flex: 1; min-height: 0; display: flex; flex-direction: column` | 传统页面 `overflow-y: auto`；`SplitWorkbench` 页面 `overflow: hidden`（交由子栏独立滚动） | `min-width: 0`（防止 Flex 子项撑破） |

---

## 三、`SplitWorkbench` 组件职责与接口规范（Stage 2 实施契约）

### 1. 组件职责
- 承接“左侧主分析/列表区 + 右侧固定/独立滚动辅助工具栏或详情面板”的双栏工作台。
- 严格隔离左右两栏的垂直滚动事件，确保左侧滚动时右侧工具栏纹丝不动，反之亦然。

### 2. TypeScript Props 契约

```ts
export interface SplitWorkbenchProps {
  /** 顶部工具/筛选条（可选，固定不随主区滚动） */
  toolbar?: React.ReactNode;
  /** 左侧主工作区内容（独立 overflow-y: auto） */
  main: React.ReactNode;
  /** 右侧辅助/工具/详情栏内容（独立 overflow-y: auto） */
  aside: React.ReactNode;
  /** 右侧栏宽度（桌面端），默认 360px，允许范围 320px ~ 440px */
  asideWidth?: number;
  /** 是否允许折叠右侧栏，默认 true */
  collapsible?: boolean;
  /** 窄视口降级断点，默认 1024px */
  collapseBreakpoint?: number;
}
```

### 3. 布局与滚动边界
- 容器：`display: flex; flex: 1; min-height: 0; overflow: hidden;`
- 左侧 `main`：`flex: 1; min-width: 0; min-height: 0; overflow-y: auto; padding: 16px 20px;`
- 右侧 `aside`：`width: asideWidth (320~440px); flex-shrink: 0; min-height: 0; overflow-y: auto; border-left: 1px solid #e6eff4; background: #ffffff;`
- **关键 CSS 约束**：所有 Flex 祖先链路必须显式声明 `min-height: 0`，否则浏览器不会截断子容器高度，`overflow-y: auto` 将失效。

---

## 四、窄视口降级策略

| 视口宽度 | 布局策略 | 滚动行为 |
| :--- | :--- | :--- |
| `>= 1280px`（标准桌面 `1440x900`） | 左右并排分栏，`Sider` 展开（`236px`），`aside` 固定 `360px` | 左栏与右栏各自独立 `overflow-y: auto` |
| `1024px ~ 1279px`（紧凑桌面 `1024x768`） | `Sider` 自动折叠（`80px`），`aside` 收窄至 `320px` 或支持一键折叠 | 左栏与右栏保持独立滚动，0 横向溢出 |
| `< 1024px`（窄屏/平板） | `aside` 降级为 Ant Design `<Drawer placement="right" width="min(92vw, 400px)" />` | 主区占满 `100%` 宽度，右侧辅助栏按需抽屉唤起 |

---

## 五、与既有约 20 个页面的兼容与分阶段推广策略

1. **零侵入兼容**：
   - `AppLayout` 保留默认传统滚动模式，现有约 20 个页面无需任何改动即可保持 100% 原有行为。
   - 通过路由元信息或页面级壳体标志（`workbenchMode`）按需启用 `100vh` 锁定壳体。
2. **Stage 2 首次落地**：
   - 在新开发的“异常发现中心”页面首次引入 `<SplitWorkbench />`，并在 `1440x900` 与 `1024x768` 视口下执行自动化滚动锁定验证。
3. **Stage 7 全站推广**：
   - 将已验证的 `<SplitWorkbench />` 平滑推广至 DRG Intelligence、合规中心、版本迁移中心等高密度分析页面，并完成全站回归验收。
