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


@router.get("/clinical-pathway/variance")
def get_clinical_pathway_variance(
    department_id: Optional[int] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Deterministic clinical pathway LOS & cost variance monitor computed from real DRG cases."""
    from statistics import median
    from app.models.tables import Department, DrgCase

    scoped_dept_id = resolve_department_scope(current_user, department_id)
    q = db.query(DrgCase)
    if scoped_dept_id is not None:
        q = q.filter(DrgCase.department_id == scoped_dept_id)
    cases = q.all()
    dept_map = {d.id: d.name for d in db.query(Department).all()}

    if not cases:
        return {
            "summary": {
                "total_cases": 0,
                "monitored_groups": 0,
                "compliant_rate_pct": 0.0,
                "variance_cases": 0,
                "los_variance_cases": 0,
                "cost_variance_cases": 0,
            },
            "group_benchmarks": [],
            "variance_cases": [],
        }

    by_group: dict[str, list[DrgCase]] = {}
    for c in cases:
        by_group.setdefault(c.drg_code or "UNGROUPED", []).append(c)

    group_benchmarks = []
    variance_rows = []
    los_var_cnt = 0
    cost_var_cnt = 0

    for code, grp_cases in sorted(by_group.items(), key=lambda kv: -len(kv[1])):
        los_list = [int(c.los_days or 1) for c in grp_cases]
        cost_list = [float(c.total_cost or 0.0) for c in grp_cases]
        med_los = float(median(los_list))
        med_cost = float(median(cost_list))
        avg_los = round(sum(los_list) / len(los_list), 2)
        avg_cost = round(sum(cost_list) / len(cost_list), 2)
        los_limit = max(med_los * 1.5, med_los + 3.0)
        cost_limit = med_cost * 1.3 if med_cost > 0 else 1e12

        grp_var = 0
        for c in grp_cases:
            reasons = []
            c_los = int(c.los_days or 1)
            c_cost = float(c.total_cost or 0.0)
            if len(grp_cases) >= 3 and c_los > los_limit:
                reasons.append(f"住院日超标（{c_los}天 > 基准线{los_limit:.1f}天）")
                los_var_cnt += 1
            if len(grp_cases) >= 3 and c_cost > cost_limit:
                reasons.append(f"费用超标（¥{c_cost:,.0f} > 基准线¥{cost_limit:,.0f}）")
                cost_var_cnt += 1
            if reasons:
                grp_var += 1
                variance_rows.append({
                    "case_no": c.case_no,
                    "department_name": dept_map.get(c.department_id, "未知科室"),
                    "drg_code": code,
                    "drg_name": c.drg_name,
                    "physician_name": c.physician_name,
                    "los_days": c_los,
                    "group_median_los": round(med_los, 1),
                    "total_cost": round(c_cost, 2),
                    "group_median_cost": round(med_cost, 2),
                    "profit_loss": round(float(c.profit_loss or 0.0), 2),
                    "variance_reason": "；".join(reasons),
                })

        if len(grp_cases) >= 3:
            group_benchmarks.append({
                "drg_code": code,
                "drg_name": grp_cases[0].drg_name,
                "case_count": len(grp_cases),
                "median_los": round(med_los, 1),
                "avg_los": avg_los,
                "median_cost": round(med_cost, 2),
                "avg_cost": avg_cost,
                "variance_count": grp_var,
                "compliant_rate_pct": round((1 - grp_var / len(grp_cases)) * 100.0, 1),
            })

    variance_rows.sort(key=lambda r: (r["profit_loss"], -r["total_cost"]))
    total_var = len(variance_rows)
    return {
        "summary": {
            "total_cases": len(cases),
            "monitored_groups": len(group_benchmarks),
            "compliant_rate_pct": round((1 - total_var / len(cases)) * 100.0, 1),
            "variance_cases": total_var,
            "los_variance_cases": los_var_cnt,
            "cost_variance_cases": cost_var_cnt,
        },
        "group_benchmarks": group_benchmarks[:60],
        "variance_cases": variance_rows[:200],
    }
