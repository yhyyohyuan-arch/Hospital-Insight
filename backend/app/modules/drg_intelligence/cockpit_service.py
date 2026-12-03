from collections import defaultdict
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models.tables import Department
from app.modules.drg_intelligence.calculations import (
    ZERO,
    calc_completeness_pct,
    calc_cv_pct,
    calc_drg_balance,
    calc_mean,
    calc_stdev,
    calc_surplus_ratio_pct,
    sum_money,
    to_decimal,
)
from app.modules.drg_intelligence.models import (
    DrgIntelCase,
    DrgIntelCaseGrouping,
    DrgIntelClinicalProfile,
    DrgIntelExpenseCategory,
    DrgIntelExpenseItem,
    DrgIntelGroup,
    DrgIntelSettlement,
)
from app.modules.drg_intelligence.seed_synthetic import DRG_VERSION

DEMO_POLICY_META = {
    "is_demo": True,
    "grouping_scheme": DRG_VERSION,
    "policy_status": "DEMO_ONLY",
    "policy_disclaimer": "该分组版本仅为模拟数据标签，不代表当前地区实际医保政策或有效支付标准。",
}

MIN_RELIABLE_SAMPLE = 5
MIN_RELIABLE_COMPLETENESS_PCT = 70.0


def _d2f(val: Optional[Decimal]) -> Optional[float]:
    return float(val) if val is not None else None


def _compute_group_priority(
    case_count: int,
    settled_count: int,
    completeness_pct: Optional[float],
    drg_balance: Optional[Decimal],
    loss_case_ratio_pct: Optional[float],
    cost_cv_pct: Optional[float],
    trend_delta_pct: Optional[float],
) -> tuple[float, str, str]:
    """
    Transparent multi-dimensional priority scoring (0~100):
    Prevents small-sample or low-completeness groups from being ranked at the top.
    Returns: (priority_score, priority_tier, group_outcome_status)
    """
    if settled_count == 0 or drg_balance is None:
        return 0.0, "数据不足/无法判断", "无法判断"

    outcome = "盈利" if drg_balance > ZERO else ("亏损" if drg_balance < ZERO else "持平")

    if case_count < MIN_RELIABLE_SAMPLE or (completeness_pct is not None and completeness_pct < MIN_RELIABLE_COMPLETENESS_PCT):
        return 10.0, "样本或数据不足", outcome

    # 1. Economic pressure (0~35)
    loss_pressure = 0.0
    if drg_balance < ZERO:
        loss_pressure = min(35.0, float(abs(drg_balance) / Decimal("600")))
    # 2. Loss case ratio (0~25)
    loss_ratio_score = min(25.0, (loss_case_ratio_pct or 0.0) * 0.35)
    # 3. Volume weight (0~20) — higher case volume deserves higher management priority
    volume_score = min(20.0, (case_count / 30.0) * 20.0)
    # 4. Dispersion / CV (0~10)
    cv_score = min(10.0, max(0.0, ((cost_cv_pct or 0.0) - 10.0) * 0.5))
    # 5. Recent deterioration (0~10)
    deter_score = min(10.0, abs(trend_delta_pct) * 0.6) if (trend_delta_pct is not None and trend_delta_pct < -2.0) else 0.0

    score = round(loss_pressure + loss_ratio_score + volume_score + cv_score + deter_score, 2)
    if score >= 50.0:
        tier = "优先关注"
    elif score >= 30.0:
        tier = "持续观察"
    else:
        tier = "平稳运行"
    return score, tier, outcome


