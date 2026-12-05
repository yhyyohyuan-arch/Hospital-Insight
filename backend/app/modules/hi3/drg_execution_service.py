"""Stage 3: Deterministic DRG Execution Quality Analysis Service.

100% deterministic calculations directly from existing drg_intel_* tables
and hi3_* compliance/remediation tables. No LLM-fabricated metrics.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from sqlalchemy.orm import Session

from app.models.tables import Department
from app.modules.drg_intelligence.models import (
    DrgIntelCase,
    DrgIntelCaseGrouping,
    DrgIntelClinicalProfile,
    DrgIntelExpenseItem,
    DrgIntelGroup,
    DrgIntelSettlement,
)
from app.modules.hi3.models import Hi3ClinicalOrder, Hi3ComplianceAlert, Hi3RemediationTask


def _round2(val: float) -> float:
    return round(float(val), 2)


def get_drg_execution_overview(db: Session, department_name: str | None = None) -> dict[str, Any]:
    """Compute hospital-wide or department-scoped DRG execution quality metrics."""
    dept_map = {d.id: d.name for d in db.query(Department).all()}
    dept_id_by_name = {d.name: d.id for d in db.query(Department).all()}
    cases_q = db.query(DrgIntelCase)
    if department_name and department_name in dept_id_by_name:
        cases_q = cases_q.filter(DrgIntelCase.department_id == dept_id_by_name[department_name])
    cases = cases_q.all()

    if not cases:
        return {
            "demo_only": True,
            "total_cases": 0,
            "coding_quality_score": 0.0,
            "grouping_consistency_rate": 0.0,
            "abnormal_cost_case_count": 0,
            "total_settlement_balance": 0.0,
            "cost_structure": {},
            "departments": [],
            "remediation_linked_count": 0,
        }

    case_ids = [c.id for c in cases]
    groupings = {
        g.case_id: g
        for g in db.query(DrgIntelCaseGrouping).filter(DrgIntelCaseGrouping.case_id.in_(case_ids)).all()
    }
    groups = {g.id: g for g in db.query(DrgIntelGroup).all()}
    settlements = {
        s.case_id: s
        for s in db.query(DrgIntelSettlement).filter(DrgIntelSettlement.case_id.in_(case_ids)).all()
    }
    profiles = {
        p.case_id: p
        for p in db.query(DrgIntelClinicalProfile).filter(DrgIntelClinicalProfile.case_id.in_(case_ids)).all()
    }
    expenses = db.query(DrgIntelExpenseItem).filter(DrgIntelExpenseItem.case_id.in_(case_ids)).all()

    exp_by_case: dict[int, list[DrgIntelExpenseItem]] = defaultdict(list)
    cost_structure: dict[str, float] = defaultdict(float)
    for item in expenses:
        exp_by_case[item.case_id].append(item)
        cat = item.standard_category or "other"
        cost_structure[cat] += float(item.raw_amount or 0.0)

    # Group-level mean cost for deterministic abnormal resource consumption detection (>1.35x group mean)
    group_costs: dict[int, list[float]] = defaultdict(list)
    for c in cases:
        g = groupings.get(c.id)
        s = settlements.get(c.id)
        if g and g.drg_group_id and s and s.actual_total_cost is not None:
            group_costs[g.drg_group_id].append(float(s.actual_total_cost))
    group_mean = {gid: (sum(vals) / len(vals)) for gid, vals in group_costs.items() if vals}

    coding_scores: list[float] = []
    consistent_count = 0
    abnormal_cost_count = 0
    total_balance = 0.0
    dept_agg: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"department_name": "", "case_count": 0, "coding_sum": 0.0, "consistent": 0, "abnormal_cost": 0, "balance": 0.0}
    )

    for c in cases:
        g = groupings.get(c.id)
        s = settlements.get(c.id)
        p = profiles.get(c.id)
        d_name = dept_map.get(c.department_id, f"科室{c.department_id}")
        # Deterministic front-page & coding quality score (0-100)
        score = 100.0
        if not p or not p.main_diag_code:
            score -= 35.0
        if not p or not p.main_diag_name:
            score -= 10.0
        if (c.los_days or 0) <= 0:
            score -= 10.0
        if not g:
            score -= 20.0
        score = max(0.0, score)
        coding_scores.append(score)

        # Grouping vs clinical process consistency
        is_consistent = bool(g and p and p.main_diag_code)
        if is_consistent:
            consistent_count += 1

        # Abnormal cost vs DRG group mean
        actual_cost = float(s.actual_total_cost or 0.0) if s else 0.0
        mean_cost = group_mean.get(g.drg_group_id, 0.0) if g and g.drg_group_id else 0.0
        is_abnormal = bool(mean_cost > 0 and actual_cost > mean_cost * 1.35)
        if is_abnormal:
            abnormal_cost_count += 1

        bal = float(s.drg_balance or 0.0) if s else 0.0
        total_balance += bal

        d = dept_agg[d_name]
        d["department_name"] = d_name
        d["case_count"] += 1
        d["coding_sum"] += score
        d["consistent"] += 1 if is_consistent else 0
        d["abnormal_cost"] += 1 if is_abnormal else 0
        d["balance"] += bal

    departments = [
        {
            "department_name": d["department_name"],
            "case_count": d["case_count"],
            "coding_quality_score": _round2(d["coding_sum"] / d["case_count"]),
            "grouping_consistency_rate": _round2(100.0 * d["consistent"] / d["case_count"]),
            "abnormal_cost_case_count": d["abnormal_cost"],
            "settlement_balance": _round2(d["balance"]),
        }
        for d in sorted(dept_agg.values(), key=lambda x: x["balance"])
    ]

    remediation_linked = (
        db.query(Hi3RemediationTask)
        .filter(Hi3RemediationTask.source_type.in_(["drg_execution", "compliance_alert", "drg_diff"]))
        .count()
    )

    return {
        "demo_only": True,
        "total_cases": len(cases),
        "coding_quality_score": _round2(sum(coding_scores) / len(coding_scores)),
        "grouping_consistency_rate": _round2(100.0 * consistent_count / len(cases)),
        "abnormal_cost_case_count": abnormal_cost_count,
        "total_settlement_balance": _round2(total_balance),
        "cost_structure": {k: _round2(v) for k, v in cost_structure.items()},
        "departments": departments,
        "remediation_linked_count": remediation_linked,
    }


def list_drg_execution_cases(
    db: Session,
    department_name: str | None = None,
    only_abnormal: bool = False,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """List cases with deterministic coding quality, DRG group, cost variance and alert counts."""
    dept_map = {d.id: d.name for d in db.query(Department).all()}
    dept_id_by_name = {d.name: d.id for d in db.query(Department).all()}
    q = db.query(DrgIntelCase)
    if department_name and department_name in dept_id_by_name:
        q = q.filter(DrgIntelCase.department_id == dept_id_by_name[department_name])
    cases = q.order_by(DrgIntelCase.id.desc()).limit(limit).all()
    if not cases:
        return []

    case_ids = [c.id for c in cases]
    groupings = {
        g.case_id: g
        for g in db.query(DrgIntelCaseGrouping).filter(DrgIntelCaseGrouping.case_id.in_(case_ids)).all()
    }
    groups = {g.id: g for g in db.query(DrgIntelGroup).all()}
    settlements = {
        s.case_id: s
        for s in db.query(DrgIntelSettlement).filter(DrgIntelSettlement.case_id.in_(case_ids)).all()
    }
    profiles = {
        p.case_id: p
        for p in db.query(DrgIntelClinicalProfile).filter(DrgIntelClinicalProfile.case_id.in_(case_ids)).all()
    }
    alerts_by_case: dict[str, int] = defaultdict(int)
    for a in db.query(Hi3ComplianceAlert).all():
        alerts_by_case[a.case_code] += 1

    results: list[dict[str, Any]] = []
    for c in cases:
        g = groupings.get(c.id)
        grp = groups.get(g.drg_group_id) if g and g.drg_group_id else None
        s = settlements.get(c.id)
        p = profiles.get(c.id)
        std_cost = float(grp.benchmark_rate or 0.0) * float(grp.base_weight or 1.0) if grp else 0.0
        total_cost = float(s.actual_total_cost or 0.0) if s else 0.0
        bal = float(s.drg_balance or 0.0) if s else 0.0
        variance_ratio = _round2((total_cost - std_cost) / std_cost * 100.0) if std_cost > 0 else 0.0
        is_abnormal = variance_ratio > 20.0 or bal < -1500.0
        if only_abnormal and not is_abnormal:
            continue

        results.append(
            {
                "case_id": c.id,
                "case_code": c.case_no,
                "department_name": dept_map.get(c.department_id, f"科室{c.department_id}"),
                "drg_code": grp.drg_code if grp else "UNGROUPED",
                "drg_name": grp.drg_name if grp else "未分组",
                "primary_diag_code": p.main_diag_code if p else None,
                "primary_diag_name": p.main_diag_name if p else None,
                "primary_proc_code": None,
                "los_days": c.los_days,
                "total_cost": _round2(total_cost),
                "benchmark_cost": _round2(std_cost),
                "cost_variance_pct": variance_ratio,
                "settlement_balance": _round2(bal),
                "is_abnormal": is_abnormal,
                "compliance_alert_count": alerts_by_case.get(c.case_no, 0),
            }
        )
    return results


def get_drg_execution_case_detail(db: Session, case_id: int) -> dict[str, Any]:
    """Drill down to a single case's expense structure, clinical orders and compliance alerts."""
    c = db.query(DrgIntelCase).filter(DrgIntelCase.id == case_id).first()
    if not c:
        raise ValueError(f"Case {case_id} not found")
    dept = db.query(Department).filter(Department.id == c.department_id).first()
    g = db.query(DrgIntelCaseGrouping).filter(DrgIntelCaseGrouping.case_id == c.id).first()
    grp = db.query(DrgIntelGroup).filter(DrgIntelGroup.id == g.drg_group_id).first() if (g and g.drg_group_id) else None
    s = db.query(DrgIntelSettlement).filter(DrgIntelSettlement.case_id == c.id).first()
    p = db.query(DrgIntelClinicalProfile).filter(DrgIntelClinicalProfile.case_id == c.id).first()
    expenses = db.query(DrgIntelExpenseItem).filter(DrgIntelExpenseItem.case_id == c.id).all()
    orders = db.query(Hi3ClinicalOrder).filter(Hi3ClinicalOrder.case_code == c.case_no).all()
    alerts = db.query(Hi3ComplianceAlert).filter(Hi3ComplianceAlert.case_code == c.case_no).all()

    return {
        "demo_only": True,
        "case": {
            "case_id": c.id,
            "case_code": c.case_no,
            "department_name": dept.name if dept else f"科室{c.department_id}",
            "drg_code": grp.drg_code if grp else "UNGROUPED",
            "drg_name": grp.drg_name if grp else "未分组",
            "primary_diag_code": p.main_diag_code if p else None,
            "primary_diag_name": p.main_diag_name if p else None,
            "primary_proc_code": None,
            "los_days": c.los_days,
            "total_cost": _round2(float(s.actual_total_cost or 0.0)) if s else 0.0,
            "settlement_balance": _round2(float(s.drg_balance or 0.0)) if s else 0.0,
        },
        "expenses": [
            {
                "category_code": e.standard_category,
                "item_name": e.raw_item_name,
                "amount": _round2(float(e.raw_amount or 0.0)),
            }
            for e in expenses
        ],
        "orders": [
            {
                "order_no": o.order_no,
                "order_category": o.order_category,
                "item_name": o.item_name,
                "order_status": o.order_status,
                "planned_qty": o.planned_qty,
            }
            for o in orders
        ],
        "alerts": [
            {
                "id": a.id,
                "alert_code": a.alert_code,
                "alert_type": a.alert_type,
                "risk_level": a.risk_level,
                "title": a.title,
                "review_status": a.review_status,
                "disclaimer": a.disclaimer,
            }
            for a in alerts
        ],
    }
