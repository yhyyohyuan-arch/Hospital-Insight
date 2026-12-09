"""SQLAlchemy ORM models for HI 3.1 Stages 1-4."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Optional

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Hi31MetricSnapshot(Base):
    """Unified versioned metric snapshot table (HI 3.1 Stage 1)."""

    __tablename__ = "hi31_metric_snapshots"
    __table_args__ = (
        Index(
            "ix_hi31_snap_lookup",
            "metric_id",
            "source_caliber",
            "period_label",
            "dimension_type",
            "dimension_id",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    snapshot_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    metric_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    metric_def_version: Mapped[str] = mapped_column(String(32), nullable=False)
    source_caliber: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    period_type: Mapped[str] = mapped_column(String(16), nullable=False)
    period_label: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    period_start: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    period_end: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    period_timezone: Mapped[str] = mapped_column(String(32), default="Asia/Shanghai", nullable=False)
    data_batch_version: Mapped[str] = mapped_column(String(64), nullable=False)
    calc_rule_version: Mapped[str] = mapped_column(String(32), nullable=False)
    dimension_type: Mapped[str] = mapped_column(String(32), nullable=False)
    dimension_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    numerator: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    denominator: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    metric_value: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    value_state: Mapped[str] = mapped_column(String(24), nullable=False)
    incomplete_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    data_cutoff_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    demo_only: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class Hi31AnomalyEvent(Base):
    """Unified anomaly event table with Append-Only audit trail (HI 3.1 Stage 2)."""

    __tablename__ = "hi31_anomaly_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dedup_key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    source_domain: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    rule_code: Mapped[str] = mapped_column(String(64), nullable=False)
    rule_version: Mapped[str] = mapped_column(String(24), default="anom_rule_v1.0", nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    department_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    period_label: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    source_record_type: Mapped[Optional[str]] = mapped_column(String(48), nullable=True)
    source_record_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    parent_anomaly_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("hi31_anomaly_events.id"), nullable=True)
    consecutive_periods: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="open", nullable=False, index=True)
    evidence_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    audit_trail_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    disclaimer: Mapped[str] = mapped_column(
        String(255),
        default="基于确定性规则与 DEMO_ONLY 数据的经营异常提示，须人工核验，不构成自动管理决策。",
        nullable=False,
    )
    reviewed_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    review_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class Hi31AttributionRun(Base):
    """Deterministic multi-dimensional attribution run (HI 3.1 Stage 3)."""

    __tablename__ = "hi31_attribution_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    metric_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_caliber: Mapped[str] = mapped_column(String(32), nullable=False)
    algorithm_version: Mapped[str] = mapped_column(String(32), default="attribution_v1.0_decimal", nullable=False)
    base_period: Mapped[str] = mapped_column(String(16), nullable=False)
    target_period: Mapped[str] = mapped_column(String(16), nullable=False)
    scope_type: Mapped[str] = mapped_column(String(32), nullable=False)
    scope_id: Mapped[str] = mapped_column(String(64), nullable=False)
    drill_dimension: Mapped[str] = mapped_column(String(32), nullable=False)
    base_value: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    target_value: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    total_delta: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    residual_value: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    attribution_status: Mapped[str] = mapped_column(String(24), nullable=False)
    quality_grade: Mapped[str] = mapped_column(String(24), nullable=False)
    conservation_status: Mapped[str] = mapped_column(String(24), nullable=False)
    input_snapshot_refs_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    factors_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    validation_result_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    validation_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    disclaimer: Mapped[str] = mapped_column(
        String(255),
        default="基于确定性数学分解与 DEMO_ONLY 数据的经营归因参考，须结合临床与运营实际核验。",
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class Hi31ExternalEvent(Base):
    """Independent external environment event store (HI 3.1 Stage 4 + Trace v1 contract)."""

    __tablename__ = "hi31_external_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    event_name: Mapped[str] = mapped_column(String(200), nullable=False)
    region: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    end_time: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    observed_or_forecast: Mapped[str] = mapped_column(String(16), default="observed", nullable=False)
    source: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    confidence: Mapped[str] = mapped_column(String(24), default="0.80", nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    ingest_channel: Mapped[str] = mapped_column(String(32), default="manual", nullable=False)
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(128), unique=True, nullable=True, index=True)
    request_payload_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    version_history_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    raw_summary_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class Hi31ExternalCorrelation(Base):
    """External event vs hospital metric 3-layer correlation analysis (HI 3.1 Stage 4)."""

    __tablename__ = "hi31_external_correlations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("hi31_external_events.event_id", ondelete="CASCADE"), nullable=False, index=True
    )
    metric_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    department_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    window_method: Mapped[str] = mapped_column(String(24), default="pre_post", nullable=False)
    event_window_days: Mapped[int] = mapped_column(Integer, default=7, nullable=False)
    reference_window_days: Mapped[int] = mapped_column(Integer, default=7, nullable=False)
    observed_avg: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    reference_avg: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    delta_ratio_pct: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    correlation_status: Mapped[str] = mapped_column(String(32), nullable=False)
    overlapping_events_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    confounding_notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    analysis_layers_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    disclaimer: Mapped[str] = mapped_column(
        String(255), default="统计关联提示，不构成因果证明。", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)
