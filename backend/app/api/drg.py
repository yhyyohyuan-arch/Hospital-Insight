from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, resolve_department_scope
from app.models.tables import User
from app.modules.drg.service import (
    build_drg_group_comparison,
    build_drg_overview,
    get_single_case_detail,
)

router = APIRouter(prefix="/api/v1/drg", tags=["DRG 运营分析"])


@router.get("/overview")
def get_drg_overview(
    department_id: Optional[int] = Query(default=None),
    start_month: Optional[str] = Query(default=None),
    end_month: Optional[str] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    return build_drg_overview(db, scoped_dept_id, start_month, end_month)


@router.get("/groups/{drg_code}/compare")
def compare_drg_group(
    drg_code: str,
    department_id: Optional[int] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    return build_drg_group_comparison(db, drg_code, scoped_dept_id)


@router.get("/cases/{case_no}")
def get_case_detail(
    case_no: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, None)
    detail = get_single_case_detail(db, case_no, scoped_dept_id)
    if not detail:
        raise HTTPException(status_code=404, detail="未找到该病案号或当前角色无权查看该科室病例")
    return detail
