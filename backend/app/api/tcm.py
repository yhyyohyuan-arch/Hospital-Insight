from typing import Optional
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, resolve_department_scope
from app.models.tables import User
from app.modules.tcm.service import build_drg30_simulation, build_tcm_overview

router = APIRouter(prefix="/api/v1/tcm", tags=["中医特色与 DRG 3.0"])


@router.get("/overview")
def get_tcm_overview(
    department_id: Optional[int] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    return build_tcm_overview(db, scoped_dept_id)


@router.get("/drg30-simulation")
def get_drg30_simulation(
    department_id: Optional[int] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    return build_drg30_simulation(db, scoped_dept_id)
