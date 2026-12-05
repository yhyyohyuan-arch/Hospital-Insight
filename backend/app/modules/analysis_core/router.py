"""Unified Business Analysis & Cockpit API Router (Stage B + Stage D)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, resolve_department_scope
from app.models.tables import User
from app.modules.analysis_core.metric_registry import DEFAULT_METRIC_REGISTRY
from app.modules.analysis_core.service import (
    build_cockpit_summary,
    generate_unified_analyses,
    get_analysis_detail_with_scope_check,
)

router = APIRouter(prefix="/api/v1/analysis", tags=["统一经营分析与驾驶舱"])


@router.get("/metrics")
def list_registered_metrics(
    category: Optional[str] = Query(default=None),
    current_user: User = Depends(get_current_user),
):
    items = DEFAULT_METRIC_REGISTRY.list_all(category=category)
    return {
        "demo_only": True,
        "count": len(items),
        "items": [m.model_dump(mode="json") for m in items],
    }


@router.get("/cockpit")
def get_upgraded_cockpit(
    department_id: Optional[int] = Query(default=None),
    month: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    return build_cockpit_summary(db=db, department_id=scoped_dept_id, month=month)


@router.get("/results")
def list_analysis_results(
    department_id: Optional[int] = Query(default=None),
    month: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    analyses, evidences = generate_unified_analyses(db=db, department_id=scoped_dept_id, month=month)
    return {
        "demo_only": True,
        "count": len(analyses),
        "items": [a.model_dump(mode="json") for a in analyses],
        "evidences": {k: v.model_dump(mode="json") for k, v in evidences.items()},
    }


@router.get("/results/{analysis_id:path}")
def get_analysis_result_detail(
    analysis_id: str,
    department_id: Optional[int] = Query(default=None),
    month: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    return get_analysis_detail_with_scope_check(
        db=db,
        analysis_id=analysis_id,
        scoped_dept_id=scoped_dept_id,
        month=month,
    )
