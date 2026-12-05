"""Module 03: Budget & Operating Targets API (HI 2.0, DEMO_ONLY)."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, resolve_department_scope
from app.models.tables import User
from app.modules.analysis_core.service import _aggregate_monthly_ops
from app.modules.hi2_models import Hi2BudgetTarget

router = APIRouter(prefix="/api/v1/targets", tags=["经营目标与预算执行"])


def _q2(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _q4(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


class CreateTargetRequest(BaseModel):
    period_type: str = Field(..., pattern="^(annual|quarterly|monthly)$")
    period_label: str = Field(..., min_length=4, max_length=16)
    department_id: Optional[int] = None
    metric_id: str = Field(..., min_length=1)
    target_value: Decimal
    unit: str = Field(..., min_length=1)
    notes: Optional[str] = None


@router.get("")
def list_targets_with_execution(
    department_id: Optional[int] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    q = db.query(Hi2BudgetTarget).order_by(Hi2BudgetTarget.id.asc())
    if scoped_dept_id is not None:
        q = q.filter(Hi2BudgetTarget.department_id == scoped_dept_id)
    rows = q.all()

    monthly, _ = _aggregate_monthly_ops(db, department_id=scoped_dept_id)

    def _actual_for(metric_id: str, period_type: str, period_label: str) -> Optional[Decimal]:
        buckets = []
        if period_type == "monthly" and period_label in monthly:
            buckets = [monthly[period_label]]
        elif period_type == "annual":
            buckets = [v for ym, v in monthly.items() if ym.startswith(period_label)]
        if not buckets:
            return None
        if metric_id == "hosp_medical_revenue":
            return _q2(sum((b["revenue"] for b in buckets), Decimal("0")))
        if metric_id == "hosp_operating_balance":
            return _q2(sum((b["revenue"] - b["expense"] for b in buckets), Decimal("0")))
        if metric_id == "hosp_outpatient_visits":
            return sum((b["outpatient_visits"] for b in buckets), Decimal("0"))
        if metric_id == "hosp_discharges":
            return sum((b["discharges"] for b in buckets), Decimal("0"))
        return None

    items = []
    for r in rows:
        tgt = Decimal(r.target_value)
        act = _actual_for(r.metric_id, r.period_type, r.period_label)
        variance = _q2(act - tgt) if act is not None else None
        achievement = _q4(act / tgt) if (act is not None and tgt > 0) else None
        items.append(
            {
                "id": r.id,
                "target_code": r.target_code,
                "period_type": r.period_type,
                "period_label": r.period_label,
                "department_id": r.department_id,
                "metric_id": r.metric_id,
                "target_value": str(tgt),
                "actual_value": str(act) if act is not None else None,
                "variance": str(variance) if variance is not None else None,
                "achievement_ratio": str(achievement) if achievement is not None else None,
                "unit": r.unit,
                "version": r.version,
                "notes": r.notes,
                "demo_only": r.demo_only,
            }
        )
    return {"demo_only": True, "count": len(items), "items": items}


@router.post("")
def create_target(
    payload: CreateTargetRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, payload.department_id)
    row = Hi2BudgetTarget(
        target_code=f"TGT-{uuid.uuid4().hex[:8].upper()}",
        period_type=payload.period_type,
        period_label=payload.period_label,
        department_id=scoped_dept_id,
        metric_id=payload.metric_id,
        target_value=str(payload.target_value),
        unit=payload.unit,
        version=1,
        notes=payload.notes or "DEMO_ONLY 模拟目标",
        demo_only=True,
        updated_at=datetime.now(timezone.utc),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {
        "demo_only": True,
        "item": {
            "id": row.id,
            "target_code": row.target_code,
            "period_type": row.period_type,
            "period_label": row.period_label,
            "metric_id": row.metric_id,
            "target_value": row.target_value,
            "unit": row.unit,
        },
    }
