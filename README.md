# Hospital Insight · 医院经营分析与 DRG 精细化运营管理平台

**当前版本**：`v0.1.0`  
**核心定位**：面向医院管理者（院长、运营主管、科主任、医保/病案核查人员）的客观经营分析与 DRG 精细化运营辅助平台。

> **核心产品铁律**
> 1. **数字由程序确定性计算**：严禁将任何统计、同比、环比、盈亏计算交给大模型。
> 2. **结论可追溯**：每个指标可查口径卡与原始批次；每个 DRG/合规结论可追溯至完整病案号与费用明细。
> 3. **客观无建议红线**：当前版本**不自动输出管理或诊疗建议**；所有 AI 解释与建议位均已预留标准接口，待独立质量验证平台 **TraceLens** 完成并接入后启用。
> 4. **隐私与合规边界**：严禁入库患者姓名、身份证号、手机号等 PII；缺少医嘱/病程的医保核查维度严格标注“无法判断（缺少医嘱/病程数据）”。

---

## 一、技术栈与项目结构

- **前端**：React 18 + TypeScript + Vite + Ant Design 5 + ECharts 5
- **后端**：Python 3.12 (`uv`) + FastAPI + Pydantic v2 + SQLAlchemy 2.0 + Alembic + Pandas + openpyxl
- **数据库**：默认高兼容本地 **SQLite**（零依赖启动），支持通过 `.env` 一键切换 **PostgreSQL 16**（已附 `docker-compose.yml`）
- **安全与权限**：JWT 鉴权 + bcrypt 密码哈希 + 5 角色 RBAC + 科主任行级科室数据隔离 + 操作审计日志

```text
Hospital-Insight/
├── backend/
│   ├── app/
│   │   ├── api/                 # auth, dashboard, data_center, drg, insurance_audit, tcm, system
│   │   ├── core/                # config, database, security (JWT/RBAC/Audit)
│   │   ├── models/              # SQLAlchemy 2.0 分层模型（汇总层 + 去标识化病例/费用层 + 预留表）
│   │   ├── modules/
│   │   │   ├── dashboard/       # 8 大核心指标、日/周/月/年聚合与异常引擎
│   │   │   ├── data_processing/ # 14 科室模拟数据生成器 + 3 套 Excel 模板与映射清洗引擎
│   │   │   ├── drg/             # DRG 六步法、多病例横向对比、单病例费用拆解
│   │   │   ├── insurance_audit/ # 医保五合理确定性规则核查引擎
│   │   │   ├── tcm/             # 中医特色运营、40% 政策核查与 DRG 3.0 模拟
│   │   │   ├── clinical_pathway/# 预留接口
│   │   │   ├── his/             # HISAdapter 只读抽象接口（Mock 占位）
│   │   │   ├── reporting/       # ReportGenerator & DingTalkNotifier 预留接口
│   │   │   └── ai/              # AIProvider, AnalysisReportGenerator, TraceLensClient 预留接口
│   │   └── main.py
│   ├── alembic/ & alembic.ini
│   ├── pyproject.toml
│   └── requirements.txt
├── frontend/                    # React + TypeScript + Vite + Ant Design + ECharts
├── data/                        # 本地 SQLite 数据库与上传暂存目录（已加入 .gitignore）
├── tests/                       # pytest 全链路自动化测试
├── docker-compose.yml           # PostgreSQL 16 容器编排
├── .env.example
└── start-dev.ps1                # Windows PowerShell 一键启动脚本
```

---

## 二、快速启动（任何人克隆后即可完整运行）

### 方式一：Docker Compose 一键启动（推荐，Windows / macOS / Linux 通用）
```bash
git clone https://github.com/yhyyohyuan-arch/Hospital-Insight.git
cd Hospital-Insight
docker compose up -d --build
```
启动完成后打开浏览器访问：
- **前端界面**：`http://127.0.0.1:5174`
- **后端健康检查**：`http://127.0.0.1:8002/health`
- **后端 OpenAPI 文档**：`http://127.0.0.1:8002/docs`

> 可选：如需启用 **Qwen 多工作表智能导入分流**，复制 `.env.example` 为 `.env` 并填入 `QWEN_API_KEY` 后重新执行 `docker compose up -d`。不填密钥也会自动走确定性规则分流。

### 方式二：本地开发启动（零依赖 SQLite）
**1. 启动后端（端口 `8001`）**
```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate  |  macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8001 --reload
```

**2. 启动前端（端口 `5173`）**
```bash
cd frontend
npm install
npm run dev
```

- **前端访问地址**：`http://127.0.0.1:5173`
- **后端健康检查**：`http://127.0.0.1:8001/health`
- **后端 OpenAPI 文档**：`http://127.0.0.1:8001/docs`

---

## 三、初始登录账号

| 账号 | 密码 | 角色 | 权限与数据范围说明 |
| --- | --- | --- | --- |
| `1` | `88888888` | 系统管理员 | 全部模块、用户管理、数据导入、阈值与清洗规则配置 |
| `admin` | `Admin@2026` | 系统管理员 | 全部模块、用户管理、审计日志、阈值与清洗规则配置 |
| `dean` | `Dean@2026` | 院长 | 全院所有分析模块只读查看 |
| `ops` | `Ops@2026` | 运营主管 | 全院数据导入/清洗/映射配置、阈值配置与全院分析 |
| `director_w2` | `Dept@2026` | 科主任 | **行级科室数据隔离**：仅可查看所属科室（`外二科`）数据，跨科请求返回 `403` |
| `auditor` | `Audit@2026` | 职能核查员 | 全院 DRG、费用明细、医保五合理核查与数据质量查看 |

---

## 四、核心功能亮点

- **医院经营驾驶舱 & 近 7 天节令/外部环境预警**：全院核心指标、收入/费用/结余趋势，自动识别临近春节返乡出院、春耕/秋收农忙、冬春季流感高发对入院/出院量的历年实测影响。
- **智能经营分析 / 异常发现 / 多维归因 / 改进追踪 / 预测模拟**：统一可比口径分析、证据链追溯与整改闭环。
- **DRG 智能分析 / 六步法 / 医保五合理 / DRG 2.0-3.0 对比迁移**：单病例盈亏拆解、费用占比与分组迁移评估。
- **Qwen 智能多表数据导入**：支持拖拽多工作表医院 Excel（自动识别表头、过滤合计行、自动建档新科室、`万元` 自动换算 `元`），自动分流至经营日报、DRG 结算明细与病例费用明细。
- **TraceLens 外部事件契约 v1**：独立解耦的 HTTP/JSON 外部事件接收与三层对照关联分析。

---

## 五、运行自动化测试

```bash
pytest tests/ -q
```
