from datetime import datetime, date
from typing import Optional
from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class Hospital(Base):
    __tablename__ = "hospitals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), default="本院", nullable=False)
    hospital_level: Mapped[str] = mapped_column(String(64), default="二级中医综合医院", nullable=False)
    default_period: Mapped[str] = mapped_column(String(16), default="month", nullable=False)
    attention_threshold_pct: Mapped[float] = mapped_column(Float, default=10.0, nullable=False)
    anomaly_threshold_pct: Mapped[float] = mapped_column(Float, default=20.0, nullable=False)
    consecutive_decline_periods: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    tcm_reimbursement_target_pct: Mapped[float] = mapped_column(Float, default=40.0, nullable=False)
    audit_exam_ratio_pct: Mapped[float] = mapped_column(Float, default=26.0, nullable=False)
    audit_drug_ratio_pct: Mapped[float] = mapped_column(Float, default=38.0, nullable=False)
    audit_consumable_ratio_pct: Mapped[float] = mapped_column(Float, default=32.0, nullable=False)
    region_climate_profile: Mapped[str] = mapped_column(String(32), default="default", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class Department(Base):
    __tablename__ = "departments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    category: Mapped[str] = mapped_column(String(32), default="inpatient", nullable=False)  # inpatient | outpatient
    has_inpatient: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    has_drg: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    open_beds: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(64), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)  # super_admin, dean, ops_manager, dept_director, compliance_auditor
    department_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("departments.id"), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    department: Mapped[Optional["Department"]] = relationship("Department")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    username: Mapped[str] = mapped_column(String(64), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    resource: Mapped[str] = mapped_column(String(128), nullable=False)
    detail_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False, index=True)


class IndicatorDefinition(Base):
    __tablename__ = "indicator_definitions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    dimension: Mapped[str] = mapped_column(String(64), nullable=False)
    unit: Mapped[str] = mapped_column(String(32), nullable=False)
    business_definition: Mapped[str] = mapped_column(Text, nullable=False)
    formula: Mapped[str] = mapped_column(Text, nullable=False)
    period_type: Mapped[str] = mapped_column(String(32), default="日/周/月/年", nullable=False)
    data_source: Mapped[str] = mapped_column(String(128), nullable=False)
    owner_department: Mapped[str] = mapped_column(String(64), nullable=False)
    polarity: Mapped[str] = mapped_column(String(16), default="higher_better", nullable=False)  # higher_better | lower_better | target_band
    validation_rule: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[str] = mapped_column(String(32), default="v1.0", nullable=False)
    is_visible: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class DataBatch(Base):
    __tablename__ = "data_batches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)  # demo | excel_ops | excel_drg | excel_fee | his_mock
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="completed", nullable=False)
    record_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    quality_status: Mapped[str] = mapped_column(String(32), default="passed", nullable=False)  # passed | warning | suspect
    quality_summary_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    uploaded_by: Mapped[str] = mapped_column(String(64), default="system", nullable=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False, index=True)


class DataQualityRecord(Base):
    __tablename__ = "data_quality_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[int] = mapped_column(Integer, ForeignKey("data_batches.id", ondelete="CASCADE"), nullable=False, index=True)
    check_type: Mapped[str] = mapped_column(String(32), nullable=False)  # missing | duplicate | negative | type_error | period_gap | logic_error
    severity: Mapped[str] = mapped_column(String(16), nullable=False)  # info | warning | error
    target_table: Mapped[str] = mapped_column(String(64), nullable=False)
    target_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    is_resolved: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class DepartmentAliasMapping(Base):
    __tablename__ = "department_alias_mappings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    raw_name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    standard_name: Mapped[str] = mapped_column(String(64), nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class FeeCategoryMapping(Base):
    __tablename__ = "fee_category_mappings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    raw_subject: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    standard_category: Mapped[str] = mapped_column(String(64), nullable=False)
    sub_category: Mapped[str] = mapped_column(String(64), nullable=False)
    is_tcm: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_antibiotic: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)


