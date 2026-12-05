from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, resolve_department_scope
from app.models.tables import User
from app.modules.drg_intelligence.opportunity_service import build_opportunities_overview

opportunity_router = APIRouter(
    prefix="/api/v1/drg-intel/opportunities",
    tags=["DRG 经营改善机会识别 (Task 04.2.5)"],
)


@opportunity_router.get("/overview")
def get_opportunities_overview(
    month: Optional[str] = Query(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    department_id: Optional[int] = Query(default=None, ge=1),
    drg_version: Optional[str] = Query(default=None),
    drg_code: Optional[str] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    return build_opportunities_overview(
        db=db,
        month=month,
        department_id=scoped_dept_id,
        drg_version=drg_version,
        drg_code=drg_code,
    )