def build_cockpit_overview(
    db: Session,
    month: Optional[str] = None,
    department_id: Optional[int] = None,
    drg_version: Optional[str] = None,
    drg_code: Optional[str] = None,
    sort_by: str = "priority_score",
) -> dict[str, Any]:
    dept_map = {d.id: d for d in db.query(Department).all()}

    q_groups = db.query(DrgIntelGroup)
    if department_id is not None:
        q_groups = q_groups.filter(DrgIntelGroup.department_id == department_id)
    if drg_version:
        q_groups = q_groups.filter(DrgIntelGroup.drg_version == drg_version)
    if drg_code:
        q_groups = q_groups.filter(DrgIntelGroup.drg_code == drg_code)
    groups = q_groups.order_by(DrgIntelGroup.drg_code.asc()).all()
    group_by_id = {g.id: g for g in groups}

    # Fetch cases within scope (unfiltered by month first for trend calculation)
    q_cases_all = db.query(DrgIntelCase)
    if department_id is not None:
        q_cases_all = q_cases_all.filter(DrgIntelCase.department_id == department_id)
    all_scoped_cases = q_cases_all.all()
    all_case_ids = [c.id for c in all_scoped_cases]

    all_groupings = (
        db.query(DrgIntelCaseGrouping)
        .filter(
            DrgIntelCaseGrouping.is_current == True,  # noqa: E712
            DrgIntelCaseGrouping.case_id.in_(all_case_ids),
            DrgIntelCaseGrouping.drg_group_id.in_(list(group_by_id.keys())) if group_by_id else False,
        )
        .all()
        if all_case_ids and group_by_id
        else []
    )
    grouping_by_case = {gp.case_id: gp for gp in all_groupings}
    matched_case_ids = list(grouping_by_case.keys())

    all_settlements = (
        {
            s.case_id: s
            for s in db.query(DrgIntelSettlement)
            .filter(DrgIntelSettlement.case_id.in_(matched_case_ids))
            .all()
        }
        if matched_case_ids
        else {}
    )

    matched_cases_all_months = [c for c in all_scoped_cases if c.id in grouping_by_case]
    active_cases = [c for c in matched_cases_all_months if (not month or c.month_key == month)]

    # 1. Core Economic KPIs (Decimal exact)
    active_setts = [all_settlements[c.id] for c in active_cases if c.id in all_settlements]
    settled = [s for s in active_setts if s.settlement_status == "settled"]
    missing_pay_cnt = sum(1 for s in active_setts if s.settlement_status == "missing_payable")
    zero_pay_cnt = sum(1 for s in active_setts if s.settlement_status == "zero_payable")

    tot_payable = sum_money(s.drg_payable for s in settled if s.drg_payable is not None) if settled else None
    tot_cost_settled = sum_money(s.actual_total_cost for s in settled if s.actual_total_cost is not None) if settled else None
    tot_cost_all = sum_money(s.actual_total_cost for s in active_setts if s.actual_total_cost is not None) if active_setts else None
    tot_balance = calc_drg_balance(tot_payable, tot_cost_settled)
    tot_surplus_pct = calc_surplus_ratio_pct(tot_payable, tot_cost_settled)

    # 2. Monthly Trend (across all available months in scope)
    by_month: dict[str, list[DrgIntelCase]] = defaultdict(list)
    for c in matched_cases_all_months:
        by_month[c.month_key].append(c)

    monthly_trend = []
    for mkey in sorted(by_month.keys()):
        m_cases = by_month[mkey]
        m_setts = [all_settlements[c.id] for c in m_cases if c.id in all_settlements]
        m_settled = [s for s in m_setts if s.settlement_status == "settled"]
        m_pay = sum_money(s.drg_payable for s in m_settled if s.drg_payable is not None) if m_settled else None
        m_cost = sum_money(s.actual_total_cost for s in m_settled if s.actual_total_cost is not None) if m_settled else None
        m_bal = calc_drg_balance(m_pay, m_cost)
        monthly_trend.append({
            "month": mkey,
            "case_count": len(m_cases),
            "settled_count": len(m_settled),
            "drg_payable": _d2f(m_pay),
            "actual_cost": _d2f(m_cost),
            "drg_balance": _d2f(m_bal),
            "surplus_ratio_pct": calc_surplus_ratio_pct(m_pay, m_cost),
        })

    # 3. Group Multi-Dimensional Ranking & Outcome Distribution
    cases_by_grp: dict[int, list[DrgIntelCase]] = defaultdict(list)
    all_months_cases_by_grp: dict[int, list[DrgIntelCase]] = defaultdict(list)
    for c in matched_cases_all_months:
        gid = grouping_by_case[c.id].drg_group_id
        all_months_cases_by_grp[gid].append(c)
        if not month or c.month_key == month:
            cases_by_grp[gid].append(c)

    group_ranking = []
    dist_counts = {"盈利": 0, "亏损": 0, "持平": 0, "无法判断": 0}

    for g in groups:
        g_cases = cases_by_grp.get(g.id, [])
        g_setts = [all_settlements[c.id] for c in g_cases if c.id in all_settlements]
        g_settled = [s for s in g_setts if s.settlement_status == "settled"]

        costs = [s.actual_total_cost for s in g_setts if s.actual_total_cost is not None]
        g_pay = sum_money(s.drg_payable for s in g_settled if s.drg_payable is not None) if g_settled else None
        g_cost_settled = sum_money(s.actual_total_cost for s in g_settled if s.actual_total_cost is not None) if g_settled else None
        g_cost_all = sum_money(costs) if costs else None
        g_bal = calc_drg_balance(g_pay, g_cost_settled)
        g_sr = calc_surplus_ratio_pct(g_pay, g_cost_settled)

        loss_cnt = sum(1 for s in g_settled if s.drg_balance is not None and s.drg_balance < ZERO)
        loss_ratio = round((loss_cnt / len(g_settled)) * 100.0, 2) if g_settled else None
        comp_pct = calc_completeness_pct(len(g_settled), len(g_cases))
        cv_pct = calc_cv_pct(costs)

        # Recent trend delta (last 2 months with settled cases for this group)
        gm_map: dict[str, list[DrgIntelSettlement]] = defaultdict(list)
        for c in all_months_cases_by_grp.get(g.id, []):
            s = all_settlements.get(c.id)
            if s and s.settlement_status == "settled":
                gm_map[c.month_key].append(s)
        sorted_gms = sorted(gm_map.keys())
        trend_delta = None
        is_deteriorating = False
        if len(sorted_gms) >= 2:
            prev_s_list = gm_map[sorted_gms[-2]]
            curr_s_list = gm_map[sorted_gms[-1]]
            prev_sr = calc_surplus_ratio_pct(
                sum_money(s.drg_payable for s in prev_s_list),
                sum_money(s.actual_total_cost for s in prev_s_list),
            )
            curr_sr = calc_surplus_ratio_pct(
                sum_money(s.drg_payable for s in curr_s_list),
                sum_money(s.actual_total_cost for s in curr_s_list),
            )
            if prev_sr is not None and curr_sr is not None:
                trend_delta = round(curr_sr - prev_sr, 2)
                if trend_delta < -2.0:
                    is_deteriorating = True

        score, tier, outcome = _compute_group_priority(
            case_count=len(g_cases),
            settled_count=len(g_settled),
            completeness_pct=comp_pct,
            drg_balance=g_bal,
            loss_case_ratio_pct=loss_ratio,
            cost_cv_pct=cv_pct,
            trend_delta_pct=trend_delta,
        )
        dist_counts[outcome] = dist_counts.get(outcome, 0) + 1

        dept = dept_map.get(g.department_id)
        group_ranking.append({
            "drg_group_id": g.id,
            "drg_code": g.drg_code,
            "drg_name": g.drg_name,
            "drg_version": g.drg_version,
            "mdc_code": g.mdc_code,
            "department_id": g.department_id,
            "department_name": dept.name if dept else "",
            "base_weight": g.base_weight,
            "is_surgical": g.is_surgical,
            "case_count": len(g_cases),
            "settled_case_count": len(g_settled),
            "loss_case_count": loss_cnt,
            "loss_case_ratio_pct": loss_ratio,
            "drg_payable_total": _d2f(g_pay),
            "actual_total_cost": _d2f(g_cost_all),
            "drg_balance": _d2f(g_bal),
            "surplus_ratio_pct": g_sr,
            "avg_case_cost": _d2f(calc_mean(costs)),
            "cost_stdev": _d2f(calc_stdev(costs)),
            "cost_cv_pct": cv_pct,
            "avg_los": _d2f(calc_mean([Decimal(c.los_days) for c in g_cases])),
            "data_completeness_pct": comp_pct,
            "recent_trend_delta_pct": trend_delta,
            "is_deteriorating": is_deteriorating,
            "outcome_status": outcome,
            "priority_score": score,
            "priority_tier": tier,
        })

    # Multi-dimensional sorting
    if sort_by == "drg_balance":
        group_ranking.sort(key=lambda x: (x["drg_balance"] is None, x["drg_balance"] if x["drg_balance"] is not None else 0.0))
    elif sort_by == "loss_case_ratio":
        group_ranking.sort(key=lambda x: (x["loss_case_ratio_pct"] is None, -(x["loss_case_ratio_pct"] or 0.0)))
    elif sort_by == "case_count":
        group_ranking.sort(key=lambda x: -x["case_count"])
    elif sort_by == "cost_cv_pct":
        group_ranking.sort(key=lambda x: (x["cost_cv_pct"] is None, -(x["cost_cv_pct"] or 0.0)))
    elif sort_by == "trend_delta":
        group_ranking.sort(key=lambda x: (x["recent_trend_delta_pct"] is None, x["recent_trend_delta_pct"] if x["recent_trend_delta_pct"] is not None else 0.0))
    else:  # priority_score (default)
        group_ranking.sort(key=lambda x: (-x["priority_score"], x["drg_balance"] if x["drg_balance"] is not None else 0.0))

    # 4. Department × DRG Cross Analysis
    by_dept: dict[int, list[dict]] = defaultdict(list)
    for gr in group_ranking:
        by_dept[gr["department_id"]].append(gr)

    dept_cross = []
    for did, gr_list in by_dept.items():
        d_cases = [c for c in active_cases if c.department_id == did]
        d_setts = [all_settlements[c.id] for c in d_cases if c.id in all_settlements]
        d_settled = [s for s in d_setts if s.settlement_status == "settled"]
        d_pay = sum_money(s.drg_payable for s in d_settled if s.drg_payable is not None) if d_settled else None
        d_cost = sum_money(s.actual_total_cost for s in d_settled if s.actual_total_cost is not None) if d_settled else None
        d_bal = calc_drg_balance(d_pay, d_cost)
        dept_cross.append({
            "department_id": did,
            "department_name": dept_map[did].name if did in dept_map else "",
            "drg_group_count": len(gr_list),
            "loss_group_count": sum(1 for x in gr_list if x["outcome_status"] == "亏损"),
            "priority_group_count": sum(1 for x in gr_list if x["priority_tier"] == "优先关注"),
            "case_count": len(d_cases),
            "settled_case_count": len(d_settled),
            "drg_payable_total": _d2f(d_pay),
            "actual_total_cost": _d2f(d_cost),
            "drg_balance": _d2f(d_bal),
            "surplus_ratio_pct": calc_surplus_ratio_pct(d_pay, d_cost),
            "data_completeness_pct": calc_completeness_pct(len(d_settled), len(d_cases)),
        })
    dept_cross.sort(key=lambda x: (x["drg_balance"] is None, x["drg_balance"] if x["drg_balance"] is not None else 0.0))

    # 5. Executive Focus Lists (only reliable sample & completeness groups)
    reliable_groups = [
        g for g in group_ranking
        if g["case_count"] >= MIN_RELIABLE_SAMPLE and (g["data_completeness_pct"] or 0.0) >= MIN_RELIABLE_COMPLETENESS_PCT
    ]
    focus_highlights = {
        "highest_pressure": sorted(
            [g for g in reliable_groups if g["drg_balance"] is not None],
            key=lambda x: x["drg_balance"],
        )[:3],
        "deteriorating": sorted(
            [g for g in reliable_groups if g["is_deteriorating"]],
            key=lambda x: x["recent_trend_delta_pct"] or 0.0,
        )[:3],
        "high_volume_pressure": sorted(
            [g for g in reliable_groups if g["drg_balance"] is not None and g["drg_balance"] < 0],
            key=lambda x: (-x["case_count"], x["drg_balance"]),
        )[:3],
        "high_dispersion": sorted(
            [g for g in reliable_groups if g["cost_cv_pct"] is not None],
            key=lambda x: -(x["cost_cv_pct"] or 0.0),
        )[:3],
    }

    return {
        **DEMO_POLICY_META,
        "filters": {
            "month": month,
            "department_id": department_id,
            "drg_version": drg_version or DRG_VERSION,
            "drg_code": drg_code,
            "sort_by": sort_by,
        },
        "months_available": sorted({c.month_key for c in matched_cases_all_months}),
        "kpis": {
            "case_count": len(active_cases),
            "settled_case_count": len(settled),
            "missing_payable_count": missing_pay_cnt,
            "zero_payable_count": zero_pay_cnt,
            "drg_payable_total": _d2f(tot_payable),
            "actual_total_cost_settled": _d2f(tot_cost_settled),
            "actual_total_cost_all": _d2f(tot_cost_all),
            "drg_balance": _d2f(tot_balance),
            "surplus_ratio_pct": tot_surplus_pct,
            "data_completeness_pct": calc_completeness_pct(len(settled), len(active_cases)),
            "caliber_notice": "DRG 收支差额 = 可结算病例 DRG 拨付金额 − 实际医疗费用（管理分析口径，不等同于医院财务利润）；拨付缺失或为 0 时结余比显示不可计算。",
        },
        "outcome_distribution": [
            {"status": k, "count": v} for k, v in dist_counts.items()
        ],
        "monthly_trend": monthly_trend,
        "group_ranking": group_ranking,
        "department_cross": dept_cross,
        "focus_highlights": focus_highlights,
        "ranking_methodology_notice": f"综合管理优先级综合考虑收支差额、亏损病例比例、病例量、费用离散度 CV 及近期趋势；样本量 < {MIN_RELIABLE_SAMPLE} 例或完整率 < {MIN_RELIABLE_COMPLETENESS_PCT:.0f}% 的病组自动降级为“样本或数据不足”，避免误排前列。",
    }


