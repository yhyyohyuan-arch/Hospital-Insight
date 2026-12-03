from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class DrgIntelGroup(Base):
    """DRGGroup：DRG 病组及版本定义"""
    __tablename__ = "drg_intel_groups"
    __table_args__ = (
        UniqueConstraint("drg_code", "drg_version", name="uq_drg_intel_code_ver"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    drg_code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    drg_name: Mapped[str] = mapped_column(String(160), nullable=False)
    drg_version: Mapped[str] = mapped_column(String(32), default="CHS-DRG 2.0", nullable=False)
    mdc_code: Mapped[str] = mapped_column(String(16), nullable=False)
    department_id: Mapped[int] = mapped_column(Integer, ForeignKey("departments.id"), nullable=False, index=True)
    base_weight: Mapped[float] = mapped_column(Float, nullable=False)
    benchmark_rate: Mapped[Decimal] = mapped_column(Numeric(14, 2, asdecimal=True), default=Decimal("6650.00"), nullable=False)
    benchmark_los: Mapped[int] = mapped_column(Integer, default=7, nullable=False)
    is_surgical: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class DrgIntelCase(Base):
    """Case：单病例基本信息（合成去标识化，不含真实患者信息）"""
    __tablename__ = "drg_intel_cases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_uid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    case_no: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    department_id: Mapped[int] = mapped_column(Integer, ForeignKey("departments.id"), nullable=False, index=True)
    month_key: Mapped[str] = mapped_column(String(7), nullable=False, index=True)  # YYYY-MM
    admit_date: Mapped[date] = mapped_column(Date, nullable=False)
    discharge_date: Mapped[date] = mapped_column(Date, nullable=False)
    los_days: Mapped[int] = mapped_column(Integer, nullable=False)
    gender: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    age: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    physician_code: Mapped[str] = mapped_column(String(32), nullable=False)
    insurance_type: Mapped[str] = mapped_column(String(64), nullable=False)

    # Provenance & DEMO watermark
    source_dataset: Mapped[str] = mapped_column(String(64), nullable=False)
    source_record_id: Mapped[str] = mapped_column(String(64), nullable=False)
    data_version: Mapped[str] = mapped_column(String(32), default="v1.0", nullable=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class DrgIntelCaseGrouping(Base):
    """CaseGrouping：病例分组关系（数据库部分唯一索引强制同一病例仅允许 1 条 is_current=True）"""
    __tablename__ = "drg_intel_case_groupings"
    __table_args__ = (
        Index(
            "uq_drg_intel_case_current_group",
            "case_id",
            unique=True,
            sqlite_where=text("is_current = 1"),
            postgresql_where=text("is_current = true"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[int] = mapped_column(Integer, ForeignKey("drg_intel_cases.id", ondelete="CASCADE"), nullable=False, index=True)
    drg_group_id: Mapped[int] = mapped_column(Integer, ForeignKey("drg_intel_groups.id"), nullable=False, index=True)
    drg_version: Mapped[str] = mapped_column(String(32), default="CHS-DRG 2.0", nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    grouping_status: Mapped[str] = mapped_column(String(32), default="grouped", nullable=False)  # grouped | missing_info | ungrouped
    rule_version: Mapped[str] = mapped_column(String(32), default="grouping_v1.0", nullable=False)


class DrgIntelSettlement(Base):
    """Settlement：DRG 拨付与结算记录（独立于费用明细保存，金额统一 Numeric(14,2)）"""
    __tablename__ = "drg_intel_settlements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[int] = mapped_column(Integer, ForeignKey("drg_intel_cases.id", ondelete="CASCADE"), unique=True, nullable=False, index=True)
    drg_payable: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2, asdecimal=True), nullable=True)
    actual_total_cost: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2, asdecimal=True), nullable=True)
    drg_balance: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2, asdecimal=True), nullable=True)
    surplus_ratio_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # 拨付缺失或为 0 时必须为 None
    settlement_status: Mapped[str] = mapped_column(String(32), default="settled", nullable=False)
    calc_rule_version: Mapped[str] = mapped_column(String(32), default="calc_v1.1_decimal", nullable=False)
    source_dataset: Mapped[str] = mapped_column(String(64), nullable=False)
    data_version: Mapped[str] = mapped_column(String(32), default="v1.0", nullable=False)


class DrgIntelExpenseCategory(Base):
    """ExpenseCategory：首版 8 大一级费用分类体系与分类规则版本"""
    __tablename__ = "drg_intel_expense_categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    level1_name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    level2_examples: Mapped[str] = mapped_column(String(255), nullable=False)
    is_unclassified_bucket: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    rule_version: Mapped[str] = mapped_column(String(32), default="expense_cat_v1.0", nullable=False)
    display_order: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class DrgIntelExpenseItem(Base):
    """ExpenseItem：单笔费用明细（金额统一 Numeric(14,2)）"""
    __tablename__ = "drg_intel_expense_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[int] = mapped_column(Integer, ForeignKey("drg_intel_cases.id", ondelete="CASCADE"), nullable=False, index=True)
    category_id: Mapped[int] = mapped_column(Integer, ForeignKey("drg_intel_expense_categories.id"), nullable=False, index=True)

    # Raw fields preserved verbatim
    raw_item_name: Mapped[str] = mapped_column(String(160), nullable=False)
    raw_subject: Mapped[str] = mapped_column(String(64), nullable=False)
    raw_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2, asdecimal=True), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 2, asdecimal=True), nullable=False)
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    occurred_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)

    # Standardized classification fields
    standard_category: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    sub_category: Mapped[str] = mapped_column(String(64), nullable=False)
    is_unclassified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    classification_rule_version: Mapped[str] = mapped_column(String(32), default="expense_cat_v1.0", nullable=False)

    # Provenance
    source_dataset: Mapped[str] = mapped_column(String(64), nullable=False)
    source_record_id: Mapped[str] = mapped_column(String(64), nullable=False)
    data_version: Mapped[str] = mapped_column(String(32), default="v1.0", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class DrgIntelClinicalProfile(Base):
    """ClinicalProfile：病例临床特征与医疗质量安全预留字段（本阶段不自动评价医疗质量）"""
    __tablename__ = "drg_intel_clinical_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[int] = mapped_column(Integer, ForeignKey("drg_intel_cases.id", ondelete="CASCADE"), unique=True, nullable=False, index=True)
    main_diag_code: Mapped[str] = mapped_column(String(32), nullable=False)
    main_diag_name: Mapped[str] = mapped_column(String(160), nullable=False)
    other_diags: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    complication_level: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    surgery_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    surgery_name: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    surgery_complexity: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    severity_tier: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)

    has_complication_event: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    readmission_30d: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    mortality_flag: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    other_quality_metrics_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    quality_observation_window: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    quality_data_complete: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    quality_eval_status: Mapped[str] = mapped_column(String(64), default="无法评价", nullable=False)


