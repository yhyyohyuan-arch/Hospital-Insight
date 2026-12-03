from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, resolve_department_scope
from app.models.tables import User
from app.modules.department_analytics.service import (
    build_department_detail,
    build_department_panorama,
)

router = APIRouter(prefix="/api/v1/departments/analytics", tags=["科室经营分析中心"])


@router.get("/panorama")
def get_department_panorama(
    month: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, None)
    return build_department_panorama(db=db, month=month, scoped_department_id=scoped_dept_id)


@router.get("/{department_id}/detail")
def get_department_detail(
    department_id: int,
    month: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    target_id = scoped_dept_id if scoped_dept_id is not None else department_id
    detail = build_department_detail(db=db, department_id=target_id, month=month)
    if not detail:
        raise HTTPException(status_code=404, detail="未找到指定科室")
    return detail
