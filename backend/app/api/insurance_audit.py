from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, resolve_department_scope
from app.models.tables import DrgCase, User
from app.modules.insurance_audit.service import audit_single_case, list_audited_cases

router = APIRouter(prefix="/api/v1/insurance-audit", tags=["医保五合理核查"])


@router.get("/cases")
def get_audit_cases(
    department_id: Optional[int] = Query(default=None),
    only_flagged: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    return list_audited_cases(db, scoped_dept_id, only_flagged)


@router.get("/cases/{case_no}")
def get_single_audit(
    case_no: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, None)
    q = db.query(DrgCase).filter(DrgCase.case_no == case_no)
    if scoped_dept_id is not None:
        q = q.filter(DrgCase.department_id == scoped_dept_id)
    case = q.first()
    if not case:
        raise HTTPException(status_code=404, detail="未找到该病案号或无权查看该科室病例")

    same_grp = db.query(DrgCase).filter(DrgCase.drg_code == case.drg_code).all()
    avg_los = sum(x.los_days for x in same_grp) / len(same_grp) if same_grp else float(case.los_days)
    return audit_single_case(db, case, avg_los)
