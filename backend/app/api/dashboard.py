from datetime import date
from typing import Optional
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, resolve_department_scope
from app.models.tables import User
from app.modules.dashboard.service import build_overview_dashboard

router = APIRouter(prefix="/api/v1/dashboard", tags=["全院经营驾驶舱"])


@router.get("/overview")
def get_overview(
    period: str = Query(default="month", pattern="^(day|week|month|year)$"),
    anchor_date: Optional[date] = Query(default=None),
    department_id: Optional[int] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    return build_overview_dashboard(
        db=db,
        period=period,
        anchor_date=anchor_date,
        department_id=scoped_dept_id,
    )
