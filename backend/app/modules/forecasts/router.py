"""Module 10: Deterministic Trend Forecast & Scenario Simulation API (HI 2.0, DEMO_ONLY)."""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, resolve_department_scope
from app.models.tables import User
from app.modules.analysis_core.service import _aggregate_monthly_ops

router = APIRouter(prefix="/api/v1/forecasts", tags=["经营预测与情景模拟"])


def _q2(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@router.get("/simulate")
def simulate_forecast(
    metric_id: str = Query(
        default="hosp_medical_revenue",
        pattern="^(hosp_medical_revenue|hosp_operating_balance|hosp_outpatient_visits|hosp_discharges)$",
    ),
    horizon_months: int = Query(default=3, ge=1, le=6),
    growth_delta_pct: float = Query(default=0.0, ge=-30.0, le=30.0),
    department_id: Optional[int] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, department_id)
    monthly, _ = _aggregate_monthly_ops(db, department_id=scoped_dept_id)
    full_months = [(ym, b) for ym, b in monthly.items() if not b["is_partial_month"]]

    if len(full_months) < 3:
        return {
            "demo_only": True,
            "status": "insufficient_data",
            "message": "完整自然月样本不足 3 个月，拒绝输出预测结果。",
            "forecast": [],
        }

    def _extract(b) -> Decimal:
        if metric_id == "hosp_medical_revenue":
            return _q2(b["revenue"])
        if metric_id == "hosp_operating_balance":
            return _q2(b["revenue"] - b["expense"])
        if metric_id == "hosp_outpatient_visits":
            return b["outpatient_visits"]
        return b["discharges"]

    recent = full_months[-6:]
    series = [{"month": ym, "actual": str(_extract(b))} for ym, b in recent]
    vals = [_extract(b) for _, b in recent]
    avg_val = sum(vals, Decimal("0")) / Decimal(len(vals))
    # Simple deterministic linear drift from first to last recent month
    drift = (vals[-1] - vals[0]) / Decimal(max(1, len(vals) - 1))

    last_ym = recent[-1][0]
    y, m = int(last_ym[:4]), int(last_ym[5:7])
    scenario_factor = Decimal("1") + (Decimal(str(growth_delta_pct)) / Decimal("100"))

    forecast = []
    for step in range(1, horizon_months + 1):
        m += 1
        if m > 12:
            m = 1
            y += 1
        ym_next = f"{y:04d}-{m:02d}"
        base = _q2(max(Decimal("0"), vals[-1] + drift * Decimal(step)))
        sim = _q2(base * scenario_factor)
        low = _q2(sim * Decimal("0.92"))
        high = _q2(sim * Decimal("1.08"))
        forecast.append(
            {
                "month": ym_next,
                "baseline": str(base),
                "simulated": str(sim),
                "ci_low": str(low),
                "ci_high": str(high),
            }
        )

    return {
        "demo_only": True,
        "status": "available",
        "model_version": "deterministic_linear_drift_v1.0",
        "metric_id": metric_id,
        "growth_delta_pct": growth_delta_pct,
        "assumptions": [
            "基于近 6 个完整自然月线性漂移外推，置信区间按 ±8% 示范带宽估算。",
            "DEMO_ONLY 演示模拟，不代表真实医院财务预测，未纳入突发公共卫生或政策变动。",
        ],
        "historical_mean": str(_q2(avg_val)),
        "history": series,
        "forecast": forecast,
    }
