"""External Events & Correlation API Router (Stage E, DEMO_ONLY)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, resolve_department_scope
from app.models.tables import User
from app.modules.external_events.service import (
    analyze_event_correlation,
    list_external_events,
)

router = APIRouter(prefix="/api/v1/external-events", tags=["外部环境关联分析"])


@router.get("")
def get_external_events(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    items = list_external_events(db)
    return {
        "demo_only": True,
        "trace_connected": False,
        "count": len(items),
        "items": items,
    }


@router.get("/{event_id}/correlation")
def get_external_event_correlation(
    event_id: str,
    department_id: Optional[int] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    return analyze_event_correlation(
        db=db,
        event_id=event_id,
        scoped_dept_id=scoped_dept_id,
    )