def build_cockpit_group_detail(
    db: Session,
    drg_code: str,
    month: Optional[str] = None,
    department_id: Optional[int] = None,
    drg_version: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    q_g = db.query(DrgIntelGroup).filter(DrgIntelGroup.drg_code == drg_code)
    if drg_version:
        q_g = q_g.filter(DrgIntelGroup.drg_version == drg_version)
    if department_id is not None:
        q_g = q_g.filter(DrgIntelGroup.department_id == department_id)
    group = q_g.first()
    if not group:
        return None

    dept = db.get(Department, group.department_id)
    groupings = (
        db.query(DrgIntelCaseGrouping)
        .filter(
            DrgIntelCaseGrouping.drg_group_id == group.id,
            DrgIntelCaseGrouping.is_current == True,  # noqa: E712
        )
        .all()
    )
    cids = [gp.case_id for gp in groupings]
    q_cases = db.query(DrgIntelCase).filter(DrgIntelCase.id.in_(cids)) if cids else None
    all_cases = q_cases.order_by(DrgIntelCase.discharge_date.desc(), DrgIntelCase.case_uid.asc()).all() if q_cases else []
    active_cases = [c for c in all_cases if (not month or c.month_key == month)]
    active_cids = [c.id for c in active_cases]

    setts = {
        s.case_id: s
        for s in (db.query(DrgIntelSettlement).filter(DrgIntelSettlement.case_id.in_(active_cids)).all() if active_cids else [])
    }
    profs = {
        p.case_id: p
        for p in (db.query(DrgIntelClinicalProfile).filter(DrgIntelClinicalProfile.case_id.in_(active_cids)).all() if active_cids else [])
    }
    items = (
        db.query(DrgIntelExpenseItem).filter(DrgIntelExpenseItem.case_id.in_(active_cids)).all()
        if active_cids
        else []
    )
    cats = db.query(DrgIntelExpenseCategory).order_by(DrgIntelExpenseCategory.display_order.asc()).all()

    # 8-category expense breakdown (Decimal exact)
    sum_by_cat: dict[int, Decimal] = defaultdict(lambda: ZERO)
    cnt_by_cat: dict[int, int] = defaultdict(int)
    for it in items:
        sum_by_cat[it.category_id] = sum_by_cat[it.category_id] + to_decimal(it.raw_amount)
        cnt_by_cat[it.category_id] += 1
    grand_exp = sum_money(sum_by_cat.values())

    expense_breakdown = [
        {
            "code": c.code,
            "level1_name": c.level1_name,
            "is_unclassified_bucket": c.is_unclassified_bucket,
            "item_count": cnt_by_cat[c.id],
            "total_amount": float(to_decimal(sum_by_cat[c.id])),
            "ratio_pct": float(((sum_by_cat[c.id] / grand_exp) * Decimal("100")).quantize(Decimal("0.01"))) if grand_exp > ZERO else None,
        }
        for c in cats
    ]

    settled = [setts[c.id] for c in active_cases if c.id in setts and setts[c.id].settlement_status == "settled"]
    costs = [setts[c.id].actual_total_cost for c in active_cases if c.id in setts and setts[c.id].actual_total_cost is not None]
    pay_sum = sum_money(s.drg_payable for s in settled if s.drg_payable is not None) if settled else None
    cost_settled_sum = sum_money(s.actual_total_cost for s in settled if s.actual_total_cost is not None) if settled else None
    bal_sum = calc_drg_balance(pay_sum, cost_settled_sum)

    case_rows = []
    for c in active_cases:
        s = setts.get(c.id)
        p = profs.get(c.id)
        case_rows.append({
            "case_uid": c.case_uid,
            "case_no": c.case_no,
            "month_key": c.month_key,
            "admit_date": c.admit_date.isoformat(),
            "discharge_date": c.discharge_date.isoformat(),
            "los_days": c.los_days,
            "physician_code": c.physician_code,
            "insurance_type": c.insurance_type,
            "main_diag_name": p.main_diag_name if p else None,
            "complication_level": p.complication_level if p else None,
            "severity_tier": p.severity_tier if p else None,
            "surgery_complexity": p.surgery_complexity if p else None,
            "quality_eval_status": p.quality_eval_status if p else "无法评价",
            "drg_payable": _d2f(s.drg_payable) if s else None,
            "actual_total_cost": _d2f(s.actual_total_cost) if s else None,
            "drg_balance": _d2f(s.drg_balance) if s else None,
            "surplus_ratio_pct": s.surplus_ratio_pct if s else None,
            "settlement_status": s.settlement_status if s else "missing",
        })

    return {
        **DEMO_POLICY_META,
        "group": {
            "drg_group_id": group.id,
            "drg_code": group.drg_code,
            "drg_name": group.drg_name,
            "drg_version": group.drg_version,
            "mdc_code": group.mdc_code,
            "department_id": group.department_id,
            "department_name": dept.name if dept else "",
            "base_weight": group.base_weight,
            "benchmark_rate": _d2f(group.benchmark_rate),
            "benchmark_los": group.benchmark_los,
            "is_surgical": group.is_surgical,
        },
        "summary": {
            "case_count": len(active_cases),
            "settled_case_count": len(settled),
            "drg_payable_total": _d2f(pay_sum),
            "actual_total_cost_all": float(grand_exp),
            "drg_balance": _d2f(bal_sum),
            "surplus_ratio_pct": calc_surplus_ratio_pct(pay_sum, cost_settled_sum),
            "avg_case_cost": _d2f(calc_mean(costs)),
            "cost_stdev": _d2f(calc_stdev(costs)),
            "cost_cv_pct": calc_cv_pct(costs),
            "avg_los": _d2f(calc_mean([Decimal(c.los_days) for c in active_cases])),
            "data_completeness_pct": calc_completeness_pct(len(settled), len(active_cases)),
        },
        "expense_breakdown": expense_breakdown,
        "cases": case_rows,
        "next_stage_reserved": {
            "stage": "Task 04.2",
            "title": "病例结构与可比性分析（规划中）",
            "notice": "当前展示原始病例列表与复杂度标签，暂未执行临床风险校正；进入 Task 04.2 后将启用病例可比性分层判断（可比较 / 需风险调整 / 无法判断）。",
        },
    }