class DailyOperationalRecord(Base):
    __tablename__ = "daily_operational_records"
    __table_args__ = (
        UniqueConstraint("record_date", "department_id", "batch_id", name="uq_daily_ops_date_dept_batch"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    record_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    department_id: Mapped[int] = mapped_column(Integer, ForeignKey("departments.id"), nullable=False, index=True)
    batch_id: Mapped[int] = mapped_column(Integer, ForeignKey("data_batches.id", ondelete="CASCADE"), nullable=False, index=True)

    outpatient_visits: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    discharges: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    surgeries: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    open_bed_days: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    occupied_bed_days: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    medical_revenue: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # 元
    medical_expense: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # 元
    consumables_expense: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # 元

    is_suspect: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    suspect_reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    department: Mapped["Department"] = relationship("Department")


class DrgCase(Base):
    __tablename__ = "drg_cases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[int] = mapped_column(Integer, ForeignKey("data_batches.id", ondelete="CASCADE"), nullable=False, index=True)
    department_id: Mapped[int] = mapped_column(Integer, ForeignKey("departments.id"), nullable=False, index=True)

    # 37 CHS-DRG fields (strictly de-identified, no patient name/ID card/phone)
    case_no: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    physician_name: Mapped[str] = mapped_column(String(64), nullable=False)
    admission_count_raw: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    admission_count_cleaned: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    insurance_type: Mapped[str] = mapped_column(String(64), nullable=False)
    settlement_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    discharge_way: Mapped[str] = mapped_column(String(32), default="医嘱离院", nullable=False)
    gender: Mapped[str] = mapped_column(String(8), nullable=False)
    age: Mapped[int] = mapped_column(Integer, nullable=False)
    admit_date: Mapped[date] = mapped_column(Date, nullable=False)
    discharge_date: Mapped[date] = mapped_column(Date, nullable=False)
    main_diag_code: Mapped[str] = mapped_column(String(32), nullable=False)
    main_diag_name: Mapped[str] = mapped_column(String(128), nullable=False)
    other_diags: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    pathology_diag: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    surgery_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    surgery_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    los_days: Mapped[int] = mapped_column(Integer, nullable=False)

    total_cost: Mapped[float] = mapped_column(Float, nullable=False)
    pooled_fund: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    major_illness_fund: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    reimbursement_ratio: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)

    drg_code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    drg_name: Mapped[str] = mapped_column(String(128), nullable=False)
    weight: Mapped[float] = mapped_column(Float, nullable=False)
    rate: Mapped[float] = mapped_column(Float, nullable=False)
    drg_payable: Mapped[float] = mapped_column(Float, nullable=False)
    drg_standard: Mapped[float] = mapped_column(Float, nullable=False)
    profit_loss: Mapped[float] = mapped_column(Float, nullable=False)
    surplus_ratio: Mapped[float] = mapped_column(Float, nullable=False)
    settlement_method: Mapped[str] = mapped_column(String(32), default="DRG结算", nullable=False)
    is_non_local: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    medical_rev_ratio: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    exam_ratio: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    drug_ratio: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    consumable_ratio: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)

    homepage_issue: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    coding_issue: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    department: Mapped["Department"] = relationship("Department")


class CaseFeeDetail(Base):
    __tablename__ = "case_fee_details"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[int] = mapped_column(Integer, ForeignKey("data_batches.id", ondelete="CASCADE"), nullable=False, index=True)
    department_id: Mapped[int] = mapped_column(Integer, ForeignKey("departments.id"), nullable=False, index=True)
    case_no: Mapped[str] = mapped_column(String(64), nullable=False, index=True)

    financial_subject: Mapped[str] = mapped_column(String(64), nullable=False)
    standard_category: Mapped[str] = mapped_column(String(64), nullable=False)
    sub_category: Mapped[str] = mapped_column(String(64), nullable=False)
    item_name: Mapped[str] = mapped_column(String(128), nullable=False)
    spec: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    unit_price: Mapped[float] = mapped_column(Float, nullable=False)
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    order_date: Mapped[date] = mapped_column(Date, nullable=False)
    is_tcm_item: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_antibiotic: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class TcmAdvantageDisease(Base):
    __tablename__ = "tcm_advantage_diseases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    policy_name: Mapped[str] = mapped_column(String(255), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    source_org: Mapped[str] = mapped_column(String(128), nullable=False)
    drg_code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    disease_name: Mapped[str] = mapped_column(String(128), nullable=False)
    tcm_ratio_target_pct: Mapped[float] = mapped_column(Float, default=40.0, nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class DrgVersionMapping(Base):
    __tablename__ = "drg_version_mappings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    from_version: Mapped[str] = mapped_column(String(32), default="CHS-DRG 2.0", nullable=False)
    to_version: Mapped[str] = mapped_column(String(32), default="CHS-DRG 3.0", nullable=False)
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    policy_source: Mapped[str] = mapped_column(String(255), nullable=False)
    old_drg_code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    old_drg_name: Mapped[str] = mapped_column(String(128), nullable=False)
    new_drg_code: Mapped[str] = mapped_column(String(32), nullable=False)
    new_drg_name: Mapped[str] = mapped_column(String(128), nullable=False)
    weight_change_ratio: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    requires_surgery_check: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    rule_note: Mapped[str] = mapped_column(Text, nullable=False)


# --- Reserved Integration Tables (Schema Ready, Inactive in v0.1.0) ---

class HisSyncRecord(Base):
    __tablename__ = "his_sync_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    adapter_name: Mapped[str] = mapped_column(String(64), nullable=False)
    sync_scope: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="reserved", nullable=False)
    message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class AiTraceRecord(Base):
    __tablename__ = "ai_trace_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trace_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(64), nullable=False)
    input_summary_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    output_summary_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class AiEvaluationRecord(Base):
    __tablename__ = "ai_evaluation_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trace_id: Mapped[str] = mapped_column(String(64), ForeignKey("ai_trace_records.trace_id"), nullable=False)
    evaluator: Mapped[str] = mapped_column(String(64), default="TraceLens", nullable=False)
    score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    passed: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    failure_reasons_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class ReportRecord(Base):
    __tablename__ = "report_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    report_type: Mapped[str] = mapped_column(String(32), nullable=False)  # html | xlsx | pptx | zip
    scope: Mapped[str] = mapped_column(String(64), nullable=False)
    period_label: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="reserved", nullable=False)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
