"""Improvement Tracking API Router (Stage F + HI 2.0 SQLite Persistence)."""

from __future__ import annotations

from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, resolve_department_scope
from app.models.tables import User
from app.modules.improvement_tracking.schemas import ImprovementDirection
from app.modules.improvement_tracking.service import (
    add_improvement_observation,
    create_improvement_case,
    get_improvement_case_detail,
    list_improvement_cases,
)

router = APIRouter(prefix="/api/v1/improvements", tags=["经营改进追踪"])


class CreateImprovementRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    source_analysis_id: str = Field(..., min_length=1)
    source_brief_id: Optional[str] = None
    target_metric_id: str = Field(..., min_length=1)
    improvement_direction: ImprovementDirection
    department_id: Optional[int] = None
    department_name: Optional[str] = None
    baseline_window: str = Field(..., min_length=1)
    baseline_value: Decimal
    baseline_unit: str = Field(..., min_length=1)
    baseline_sample_size: int = Field(default=20, ge=0)


class AddObservationRequest(BaseModel):
    window_label: str = Field(..., min_length=1)
    observed_value: Decimal
    observed_unit: str = Field(..., min_length=1)
    sample_size: int = Field(default=20, ge=0)


@router.get("")
def get_improvements(
    department_id: Optional[int] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    items = list_improvement_cases(db=db, scoped_dept_id=scoped_dept_id)
    return {
        "demo_only": True,
        "storage_mode": "sqlite_persistent_hi2",
        "count": len(items),
        "items": items,
    }


@router.post("")
def post_improvement(
    payload: CreateImprovementRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, payload.department_id)
    return create_improvement_case(
        db=db,
        title=payload.title,
        source_analysis_id=payload.source_analysis_id,
        source_brief_id=payload.source_brief_id,
        target_metric_id=payload.target_metric_id,
        improvement_direction=payload.improvement_direction,
        department_id=scoped_dept_id,
        department_name=payload.department_name,
        owner_role=current_user.role,
        baseline_window=payload.baseline_window,
        baseline_value=payload.baseline_value,
        baseline_unit=payload.baseline_unit,
        baseline_sample_size=payload.baseline_sample_size,
    )


@router.get("/{case_id}")
def get_improvement_detail(
    case_id: str,
    department_id: Optional[int] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    return get_improvement_case_detail(db=db, case_id=case_id, scoped_dept_id=scoped_dept_id)


@router.post("/{case_id}/observations")
def post_improvement_observation(
    case_id: str,
    payload: AddObservationRequest,
    department_id: Optional[int] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    return add_improvement_observation(
        db=db,
        case_id=case_id,
        scoped_dept_id=scoped_dept_id,
        window_label=payload.window_label,
        observed_value=payload.observed_value,
        observed_unit=payload.observed_unit,
        sample_size=payload.sample_size,
    )
