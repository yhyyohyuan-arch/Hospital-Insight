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

## 二、Windows PowerShell 快速启动

### 方式一：一键启动（推荐）
```powershell
cd "c:\Users\16736\Desktop\管理\Hospital-Insight"
.\start-dev.ps1
```

### 方式二：分步手动启动
**1. 启动后端（端口 `8000`）**
```powershell
cd "c:\Users\16736\Desktop\管理\Hospital-Insight\backend"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

**2. 启动前端（端口 `5173`）**
```powershell
cd "c:\Users\16736\Desktop\管理\Hospital-Insight\frontend"
npm run dev
```

- **前端访问地址**：`http://127.0.0.1:5173`
- **后端健康检查**：`http://127.0.0.1:8000/health`
- **后端 OpenAPI 文档**：`http://127.0.0.1:8000/docs`

### 切换至 PostgreSQL（当 Docker/WSL 或医院原生 PostgreSQL 就绪时）
1. 复制 `.env.example` 为 `.env`
2. 取消注释 `DATABASE_URL=postgresql+psycopg://hospital_insight:hospital_insight_dev@127.0.0.1:5432/hospital_insight`
3. 启动 PostgreSQL：`docker compose up -d`
4. 重启后端，系统将自动建表并初始化基础字典与 DEMO 数据

---

## 三、初始手动登录测试账号（登录页严禁暴露，仅记录于此文档）

| 账号 | 密码 | 角色 | 权限与数据范围说明 |
| --- | --- | --- | --- |
| `admin` | `Admin@2026` | 系统管理员 | 全部模块、用户管理、审计日志、阈值与清洗规则配置 |
| `dean` | `Dean@2026` | 院长 | 全院所有分析模块只读查看 |
| `ops` | `Ops@2026` | 运营主管 | 全院数据导入/清洗/映射配置、阈值配置与全院分析 |
| `director_w2` | `Dept@2026` | 科主任 | **行级科室数据隔离**：仅可查看所属科室（`外二科`）数据，跨科请求返回 `403` |
| `auditor` | `Audit@2026` | 职能核查员 | 全院 DRG、费用明细、医保五合理核查与数据质量查看 |

---

## 四、运行自动化测试

```powershell
cd "c:\Users\16736\Desktop\管理\Hospital-Insight"
.\backend\.venv\Scripts\pytest.exe tests\test_api.py -v
```
