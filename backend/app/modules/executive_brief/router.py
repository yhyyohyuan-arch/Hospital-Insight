"""Executive Brief API Router (Stage C)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, resolve_department_scope
from app.models.tables import User
from app.modules.executive_brief.schemas import BriefBusinessStatus, BriefUserReadStatus
from app.modules.executive_brief.service import (
    list_executive_briefs,
    transition_business_status,
    update_user_read_status,
)

router = APIRouter(prefix="/api/v1/executive-briefs", tags=["院长经营速报"])


class BriefBusinessTransitionRequest(BaseModel):
    business_status: BriefBusinessStatus


class BriefReadStatusRequest(BaseModel):
    user_read_status: BriefUserReadStatus


@router.get("")
def get_executive_briefs(
    department_id: Optional[int] = Query(default=None),
    month: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    limit: int = Query(default=3, ge=1, le=5),
    include_dismissed: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    items = list_executive_briefs(
        db=db,
        user_id=current_user.id,
        scoped_dept_id=scoped_dept_id,
        month=month,
        limit=limit,
        include_dismissed=include_dismissed,
    )
    return {
        "demo_only": True,
        "default_limit": 3,
        "max_limit": 5,
        "count": len(items),
        "items": items,
    }


@router.post("/{brief_id:path}/business-status")
def post_brief_business_status(
    brief_id: str,
    payload: BriefBusinessTransitionRequest,
    department_id: Optional[int] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    updated = transition_business_status(
        db=db,
        brief_id=brief_id,
        target_status=payload.business_status,
        user_id=current_user.id,
        scoped_dept_id=scoped_dept_id,
    )
    return {"demo_only": True, "item": updated}


@router.post("/{brief_id:path}/read-status")
def post_brief_read_status(
    brief_id: str,
    payload: BriefReadStatusRequest,
    department_id: Optional[int] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    updated = update_user_read_status(
        db=db,
        brief_id=brief_id,
        target_read_status=payload.user_read_status,
        user_id=current_user.id,
        scoped_dept_id=scoped_dept_id,
    )
    return {"demo_only": True, "item": updated}
