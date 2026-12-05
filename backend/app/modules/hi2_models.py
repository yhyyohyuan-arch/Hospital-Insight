"""Hospital Insight 2.0 additive SQLite persistence models & DEMO_ONLY seeder.

Strictly additive (CREATE TABLE IF NOT EXISTS): never alters existing 29 tables.
Provides durable SQLite storage for:
- Module 03: Budget & Targets (hi2_budget_targets)
- Module 08: Improvement Tracking (hi2_improvement_cases, hi2_improvement_baselines, hi2_improvement_observations)
- Module 09: Executive Brief dual-state persistence (hi2_brief_business_states, hi2_brief_user_reads)
- Module 11: Hospital Management Knowledge Base (hi2_knowledge_articles)
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import Boolean, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.database import Base


class Hi2BudgetTarget(Base):
    __tablename__ = "hi2_budget_targets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    target_code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    period_type: Mapped[str] = mapped_column(String(16), nullable=False)  # annual | quarterly | monthly
    period_label: Mapped[str] = mapped_column(String(16), nullable=False)  # e.g. 2026-11 or 2026
    department_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    metric_id: Mapped[str] = mapped_column(String(64), nullable=False)
    target_value: Mapped[str] = mapped_column(String(32), nullable=False)  # Decimal string
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    demo_only: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)


class Hi2BriefBusinessState(Base):
    __tablename__ = "hi2_brief_business_states"

    brief_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    business_status: Mapped[str] = mapped_column(String(32), nullable=False)
    converted_case_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)


class Hi2BriefUserRead(Base):
    __tablename__ = "hi2_brief_user_reads"
    __table_args__ = (UniqueConstraint("user_id", "brief_id", name="uq_hi2_brief_user_read"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    brief_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    user_read_status: Mapped[str] = mapped_column(String(32), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)


class Hi2ImprovementCaseRow(Base):
    __tablename__ = "hi2_improvement_cases"

    case_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    source_analysis_id: Mapped[str] = mapped_column(String(128), nullable=False)
    source_brief_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    target_metric_id: Mapped[str] = mapped_column(String(64), nullable=False)
    improvement_direction: Mapped[str] = mapped_column(String(32), nullable=False)
    department_scope: Mapped[str] = mapped_column(String(32), nullable=False)
    department_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    department_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    owner_role: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    demo_only: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)


class Hi2ImprovementBaselineRow(Base):
    __tablename__ = "hi2_improvement_baselines"

    baseline_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    case_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    metric_id: Mapped[str] = mapped_column(String(64), nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    window_label: Mapped[str] = mapped_column(String(32), nullable=False)
    baseline_value: Mapped[str] = mapped_column(String(32), nullable=False)
    sample_size: Mapped[int] = mapped_column(Integer, nullable=False)
    data_quality: Mapped[str] = mapped_column(String(32), nullable=False)
    captured_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)


class Hi2ImprovementObservationRow(Base):
    __tablename__ = "hi2_improvement_observations"

    observation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    case_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    baseline_id: Mapped[str] = mapped_column(String(64), nullable=False)
    metric_id: Mapped[str] = mapped_column(String(64), nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    window_label: Mapped[str] = mapped_column(String(32), nullable=False)
    observed_value: Mapped[str] = mapped_column(String(32), nullable=False)
    sample_size: Mapped[int] = mapped_column(Integer, nullable=False)
    delta_value: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    delta_ratio: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    effect_status: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence: Mapped[str] = mapped_column(String(32), nullable=False)
    data_quality: Mapped[str] = mapped_column(String(32), nullable=False)
    non_causal_note: Mapped[str] = mapped_column(Text, nullable=False)
    limitations_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)


class Hi2KnowledgeArticle(Base):
    __tablename__ = "hi2_knowledge_articles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    article_code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)  # metric | drg | cost | method | case
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    source_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    applicable_scope: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[str] = mapped_column(String(32), default="v1.0", nullable=False)
    demo_only: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)


class Hi2ReportRecord(Base):
    __tablename__ = "hi2_report_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    report_type: Mapped[str] = mapped_column(String(32), nullable=False)
    period_label: Mapped[str] = mapped_column(String(32), nullable=False)
    department_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    summary_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)
    demo_only: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)


def seed_hi2_foundation(db: Session) -> None:
    """Idempotently seed DEMO_ONLY 2.0 foundation records (targets, knowledge, demo improvements)."""
    if db.query(Hi2BudgetTarget).count() == 0:
        db.add_all(
            [
                Hi2BudgetTarget(
                    target_code="TGT-2026-11-REV",
                    period_type="monthly",
                    period_label="2026-11",
                    department_id=None,
                    metric_id="hosp_medical_revenue",
                    target_value="12500000.00",
                    unit="yuan",
                    notes="DEMO_ONLY 模拟月度医疗收入目标",
                ),
                Hi2BudgetTarget(
                    target_code="TGT-2026-11-BAL",
                    period_type="monthly",
                    period_label="2026-11",
                    department_id=None,
                    metric_id="hosp_operating_balance",
                    target_value="1600000.00",
                    unit="yuan",
                    notes="DEMO_ONLY 模拟月度医疗业务结余目标",
                ),
                Hi2BudgetTarget(
                    target_code="TGT-2026-11-VIS",
                    period_type="monthly",
                    period_label="2026-11",
                    department_id=None,
                    metric_id="hosp_outpatient_visits",
                    target_value="26000",
                    unit="visits",
                    notes="DEMO_ONLY 模拟月度门急诊业务量目标",
                ),
                Hi2BudgetTarget(
                    target_code="TGT-2026-YR-REV",
                    period_type="annual",
                    period_label="2026",
                    department_id=None,
                    metric_id="hosp_medical_revenue",
                    target_value="150000000.00",
                    unit="yuan",
                    notes="DEMO_ONLY 模拟年度医疗收入总目标",
                ),
            ]
        )

    if db.query(Hi2KnowledgeArticle).count() == 0:
        db.add_all(
            [
                Hi2KnowledgeArticle(
                    article_code="KB-METRIC-001",
                    category="metric",
                    title="医院医疗收入与业务结余统一核算口径（v1.0）",
                    summary="明确全院与科室医疗收入、直接医疗费用及业务结余的 Decimal 核算规则与缺失值策略。",
                    content="医疗收入 = SUM(medical_revenue)；医疗业务结余 = SUM(medical_revenue) - SUM(medical_expense)。缺失值必须保留 None，严禁补 0；不完整自然月必须采用 MTD 同日窗口对比。",
                    source_ref="docs/architecture/metric_dictionary.md",
                    applicable_scope="全院及各临床科室",
                    version="v1.0",
                ),
                Hi2KnowledgeArticle(
                    article_code="KB-DRG-002",
                    category="drg",
                    title="CHS-DRG 同层可比费用差异诊断方法",
                    summary="基于病例复杂度与同层分组的费用结构差异识别方法，避免直接跨组或跨科简单排名。",
                    content="DRG 费用差异分析必须先按 DRG 组与复杂度分层，再对比耗材、药品、检验检查占比；高复杂度病例压力需单独标识，不可与常规病例混同评估。",
                    source_ref="Hospital Insight Task 04.2.1-04.2.5",
                    applicable_scope="开展 DRG 结算的住院科室",
                    version="v1.2",
                ),
                Hi2KnowledgeArticle(
                    article_code="KB-COST-003",
                    category="cost",
                    title="高值耗材占比异常复核与非因果改进评估规范",
                    summary="指导管理层在发现耗材占比偏高后如何建立基线、周期观察并区分相关性与因果性。",
                    content="发现耗材占比超阈值后，应先核验手术结构与病种变化，再建立 ImprovementCase 与冻结基线；后续观察结果仅反映前后指标相关性，不构成因果归因证明。",
                    source_ref="docs/architecture/improvement_tracking_model.md",
                    applicable_scope="手术与介入类重点科室",
                    version="v1.0",
                ),
                Hi2KnowledgeArticle(
                    article_code="KB-CASE-004",
                    category="case",
                    title="典型案例：季节性门急诊波动与外部环境关联分析边界",
                    summary="示范如何在寒潮/节假日窗口期结合历史同期评估业务量变化，避免误判因果。",
                    content="外部事件关联分析必须同时呈现事件窗口与前期等长窗口对照，并将结论层级严格限定在 temporal_association（时间关联），供人工结合排班与病种复核。",
                    source_ref="docs/integration/trace_external_event_contract.md",
                    applicable_scope="全院门急诊与住院运营分析",
                    version="v1.0",
                ),
            ]
        )

    if db.query(Hi2ImprovementCaseRow).count() == 0:
        now = datetime(2026, 10, 1, 9, 0, 0, tzinfo=timezone.utc)
        db.add_all(
            [
                Hi2ImprovementCaseRow(
                    case_id="imp-demo-001",
                    title="全院高值耗材占比专项复核（模拟）",
                    source_analysis_id="ana:balance_struct:all_hospital:2026-10",
                    source_brief_id="brief:ana:balance_struct:all_hospital:2026-10",
                    target_metric_id="hosp_operating_balance",
                    improvement_direction="higher_is_better",
                    department_scope="all_hospital",
                    department_id=None,
                    department_name=None,
                    owner_role="ops_manager",
                    status="observing",
                    created_at=now,
                ),
                Hi2ImprovementCaseRow(
                    case_id="imp-demo-002",
                    title="内一科 DRG 均次费用结构观察（模拟）",
                    source_analysis_id="ana:rev_mom:dept_1:2026-10",
                    target_metric_id="cost_avg_per_case",
                    improvement_direction="lower_is_better",
                    department_scope="single_department",
                    department_id=1,
                    department_name="内一科",
                    owner_role="dept_director",
                    status="observing",
                    created_at=now,
                ),
            ]
        )
        db.add_all(
            [
                Hi2ImprovementBaselineRow(
                    baseline_id="base-demo-001",
                    case_id="imp-demo-001",
                    metric_id="hosp_operating_balance",
                    unit="yuan",
                    window_label="2026-10",
                    baseline_value="1450000.00",
                    sample_size=31,
                    data_quality="complete",
                    captured_at=now,
                ),
                Hi2ImprovementBaselineRow(
                    baseline_id="base-demo-002",
                    case_id="imp-demo-002",
                    metric_id="cost_avg_per_case",
                    unit="yuan",
                    window_label="2026-10",
                    baseline_value="18500.00",
                    sample_size=24,
                    data_quality="complete",
                    captured_at=now,
                ),
            ]
        )
        db.add_all(
            [
                Hi2ImprovementObservationRow(
                    observation_id="obs-demo-001",
                    case_id="imp-demo-001",
                    baseline_id="base-demo-001",
                    metric_id="hosp_operating_balance",
                    unit="yuan",
                    window_label="2026-11",
                    observed_value="1580000.00",
                    sample_size=30,
                    delta_value="130000.0000",
                    delta_ratio="0.0897",
                    effect_status="improved",
                    confidence="medium",
                    data_quality="complete",
                    non_causal_note="Observed change is correlational only and does not prove causal attribution.",
                    limitations_json="[]",
                    observed_at=datetime(2026, 12, 1, 9, 0, 0, tzinfo=timezone.utc),
                ),
                Hi2ImprovementObservationRow(
                    observation_id="obs-demo-002",
                    case_id="imp-demo-002",
                    baseline_id="base-demo-002",
                    metric_id="cost_avg_per_case",
                    unit="yuan",
                    window_label="2026-11",
                    observed_value="17600.00",
                    sample_size=22,
                    delta_value="-900.0000",
                    delta_ratio="-0.0486",
                    effect_status="improved",
                    confidence="medium",
                    data_quality="complete",
                    non_causal_note="Observed change is correlational only and does not prove causal attribution.",
                    limitations_json="[]",
                    observed_at=datetime(2026, 12, 1, 9, 0, 0, tzinfo=timezone.utc),
                ),
            ]
        )

    db.commit()
