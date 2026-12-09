"""HI 3.1 Stage 3 (Attribution) + Stage 4 (External Events & Trace Ingest v1) API Routers."""

from __future__ import annotations

import hmac
import json
import os
from typing import Any, Dict, List, Optional, Union

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, require_roles, resolve_department_scope
from app.models.tables import User
from app.modules.hi31.attribution_service import AttributionService
from app.modules.hi31.external_event_service import (
    ExternalEventService,
    PayloadConflictError,
    StaleEventVersionError,
)
from app.modules.hi31.models import Hi31AttributionRun, Hi31ExternalCorrelation, Hi31ExternalEvent
from app.modules.hi31.router import ANOMALY_WRITE_ROLES, _enforce_dimension_rbac

stage3_4_router = APIRouter(prefix="/api/v1/hi31", tags=["HI 3.1 多维归因与外部关联"])
trace_ingest_router = APIRouter(prefix="/api/trace-ingest/v1", tags=["Trace 外部事件版本化接入 v1"])


def _verify_trace_ingest_key(
    x_trace_ingest_key: Optional[str] = Header(default=None, alias="X-Trace-Ingest-Key"),
) -> str:
    """Dedicated Trace ingest authentication isolated from normal HI user JWTs."""
    expected = os.getenv("HI_TRACE_INGEST_KEY", "demo_trace_ingest_key_hi31")
    if not x_trace_ingest_key or not hmac.compare_digest(x_trace_ingest_key, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="无效的 Trace 外部事件接入凭证 (X-Trace-Ingest-Key)",
        )
    return "trace_v1"


# ---------------------------------------------------------------------------
# Stage 3: Multi-Dimensional Attribution API
# ---------------------------------------------------------------------------
def _serialize_attribution(r: Hi31AttributionRun) -> dict:
    return {
        "id": r.id,
        "run_code": r.run_code,
        "metric_id": r.metric_id,
        "source_caliber": r.source_caliber,
        "algorithm_version": r.algorithm_version,
        "base_period": r.base_period,
        "target_period": r.target_period,
        "scope_type": r.scope_type,
        "scope_id": r.scope_id,
        "drill_dimension": r.drill_dimension,
        "base_value": r.base_value,
        "target_value": r.target_value,
        "total_delta": r.total_delta,
        "residual_value": r.residual_value,
        "attribution_status": r.attribution_status,
        "quality_grade": r.quality_grade,
        "conservation_status": r.conservation_status,
        "input_snapshot_refs": json.loads(r.input_snapshot_refs_json or "[]"),
        "factors": json.loads(r.factors_json or "[]"),
        "validation_result": json.loads(r.validation_result_json or "{}"),
        "validation_error": r.validation_error,
        "disclaimer": r.disclaimer,
        "created_at": r.created_at.isoformat(),
        "demo_only": True,
    }


class AttributionRunRequest(BaseModel):
    metric_id: str = Field(..., min_length=2)
    base_period: str = Field(..., pattern=r"^\d{4}-\d{2}$")
    target_period: str = Field(..., pattern=r"^\d{4}-\d{2}$")
    scope_type: str = Field(default="hospital", pattern=r"^(hospital|department)$")
    scope_id: str = Field(default="ALL", min_length=1, max_length=64)
    drill_dimension: str = Field(default="department", pattern=r"^(department|drg_group|expense_category)$")
    data_batch_version: Optional[str] = None


