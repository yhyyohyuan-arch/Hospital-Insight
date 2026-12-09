"""HI 3.1 API Router: Stage 1 (Metrics/Snapshots/YoY-MoM) + Stage 2 (Anomaly Center)."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, require_roles, resolve_department_scope
from app.models.tables import User
from app.modules.hi31.anomaly_service import AnomalyService, AnomalyTransitionConflictError
from app.modules.hi31.metric_spec import (
    CALC_RULE_VERSION,
    METRIC_SPEC_VERSION,
    CrossCaliberError,
    UnsupportedMetricInStage1Error,
    list_frozen_metric_specs,
)
from app.modules.hi31.models import Hi31AnomalyEvent, Hi31MetricSnapshot
from app.modules.hi31.snapshot_service import MetricSnapshotService, to_display_str

router = APIRouter(prefix="/api/v1/hi31", tags=["HI 3.1 指标快照与异常中心"])


def _enforce_dimension_rbac(
    current_user: User,
    dimension_type: str,
    dimension_id: str,
) -> Tuple[str, str]:
    """Enforce department-level isolation for dept_director on HI 3.1 endpoints."""
    if current_user.role == "dept_director":
        if dimension_type != "department":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="科主任仅可访问所属科室维度数据，无权访问全院或其他维度数据",
            )
        try:
            req_dept_id = int(dimension_id)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"无效的科室维度标识: {dimension_id}",
            ) from exc
        scoped = resolve_department_scope(current_user, req_dept_id)
        return "department", str(scoped)
    return dimension_type, dimension_id


def _serialize_snapshot(s: Hi31MetricSnapshot) -> dict:
    val_dec = Decimal(s.metric_value) if s.metric_value is not None else None
    return {
        "id": s.id,
        "snapshot_key": s.snapshot_key,
        "metric_id": s.metric_id,
        "metric_def_version": s.metric_def_version,
        "source_caliber": s.source_caliber,
        "period_type": s.period_type,
        "period_label": s.period_label,
        "period_start": s.period_start.isoformat(),
        "period_end": s.period_end.isoformat(),
        "period_timezone": s.period_timezone,
        "data_batch_version": s.data_batch_version,
        "calc_rule_version": s.calc_rule_version,
        "dimension_type": s.dimension_type,
        "dimension_id": s.dimension_id,
        "numerator": s.numerator,
        "denominator": s.denominator,
        "metric_value": s.metric_value,
        "display_value": to_display_str(val_dec),
        "value_state": s.value_state,
        "incomplete_reason": s.incomplete_reason,
        "data_cutoff_at": s.data_cutoff_at.isoformat(),
        "demo_only": s.demo_only,
        "created_at": s.created_at.isoformat(),
        "updated_at": s.updated_at.isoformat(),
    }


class SnapshotGenerateRequest(BaseModel):
    metric_id: str = Field(..., min_length=2)
    period_type: str = Field(default="month", pattern=r"^(month|quarter|year)$")
    period_label: str = Field(..., min_length=4, max_length=16)
    dimension_type: str = Field(default="hospital", pattern=r"^(hospital|department|drg_group|expense_category)$")
    dimension_id: str = Field(default="ALL", min_length=1, max_length=64)
    source_caliber: Optional[str] = None
    data_batch_version: Optional[str] = Field(default=None, min_length=1, max_length=64)
    calc_rule_version: str = Field(default=CALC_RULE_VERSION, min_length=1, max_length=32)


@router.get("/metrics")
def list_hi31_frozen_metrics(
    category: Optional[str] = Query(default=None),
    current_user: User = Depends(get_current_user),
):
    items = list_frozen_metric_specs(category=category)
    return {
        "demo_only": True,
        "metric_def_version": METRIC_SPEC_VERSION,
        "count": len(items),
        "items": [item.model_dump(mode="json") for item in items],
    }


@router.post("/snapshots/generate")
def generate_hi31_snapshot(
    payload: SnapshotGenerateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    dim_type, dim_id = _enforce_dimension_rbac(current_user, payload.dimension_type, payload.dimension_id)
    svc = MetricSnapshotService(db)
    try:
        snap, created = svc.generate_and_save_snapshot(
            metric_id=payload.metric_id,
            period_type=payload.period_type,
            period_label=payload.period_label,
            dimension_type=dim_type,
            dimension_id=dim_id,
            source_caliber=payload.source_caliber,
            data_batch_version=payload.data_batch_version,
            calc_rule_version=payload.calc_rule_version,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except UnsupportedMetricInStage1Error as exc:
        return {
            "status": "unsupported_in_stage1",
            "metric_id": exc.metric_id,
            "reason": exc.reason,
            "created": False,
            "demo_only": True,
        }
    except (CrossCaliberError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return {
        "status": "ok",
        "created": created,
        "snapshot": _serialize_snapshot(snap),
        "demo_only": True,
    }


@router.get("/snapshots")
def list_hi31_snapshots(
    metric_id: Optional[str] = Query(default=None),
    source_caliber: Optional[str] = Query(default=None),
    period_type: Optional[str] = Query(default=None),
    period_label: Optional[str] = Query(default=None),
    dimension_type: Optional[str] = Query(default=None),
    dimension_id: Optional[str] = Query(default=None),
    data_batch_version: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role == "dept_director":
        if dimension_type is not None and dimension_type != "department":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="科主任仅可查询所属科室维度快照",
            )
        if dimension_id is not None:
            try:
                req_dept = int(dimension_id)
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"无效的科室维度标识: {dimension_id}",
                ) from exc
        else:
            req_dept = None
        scoped = resolve_department_scope(current_user, req_dept)
        dimension_type = "department"
        dimension_id = str(scoped)

    svc = MetricSnapshotService(db)
    rows = svc.query_snapshots(
        metric_id=metric_id,
        source_caliber=source_caliber,
        period_type=period_type,
        period_label=period_label,
        dimension_type=dimension_type,
        dimension_id=dimension_id,
        data_batch_version=data_batch_version,
        limit=limit,
    )
    return {
        "demo_only": True,
        "count": len(rows),
        "items": [_serialize_snapshot(r) for r in rows],
    }


@router.get("/metrics/{metric_id}/comparison")
def get_hi31_metric_comparison(
    metric_id: str,
    period_label: str = Query(..., min_length=4, max_length=16),
    period_type: str = Query(default="month", pattern=r"^(month|quarter|year)$"),
    dimension_type: str = Query(default="hospital", pattern=r"^(hospital|department|drg_group|expense_category)$"),
    dimension_id: str = Query(default="ALL", min_length=1, max_length=64),
    source_caliber: Optional[str] = Query(default=None),
    data_batch_version: Optional[str] = Query(default=None),
    calc_rule_version: str = Query(default=CALC_RULE_VERSION),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    dim_type, dim_id = _enforce_dimension_rbac(current_user, dimension_type, dimension_id)
    svc = MetricSnapshotService(db)
    try:
        return svc.compute_yoy_mom(
            metric_id=metric_id,
            period_type=period_type,
            period_label=period_label,
            dimension_type=dim_type,
            dimension_id=dim_id,
            source_caliber=source_caliber,
            data_batch_version=data_batch_version,
            calc_rule_version=calc_rule_version,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (CrossCaliberError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# HI 3.1 Stage 2: Anomaly Center API (/api/v1/hi31/anomalies*)
# ---------------------------------------------------------------------------
def _serialize_anomaly(a: Hi31AnomalyEvent) -> dict:
    return {
        "id": a.id,
        "dedup_key": a.dedup_key,
        "source_domain": a.source_domain,
        "rule_code": a.rule_code,
        "rule_version": a.rule_version,
        "severity": a.severity,
        "entity_type": a.entity_type,
        "entity_id": a.entity_id,
        "department_id": a.department_id,
        "period_label": a.period_label,
        "source_record_type": a.source_record_type,
        "source_record_id": a.source_record_id,
        "parent_anomaly_id": a.parent_anomaly_id,
        "consecutive_periods": a.consecutive_periods,
        "status": a.status,
        "evidence": json.loads(a.evidence_json or "{}"),
        "audit_trail": json.loads(a.audit_trail_json or "[]"),
        "disclaimer": a.disclaimer,
        "reviewed_by": a.reviewed_by,
        "review_note": a.review_note,
        "resolved_at": a.resolved_at.isoformat() if a.resolved_at else None,
        "created_at": a.created_at.isoformat(),
        "updated_at": a.updated_at.isoformat(),
        "demo_only": True,
    }


class AnomalyDetectRequest(BaseModel):
    period_label: str = Field(..., pattern=r"^\d{4}-\d{2}$")
    dimension_type: str = Field(default="hospital", pattern=r"^(hospital|department)$")
    dimension_id: str = Field(default="ALL", min_length=1, max_length=64)
    data_batch_version: Optional[str] = None


class AnomalyTransitionRequest(BaseModel):
    to_status: str = Field(..., pattern=r"^(open|acknowledged|false_positive|in_remediation|resolved)$")
    reason: str = Field(default="", max_length=500)
    expected_status: Optional[str] = None
    remediation_ref_id: Optional[str] = Field(default=None, max_length=64)


ANOMALY_WRITE_ROLES = ("super_admin", "dean", "ops_manager", "dept_director")


@router.post("/anomalies/detect")
def detect_hi31_anomalies(
    payload: AnomalyDetectRequest,
    current_user: User = Depends(require_roles(*ANOMALY_WRITE_ROLES)),
    db: Session = Depends(get_db),
):
    dim_type, dim_id = _enforce_dimension_rbac(current_user, payload.dimension_type, payload.dimension_id)
    svc = AnomalyService(db)
    try:
        items = svc.detect_metric_anomalies(
            period_label=payload.period_label,
            dimension_type=dim_type,
            dimension_id=dim_id,
            data_batch_version=payload.data_batch_version,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {
        "demo_only": True,
        "detected_count": len(items),
        "created_count": sum(1 for _, c in items if c),
        "items": [_serialize_anomaly(a) for a, _ in items],
    }


@router.get("/anomalies")
def list_hi31_anomalies(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    severity: Optional[str] = Query(default=None),
    source_domain: Optional[str] = Query(default=None),
    period_label: Optional[str] = Query(default=None),
    department_id: Optional[int] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept = resolve_department_scope(current_user, department_id)
    svc = AnomalyService(db)
    rows = svc.list_anomalies(
        status=status_filter,
        severity=severity,
        source_domain=source_domain,
        period_label=period_label,
        department_id=scoped_dept,
        limit=limit,
    )
    return {
        "demo_only": True,
        "count": len(rows),
        "items": [_serialize_anomaly(r) for r in rows],
    }


@router.get("/anomalies/{anomaly_id}")
def get_hi31_anomaly_detail(
    anomaly_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = db.get(Hi31AnomalyEvent, anomaly_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="异常事件不存在")
    if current_user.role == "dept_director" and row.department_id != current_user.department_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权访问其他科室或全院异常事件")
    return _serialize_anomaly(row)


@router.post("/anomalies/{anomaly_id}/transition")
def transition_hi31_anomaly(
    anomaly_id: int,
    payload: AnomalyTransitionRequest,
    current_user: User = Depends(require_roles(*ANOMALY_WRITE_ROLES)),
    db: Session = Depends(get_db),
):
    row = db.get(Hi31AnomalyEvent, anomaly_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="异常事件不存在")
    if current_user.role == "dept_director" and row.department_id != current_user.department_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权操作其他科室或全院异常事件")
    svc = AnomalyService(db)
    try:
        updated = svc.transition(
            anomaly_id=anomaly_id,
            to_status=payload.to_status,
            actor=current_user.username,
            reason=payload.reason,
            expected_status=payload.expected_status,
            remediation_ref_id=payload.remediation_ref_id,
        )
    except AnomalyTransitionConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _serialize_anomaly(updated)