class DrgIntelIndicatorDict(Base):
    """IndicatorDefinition：DRG Intelligence 统一指标字典（12 项核心口径）"""
    __tablename__ = "drg_intel_indicator_dict"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    cn_name: Mapped[str] = mapped_column(String(128), nullable=False)
    business_definition: Mapped[str] = mapped_column(Text, nullable=False)
    formula: Mapped[str] = mapped_column(Text, nullable=False)
    scope: Mapped[str] = mapped_column(String(128), nullable=False)
    data_source: Mapped[str] = mapped_column(String(128), nullable=False)
    unit: Mapped[str] = mapped_column(String(32), nullable=False)
    missing_value_policy: Mapped[str] = mapped_column(Text, nullable=False)
    limitations: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[str] = mapped_column(String(32), default="dict_v1.0", nullable=False)


class DrgIntelAnalysisRule(Base):
    """AnalysisRule：分析规则及版本元数据"""
    __tablename__ = "drg_intel_analysis_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rule_code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    rule_name: Mapped[str] = mapped_column(String(128), nullable=False)
    rule_version: Mapped[str] = mapped_column(String(32), default="rule_v1.0", nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    threshold_json: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class DrgIntelEvidenceRecord(Base):
    """EvidenceRecord：数据来源、版本与计算规则追溯记录"""
    __tablename__ = "drg_intel_evidence_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    evidence_uid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_dataset: Mapped[str] = mapped_column(String(64), nullable=False)
    source_record_id: Mapped[str] = mapped_column(String(64), nullable=False)
    data_version: Mapped[str] = mapped_column(String(32), nullable=False)
    classification_rule_version: Mapped[str] = mapped_column(String(32), nullable=False)
    calc_rule_version: Mapped[str] = mapped_column(String(32), nullable=False)
    summary_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