@stage3_4_router.post("/attributions/run")
def run_hi31_attribution(
    payload: AttributionRunRequest,
    current_user: User = Depends(require_roles(*ANOMALY_WRITE_ROLES)),
    db: Session = Depends(get_db),
):
    scope_type, scope_id = _enforce_dimension_rbac(current_user, payload.scope_type, payload.scope_id)
    if current_user.role == "dept_director" and payload.drill_dimension == "department":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="科主任不可执行跨科室归因下钻")
    svc = AttributionService(db)
    try:
        row = svc.run_attribution(
            metric_id=payload.metric_id,
            base_period=payload.base_period,
            target_period=payload.target_period,
            scope_type=scope_type,
            scope_id=scope_id,
            drill_dimension=payload.drill_dimension,
            data_batch_version=payload.data_batch_version,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _serialize_attribution(row)


@stage3_4_router.get("/attributions")
def list_hi31_attributions(
    metric_id: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(Hi31AttributionRun)
    if metric_id:
        q = q.filter(Hi31AttributionRun.metric_id == metric_id)
    if current_user.role == "dept_director":
        scoped = resolve_department_scope(current_user, None)
        q = q.filter(Hi31AttributionRun.scope_type == "department", Hi31AttributionRun.scope_id == str(scoped))
    rows = q.order_by(Hi31AttributionRun.id.desc()).limit(limit).all()
    return {"demo_only": True, "count": len(rows), "items": [_serialize_attribution(r) for r in rows]}


@stage3_4_router.get("/attributions/{run_id}")
def get_hi31_attribution_detail(
    run_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = db.get(Hi31AttributionRun, run_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="归因记录不存在")
    if current_user.role == "dept_director":
        scoped = resolve_department_scope(current_user, None)
        if row.scope_type != "department" or row.scope_id != str(scoped):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权访问其他科室或全院归因记录")
    return _serialize_attribution(row)


# ---------------------------------------------------------------------------
# Stage 4: External Events (Manual + Trace Ingest v1) & 3-Layer Correlation
# ---------------------------------------------------------------------------
def _serialize_event(e: Hi31ExternalEvent) -> dict:
    return {
        "id": e.id,
        "event_id": e.event_id,
        "event_type": e.event_type,
        "event_name": e.event_name,
        "region": e.region,
        "start_time": e.start_time.isoformat(),
        "end_time": e.end_time.isoformat() if e.end_time else None,
        "published_at": e.published_at.isoformat() if e.published_at else None,
        "observed_at": e.observed_at.isoformat(),
        "status": e.status,
        "observed_or_forecast": e.observed_or_forecast,
        "source": e.source,
        "description": e.description,
        "confidence": e.confidence,
        "version": e.version,
        "ingest_channel": e.ingest_channel,
        "version_history": json.loads(e.version_history_json or "[]"),
        "updated_at": e.updated_at.isoformat(),
        "demo_only": True,
    }


def _serialize_correlation(c: Hi31ExternalCorrelation) -> dict:
    return {
        "id": c.id,
        "event_id": c.event_id,
        "metric_id": c.metric_id,
        "department_id": c.department_id,
        "window_method": c.window_method,
        "event_window_days": c.event_window_days,
        "reference_window_days": c.reference_window_days,
        "observed_avg": c.observed_avg,
        "reference_avg": c.reference_avg,
        "delta_ratio_pct": c.delta_ratio_pct,
        "correlation_status": c.correlation_status,
        "overlapping_events": json.loads(c.overlapping_events_json or "[]"),
        "confounding_notes": c.confounding_notes,
        "analysis_layers": json.loads(c.analysis_layers_json or "{}"),
        "disclaimer": c.disclaimer,
        "created_at": c.created_at.isoformat(),
        "demo_only": True,
    }


class ExternalEventPayload(BaseModel):
    event_id: str = Field(..., min_length=2, max_length=64)
    event_type: str = Field(..., min_length=2, max_length=32)
    event_name: str = Field(..., min_length=1, max_length=200)
    region: str = Field(..., min_length=1, max_length=64)
    start_time: str
    end_time: Optional[str] = None
    published_at: Optional[str] = None
    observed_at: Optional[str] = None
    status: str = Field(..., pattern=r"^(PREDICTED|ONGOING|ENDED|CANCELLED|RETRACTED)$")
    observed_or_forecast: str = Field(default="observed", pattern=r"^(observed|forecast)$")
    source: str = Field(..., min_length=1, max_length=128)
    description: str = Field(default="", max_length=2000)
    confidence: Union[str, float, int] = Field(default="0.80")
    version: int = Field(default=1, ge=1)


class BatchExternalEventsRequest(BaseModel):
    events: List[ExternalEventPayload] = Field(..., min_length=1, max_length=100)


class CorrelationAnalyzeRequest(BaseModel):
    event_id: str = Field(..., min_length=2, max_length=64)
    metric_id: str = Field(default="hosp_outpatient_visits")
    department_id: Optional[int] = None
    hospital_region: Optional[str] = None
    window_days: Optional[int] = Field(default=None, ge=1, le=90)
    data_batch_version: Optional[str] = None


# --- Dedicated Trace Ingest v1 API (isolated auth) ---
@trace_ingest_router.post("/external-events")
def trace_ingest_single_event(
    payload: ExternalEventPayload,
    idempotency_key: Optional[str] = Header(default=None, alias="X-Idempotency-Key"),
    _trace_caller: str = Depends(_verify_trace_ingest_key),
    db: Session = Depends(get_db),
):
    svc = ExternalEventService(db)
    try:
        ev, action = svc.ingest_event(
            payload.model_dump(mode="json"),
            ingest_channel="trace_ingest_v1",
            idempotency_key=idempotency_key,
        )
    except (PayloadConflictError, StaleEventVersionError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"status": "ok", "action": action, "event": _serialize_event(ev)}


@trace_ingest_router.post("/external-events/batch")
def trace_ingest_batch_events(
    payload: BatchExternalEventsRequest,
    _trace_caller: str = Depends(_verify_trace_ingest_key),
    db: Session = Depends(get_db),
):
    svc = ExternalEventService(db)
    results: List[Dict[str, Any]] = []
    succeeded = 0
    failed = 0
    for item in payload.events:
        try:
            ev, action = svc.ingest_event(item.model_dump(mode="json"), ingest_channel="trace_ingest_v1")
            succeeded += 1
            results.append({"event_id": ev.event_id, "status": "ok", "action": action, "version": ev.version})
        except (PayloadConflictError, StaleEventVersionError, ValueError) as exc:
            db.rollback()
            failed += 1
            results.append({"event_id": item.event_id, "status": "error", "detail": str(exc)})
    return {"total": len(payload.events), "succeeded": succeeded, "failed": failed, "results": results}


@trace_ingest_router.get("/external-events")
def trace_list_events(
    limit: int = Query(default=100, ge=1, le=500),
    _trace_caller: str = Depends(_verify_trace_ingest_key),
    db: Session = Depends(get_db),
):
    rows = db.query(Hi31ExternalEvent).order_by(Hi31ExternalEvent.updated_at.desc()).limit(limit).all()
    return {"count": len(rows), "items": [_serialize_event(r) for r in rows]}


@trace_ingest_router.get("/external-events/{event_id}")
def trace_get_event(
    event_id: str,
    _trace_caller: str = Depends(_verify_trace_ingest_key),
    db: Session = Depends(get_db),
):
    row = db.query(Hi31ExternalEvent).filter(Hi31ExternalEvent.event_id == event_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="事件不存在")
    return _serialize_event(row)


# --- HI Internal External Events (Manual offline import + Correlation Analysis, JWT RBAC) ---
@stage3_4_router.post("/external-events/manual")
def hi31_manual_ingest_event(
    payload: ExternalEventPayload,
    current_user: User = Depends(require_roles("super_admin", "dean", "ops_manager")),
    db: Session = Depends(get_db),
):
    svc = ExternalEventService(db)
    try:
        ev, action = svc.ingest_event(payload.model_dump(mode="json"), ingest_channel="manual")
    except (PayloadConflictError, StaleEventVersionError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"status": "ok", "action": action, "event": _serialize_event(ev)}


class SeasonalAutoScanRequest(BaseModel):
    metric_id: str = Field(default="hosp_discharges", max_length=64)
    region: str = Field(default="本院服务区域", max_length=128)
    department_id: Optional[int] = None
    data_batch_version: Optional[str] = None


@stage3_4_router.post("/external-events/auto-scan-seasonal")
def hi31_auto_scan_seasonal_events(
    payload: SeasonalAutoScanRequest,
    current_user: User = Depends(require_roles(*ANOMALY_WRITE_ROLES)),
    db: Session = Depends(get_db),
):
    scoped_dept = resolve_department_scope(current_user, payload.department_id)
    svc = ExternalEventService(db)
    try:
        return svc.auto_scan_seasonal_events(
            metric_id=payload.metric_id,
            region=payload.region,
            department_id=scoped_dept,
            data_batch_version=payload.data_batch_version,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@stage3_4_router.get("/external-events/recent-week-brief")
def hi31_recent_week_external_brief(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return ExternalEventService(db).get_recent_week_brief()


@stage3_4_router.get("/external-events")
def hi31_list_external_events(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    region: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(Hi31ExternalEvent)
    if status_filter:
        q = q.filter(Hi31ExternalEvent.status == status_filter)
    if region:
        q = q.filter(Hi31ExternalEvent.region.contains(region))
    rows = q.order_by(Hi31ExternalEvent.start_time.desc()).limit(limit).all()
    return {"demo_only": True, "count": len(rows), "items": [_serialize_event(r) for r in rows]}


@stage3_4_router.post("/external-correlations/analyze")
def hi31_analyze_external_correlation(
    payload: CorrelationAnalyzeRequest,
    current_user: User = Depends(require_roles(*ANOMALY_WRITE_ROLES)),
    db: Session = Depends(get_db),
):
    scoped_dept = resolve_department_scope(current_user, payload.department_id)
    svc = ExternalEventService(db)
    try:
        row = svc.analyze_correlation(
            event_id=payload.event_id,
            metric_id=payload.metric_id,
            department_id=scoped_dept,
            hospital_region=payload.hospital_region,
            window_days=payload.window_days,
            data_batch_version=payload.data_batch_version,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _serialize_correlation(row)


@stage3_4_router.get("/external-correlations")
def hi31_list_external_correlations(
    event_id: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept = resolve_department_scope(current_user, None)
    q = db.query(Hi31ExternalCorrelation)
    if event_id:
        q = q.filter(Hi31ExternalCorrelation.event_id == event_id)
    if scoped_dept is not None:
        q = q.filter(Hi31ExternalCorrelation.department_id == scoped_dept)
    rows = q.order_by(Hi31ExternalCorrelation.id.desc()).limit(limit).all()
    return {"demo_only": True, "count": len(rows), "items": [_serialize_correlation(r) for r in rows]}
