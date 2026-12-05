"""Hospital Insight 3.0 additive SQLAlchemy ORM models (13 hi3_* tables).

Strictly additive: never alters any of the 29 original tables or 8 hi2_* tables.
All synthetic data carries demo_only=True.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# =====================================================================
# Stage 1: Clinical Orders & Executions Foundation
# =====================================================================

class Hi3ClinicalOrder(Base):
    __tablename__ = "hi3_clinical_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_no: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    case_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    department_code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    department_name: Mapped[str] = mapped_column(String(64), nullable=False)
    order_category: Mapped[str] = mapped_column(String(32), nullable=False, index=True)  # drug | exam | lab | treatment | surgery
    item_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    item_name: Mapped[str] = mapped_column(String(160), nullable=False)
    is_antibiotic: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    dosage: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    frequency: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    route: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    planned_qty: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    unit: Mapped[str] = mapped_column(String(24), default="次", nullable=False)
    order_status: Mapped[str] = mapped_column(String(32), default="active", nullable=False, index=True)
    # active | completed | cancelled | stopped | postponed | patient_refused | scheduled
    ordered_by: Mapped[str] = mapped_column(String(64), nullable=False)
    ordered_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    scheduled_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    stopped_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    status_reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    demo_only: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)


class Hi3OrderExecution(Base):
    __tablename__ = "hi3_order_executions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    exec_no: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    order_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("hi3_clinical_orders.id", ondelete="SET NULL"), nullable=True, index=True
    )
    case_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    department_code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    exec_category: Mapped[str] = mapped_column(String(32), nullable=False)  # drug | exam | lab | treatment | surgery
    item_code: Mapped[str] = mapped_column(String(64), nullable=False)
    item_name: Mapped[str] = mapped_column(String(160), nullable=False)
    actual_dosage: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    actual_frequency: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    actual_route: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    actual_qty: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    exec_status: Mapped[str] = mapped_column(String(32), default="executed", nullable=False)
    # executed | partial | skipped | refused
    executor_name: Mapped[str] = mapped_column(String(64), nullable=False)
    executed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    emr_documented: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    billed_flag: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    billed_amount: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    demo_only: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)


class Hi3OrderExecutionMatch(Base):
    __tablename__ = "hi3_order_execution_matches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    order_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("hi3_clinical_orders.id", ondelete="CASCADE"), nullable=True, index=True
    )
    execution_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("hi3_order_executions.id", ondelete="CASCADE"), nullable=True, index=True
    )
    match_status: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    # matched | unexecuted_valid | unexecuted_alert | unordered_execution | content_mismatch
    # dosage_mismatch | post_stop_execution | timing_anomaly | billing_mismatch
    reason: Mapped[str] = mapped_column(String(255), nullable=False)
    time_diff_minutes: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)


# =====================================================================
# Stage 2: Versioned Clinical Compliance Rules & Reviewable Alerts
# =====================================================================

class Hi3ComplianceRule(Base):
    __tablename__ = "hi3_compliance_rules"
    __table_args__ = (UniqueConstraint("rule_code", "version", name="uq_hi3_rule_code_version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rule_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    version: Mapped[str] = mapped_column(String(24), default="1.0.0", nullable=False)
    rule_name: Mapped[str] = mapped_column(String(160), nullable=False)
    domain: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    # drug | antibiotic | duplicate_exam | treatment_surgery | consistency | drg_coding
    alert_type: Mapped[str] = mapped_column(String(48), nullable=False)
    risk_level: Mapped[str] = mapped_column(String(16), default="medium", nullable=False)  # high | medium | low
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_mandatory: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    clinical_pathway_formal: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    source_basis: Mapped[str] = mapped_column(String(255), nullable=False)
    condition_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)


class Hi3ComplianceAlert(Base):
    __tablename__ = "hi3_compliance_alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    alert_code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    rule_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("hi3_compliance_rules.id", ondelete="SET NULL"), nullable=True
    )
    rule_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    rule_version: Mapped[str] = mapped_column(String(24), default="1.0.0", nullable=False)
    alert_type: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    # unexecuted_order | unordered_execution | content_mismatch | dosage_mismatch | post_stop_execution
    # timing_anomaly | emr_exec_billing_mismatch | duplicate_exam | antibiotic_rule | drg_coding_quality | insufficient_evidence
    risk_level: Mapped[str] = mapped_column(String(16), default="medium", nullable=False, index=True)
    case_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    department_code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    department_name: Mapped[str] = mapped_column(String(64), nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)  # order | execution | drg_case | rule_engine
    source_record_id: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    basis_summary: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    review_status: Mapped[str] = mapped_column(String(32), default="pending_review", nullable=False, index=True)
    # pending_review | confirmed_issue | false_positive | resolved
    disclaimer: Mapped[str] = mapped_column(
        String(255),
        default="系统自动预警提示，非最终违规结论，须经人工复核确认。",
        nullable=False,
    )
    demo_only: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)


class Hi3AlertReview(Base):
    __tablename__ = "hi3_alert_reviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    alert_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("hi3_compliance_alerts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    reviewer: Mapped[str] = mapped_column(String(64), nullable=False)
    decision: Mapped[str] = mapped_column(String(32), nullable=False)  # confirmed_issue | false_positive | resolved | reopen
    comment: Mapped[str] = mapped_column(Text, nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)


# =====================================================================
# Stage 4 & 5: DRG Policy Version Center & Structured Diffs
# =====================================================================

class Hi3DrgPolicyVersion(Base):
    __tablename__ = "hi3_drg_policy_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version_code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    version_name: Mapped[str] = mapped_column(String(160), nullable=False)
    drg_generation: Mapped[str] = mapped_column(String(16), nullable=False)  # 2.0 | 3.0
    issuing_authority: Mapped[str] = mapped_column(String(128), nullable=False)
    source_channel: Mapped[str] = mapped_column(String(128), nullable=False)
    published_date: Mapped[str] = mapped_column(String(20), nullable=False)
    effective_date: Mapped[str] = mapped_column(String(20), nullable=False)
    region: Mapped[str] = mapped_column(String(64), nullable=False)
    applicable_scope: Mapped[str] = mapped_column(String(160), nullable=False)
    review_status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False, index=True)
    # draft | under_review | approved | superseded
    parent_version_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("hi3_drg_policy_versions.id", ondelete="SET NULL"), nullable=True
    )
    is_rules_complete: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    demo_only: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)


class Hi3DrgPolicyDocument(Base):
    __tablename__ = "hi3_drg_policy_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("hi3_drg_policy_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    filename: Mapped[str] = mapped_column(String(200), nullable=False)
    file_ext: Mapped[str] = mapped_column(String(16), nullable=False)  # pdf | xlsx | xls | docx | csv
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    file_size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    stored_path: Mapped[str] = mapped_column(String(400), nullable=False)
    is_supplement: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    parse_status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False, index=True)
    # pending | parsed | failed
    parse_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    parsed_item_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    review_status: Mapped[str] = mapped_column(String(24), default="pending_review", nullable=False)
    # pending_review | approved | rejected
    reviewed_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    uploaded_by: Mapped[str] = mapped_column(String(64), default="system", nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)


class Hi3DrgParsedItem(Base):
    __tablename__ = "hi3_drg_parsed_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("hi3_drg_policy_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    document_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("hi3_drg_policy_documents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    entity_category: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    # grouping_rule | drg_group | diagnosis_code | procedure_code | drug_catalog
    # treatment_item | exam_lab_item | medical_service | consumable | payment_param
    item_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    item_name: Mapped[str] = mapped_column(String(200), nullable=False)
    applicable_scope: Mapped[str] = mapped_column(String(128), default="全院通用", nullable=False)
    attributes_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    source_page: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    source_section: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    source_table_ref: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    evidence_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)


class Hi3DrgVersionDiff(Base):
    __tablename__ = "hi3_drg_version_diffs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_version_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("hi3_drg_policy_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    target_version_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("hi3_drg_policy_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    entity_category: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    item_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    item_name: Mapped[str] = mapped_column(String(200), nullable=False)
    diff_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    # added | removed | modified | scope_changed | attribute_changed | pending_confirmation
    before_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    after_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    change_summary: Mapped[str] = mapped_column(Text, nullable=False)
    source_evidence_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    target_evidence_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)


# =====================================================================
# Stage 6: Hospital Impact Analysis & Unified Remediation Loop
# =====================================================================

class Hi3DrgImpactRun(Base):
    __tablename__ = "hi3_drg_impact_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    source_version_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("hi3_drg_policy_versions.id", ondelete="CASCADE"), nullable=False
    )
    target_version_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("hi3_drg_policy_versions.id", ondelete="CASCADE"), nullable=False
    )
    result_type: Mapped[str] = mapped_column(String(24), default="simulation", nullable=False)  # simulation (never real_settlement)
    regrouping_allowed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    blocker_reasons_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    summary_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    details_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    demo_only: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)


class Hi3RemediationTask(Base):
    __tablename__ = "hi3_remediation_tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    # compliance_alert | drg_diff | drg_execution
    source_ref_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    department_name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    owner_name: Mapped[str] = mapped_column(String(64), nullable=False)
    requirement: Mapped[str] = mapped_column(Text, nullable=False)
    due_date: Mapped[str] = mapped_column(String(20), nullable=False)
    evidence_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    review_conclusion: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    before_metrics_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    after_metrics_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    verification_status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False, index=True)
    # pending | in_progress | verified_effective | verified_ineffective | closed
    demo_only: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)


# =====================================================================
# Stage 7: Trace Structured Ingestion Contract (HI-side only)
# =====================================================================

class Hi3TraceIngestLog(Base):
    __tablename__ = "hi3_trace_ingest_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    contract_version: Mapped[str] = mapped_column(String(24), default="1.0", nullable=False)
    ingest_type: Mapped[str] = mapped_column(String(32), nullable=False)  # policy_package | version_diff
    status: Mapped[str] = mapped_column(String(24), default="accepted", nullable=False)  # accepted | rejected | duplicate
    target_version_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    records_ingested: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    response_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)
