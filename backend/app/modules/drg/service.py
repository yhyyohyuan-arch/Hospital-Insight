import statistics
from collections import defaultdict
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models.tables import CaseFeeDetail, Department, DrgCase
from app.modules.ai.generator import RESERVED_NOTICE


def build_drg_overview(
    db: Session,
    department_id: Optional[int] = None,
    start_month: Optional[str] = None,
    end_month: Optional[str] = None,
) -> dict[str, Any]:
    q = db.query(DrgCase)
    if department_id is not None:
        q = q.filter(DrgCase.department_id == department_id)
    cases = q.order_by(DrgCase.settlement_date.asc(), DrgCase.case_no.asc()).all()

    if start_month:
        cases = [c for c in cases if c.settlement_date.strftime("%Y-%m") >= start_month]
    if end_month:
        cases = [c for c in cases if c.settlement_date.strftime("%Y-%m") <= end_month]

    dept_map = {d.id: d.name for d in db.query(Department).all()}

    if not cases:
        return {
            "summary": {"total_cases": 0},
            "quadrant_departments": [],
            "group_profit_ranking": [],
            "monthly_trend": [],
            "last_two_months_comparison": None,
            "physician_scatter": [],
            "cost_structure_benchmark": [],
            "cases": [],
            "ai_reserved_notice": RESERVED_NOTICE,
        }

    total_cases = len(cases)
    total_cost = round(sum(c.total_cost for c in cases), 2)
    total_payable = round(sum(c.drg_payable for c in cases), 2)
    total_pl = round(sum(c.profit_loss for c in cases), 2)
    surplus_ratio = round((total_pl / total_payable) * 100.0, 2) if total_payable else 0.0
    cmi = round(sum(c.weight for c in cases) / total_cases, 2)
    avg_cost = round(total_cost / total_cases, 2)
    avg_los = round(sum(c.los_days for c in cases) / total_cases, 2)

    hosp_med_ratio = round(sum(c.medical_rev_ratio for c in cases) / total_cases, 2)
    hosp_exam_ratio = round(sum(c.exam_ratio for c in cases) / total_cases, 2)
    hosp_drug_ratio = round(sum(c.drug_ratio for c in cases) / total_cases, 2)
    hosp_cons_ratio = round(sum(c.consumable_ratio for c in cases) / total_cases, 2)

    # 1. Department Quadrant & Cost Structure Benchmark
    by_dept: dict[int, list[DrgCase]] = defaultdict(list)
    for c in cases:
        by_dept[c.department_id].append(c)

    quadrant_departments = []
    cost_structure_benchmark = []
    for did, d_cases in by_dept.items():
        d_name = dept_map.get(did, f"科室{did}")
        cnt = len(d_cases)
        d_pay = round(sum(x.drg_payable for x in d_cases), 2)
        d_cost = round(sum(x.total_cost for x in d_cases), 2)
        d_pl = round(sum(x.profit_loss for x in d_cases), 2)
        d_sr = round((d_pl / d_pay) * 100.0, 2) if d_pay else 0.0
        d_cmi = round(sum(x.weight for x in d_cases) / cnt, 2)
        quadrant_departments.append({
            "department_id": did,
            "department_name": d_name,
            "case_count": cnt,
            "cmi": d_cmi,
            "surplus_ratio": d_sr,
            "profit_loss": d_pl,
            "total_cost": d_cost,
            "drg_payable": d_pay,
        })

        d_med = round(sum(x.medical_rev_ratio for x in d_cases) / cnt, 2)
        d_exam = round(sum(x.exam_ratio for x in d_cases) / cnt, 2)
        d_drug = round(sum(x.drug_ratio for x in d_cases) / cnt, 2)
        d_cons = round(sum(x.consumable_ratio for x in d_cases) / cnt, 2)
        cost_structure_benchmark.append({
            "department_id": did,
            "department_name": d_name,
            "case_count": cnt,
            "medical_rev_ratio": d_med,
            "exam_ratio": d_exam,
            "exam_exceeded": d_exam > hosp_exam_ratio,
            "drug_ratio": d_drug,
            "drug_exceeded": d_drug > hosp_drug_ratio,
            "consumable_ratio": d_cons,
            "consumable_exceeded": d_cons > hosp_cons_ratio,
            "hosp_avg": {
                "medical_rev_ratio": hosp_med_ratio,
                "exam_ratio": hosp_exam_ratio,
                "drug_ratio": hosp_drug_ratio,
                "consumable_ratio": hosp_cons_ratio,
            },
            "abnormal_case_nos": [
                x.case_no for x in d_cases
                if x.profit_loss < 0 or x.drug_ratio > hosp_drug_ratio + 8 or x.consumable_ratio > hosp_cons_ratio + 10
            ],
        })

    # 2. DRG Group Profit/Loss Ranking with COMPLETE traceable case_nos
    by_group: dict[str, list[DrgCase]] = defaultdict(list)
    for c in cases:
        by_group[c.drg_code].append(c)

    group_profit_ranking = []
    for gcode, g_cases in by_group.items():
        cnt = len(g_cases)
        g_pay = round(sum(x.drg_payable for x in g_cases), 2)
        g_cost = round(sum(x.total_cost for x in g_cases), 2)
        g_pl = round(sum(x.profit_loss for x in g_cases), 2)
        g_sr = round((g_pl / g_pay) * 100.0, 2) if g_pay else 0.0
        g_cmi = round(sum(x.weight for x in g_cases) / cnt, 2)
        g_los = round(sum(x.los_days for x in g_cases) / cnt, 2)
        g_depts = sorted({dept_map.get(x.department_id, "") for x in g_cases})
        group_profit_ranking.append({
            "drg_code": gcode,
            "drg_name": g_cases[0].drg_name,
            "departments": g_depts,
            "case_count": cnt,
            "cmi": g_cmi,
            "avg_los": g_los,
            "avg_cost": round(g_cost / cnt, 2),
            "avg_payable": round(g_pay / cnt, 2),
            "total_cost": g_cost,
            "drg_payable": g_pay,
            "profit_loss": g_pl,
            "surplus_ratio": g_sr,
            "loss_case_count": sum(1 for x in g_cases if x.profit_loss < 0),
            "case_nos": [x.case_no for x in g_cases],
            "loss_case_nos": [x.case_no for x in g_cases if x.profit_loss < 0],
        })
    group_profit_ranking.sort(key=lambda x: x["profit_loss"])

    # 3. Monthly Trend & Last Two Months Comparison + 2-Month Deterioration Warning
    by_month: dict[str, list[DrgCase]] = defaultdict(list)
    for c in cases:
        by_month[c.settlement_date.strftime("%Y-%m")].append(c)

    monthly_trend = []
    for mkey in sorted(by_month.keys()):
        m_cases = by_month[mkey]
        cnt = len(m_cases)
        m_pay = round(sum(x.drg_payable for x in m_cases), 2)
        m_cost = round(sum(x.total_cost for x in m_cases), 2)
        m_pl = round(sum(x.profit_loss for x in m_cases), 2)
        m_sr = round((m_pl / m_pay) * 100.0, 2) if m_pay else 0.0
        monthly_trend.append({
            "month": mkey,
            "case_count": cnt,
            "total_cost": m_cost,
            "drg_payable": m_pay,
            "profit_loss": m_pl,
            "surplus_ratio": m_sr,
            "avg_cost": round(m_cost / cnt, 2),
            "avg_los": round(sum(x.los_days for x in m_cases) / cnt, 2),
            "drug_ratio": round(sum(x.drug_ratio for x in m_cases) / cnt, 2),
            "consumable_ratio": round(sum(x.consumable_ratio for x in m_cases) / cnt, 2),
        })

    last_two_comp = None
    consecutive_warning = False
    if len(monthly_trend) >= 2:
        prev_m, curr_m = monthly_trend[-2], monthly_trend[-1]
        if len(monthly_trend) >= 3:
            m0, m1, m2 = monthly_trend[-3], monthly_trend[-2], monthly_trend[-1]
            if m2["surplus_ratio"] < m1["surplus_ratio"] < m0["surplus_ratio"]:
                consecutive_warning = True
        last_two_comp = {
            "prev_month": prev_m["month"],
            "curr_month": curr_m["month"],
            "consecutive_deterioration_warning": consecutive_warning,
            "items": [
                {"metric": "病例数", "unit": "例", "prev": prev_m["case_count"], "curr": curr_m["case_count"], "diff": round(curr_m["case_count"] - prev_m["case_count"], 2)},
                {"metric": "总费用", "unit": "元", "prev": prev_m["total_cost"], "curr": curr_m["total_cost"], "diff": round(curr_m["total_cost"] - prev_m["total_cost"], 2)},
                {"metric": "DRG盈亏", "unit": "元", "prev": prev_m["profit_loss"], "curr": curr_m["profit_loss"], "diff": round(curr_m["profit_loss"] - prev_m["profit_loss"], 2)},
                {"metric": "结余比", "unit": "%", "prev": prev_m["surplus_ratio"], "curr": curr_m["surplus_ratio"], "diff": round(curr_m["surplus_ratio"] - prev_m["surplus_ratio"], 2)},
                {"metric": "次均费用", "unit": "元", "prev": prev_m["avg_cost"], "curr": curr_m["avg_cost"], "diff": round(curr_m["avg_cost"] - prev_m["avg_cost"], 2)},
                {"metric": "平均住院日", "unit": "天", "prev": prev_m["avg_los"], "curr": curr_m["avg_los"], "diff": round(curr_m["avg_los"] - prev_m["avg_los"], 2)},
                {"metric": "药占比", "unit": "%", "prev": prev_m["drug_ratio"], "curr": curr_m["drug_ratio"], "diff": round(curr_m["drug_ratio"] - prev_m["drug_ratio"], 2)},
                {"metric": "耗材占比", "unit": "%", "prev": prev_m["consumable_ratio"], "curr": curr_m["consumable_ratio"], "diff": round(curr_m["consumable_ratio"] - prev_m["consumable_ratio"], 2)},
            ],
        }

    # 4. Physician Scatter (Case Count vs Surplus Ratio)
    by_phys: dict[tuple[int, str], list[DrgCase]] = defaultdict(list)
    for c in cases:
        by_phys[(c.department_id, c.physician_name)].append(c)

    physician_scatter = []
    for (did, pname), p_cases in by_phys.items():
        p_pay = round(sum(x.drg_payable for x in p_cases), 2)
        p_pl = round(sum(x.profit_loss for x in p_cases), 2)
        p_sr = round((p_pl / p_pay) * 100.0, 2) if p_pay else 0.0
        physician_scatter.append({
            "department_name": dept_map.get(did, ""),
            "physician_name": pname,
            "case_count": len(p_cases),
            "profit_loss": p_pl,
            "surplus_ratio": p_sr,
            "case_nos": [x.case_no for x in p_cases],
        })

    return {
        "summary": {
            "total_cases": total_cases,
            "cmi": cmi,
            "total_cost": total_cost,
            "total_payable": total_payable,
            "total_profit_loss": total_pl,
            "surplus_ratio": surplus_ratio,
            "avg_cost": avg_cost,
            "avg_los": avg_los,
            "medical_rev_ratio": hosp_med_ratio,
            "exam_ratio": hosp_exam_ratio,
            "drug_ratio": hosp_drug_ratio,
            "consumable_ratio": hosp_cons_ratio,
            "loss_cases": sum(1 for c in cases if c.profit_loss < 0),
        },
        "quadrant_departments": quadrant_departments,
        "group_profit_ranking": group_profit_ranking,
        "monthly_trend": monthly_trend,
        "last_two_months_comparison": last_two_comp,
        "physician_scatter": physician_scatter,
        "cost_structure_benchmark": cost_structure_benchmark,
        "cases": [
            {
                "case_no": c.case_no,
                "department_id": c.department_id,
                "department_name": dept_map.get(c.department_id, ""),
                "physician_name": c.physician_name,
                "settlement_date": c.settlement_date.isoformat(),
                "drg_code": c.drg_code,
                "drg_name": c.drg_name,
                "main_diag_name": c.main_diag_name,
                "los_days": c.los_days,
                "total_cost": c.total_cost,
                "drg_payable": c.drg_payable,
                "profit_loss": c.profit_loss,
                "surplus_ratio": c.surplus_ratio,
                "drug_ratio": c.drug_ratio,
                "consumable_ratio": c.consumable_ratio,
                "exam_ratio": c.exam_ratio,
                "homepage_issue": c.homepage_issue,
                "coding_issue": c.coding_issue,
                "is_demo": c.is_demo,
            }
            for c in cases
        ],
        "ai_reserved_notice": RESERVED_NOTICE,
    }


def build_drg_group_comparison(
    db: Session,
    drg_code: str,
    department_id: Optional[int] = None,
) -> dict[str, Any]:
    """Compare multiple cases within the same DRG group: identify common vs discrete fee items."""
    q = db.query(DrgCase).filter(DrgCase.drg_code == drg_code)
    if department_id is not None:
        q = q.filter(DrgCase.department_id == department_id)
    cases = q.order_by(DrgCase.profit_loss.asc()).all()
    if not cases:
        return {"drg_code": drg_code, "case_count": 0, "cases": [], "common_items": [], "discrete_items": []}

    case_nos = [c.case_no for c in cases]
    fees = db.query(CaseFeeDetail).filter(CaseFeeDetail.case_no.in_(case_nos)).all()
    dept_map = {d.id: d.name for d in db.query(Department).all()}

    # Group fee amounts by (standard_category, sub_category) per case
    cat_case_amounts: dict[tuple[str, str], dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for f in fees:
        cat_case_amounts[(f.standard_category, f.sub_category)][f.case_no] += f.amount

    common_items = []
    discrete_items = []
    n_cases = len(cases)

    for (std_c, sub_c), per_case in cat_case_amounts.items():
        present_cnt = len(per_case)
        coverage_pct = round((present_cnt / n_cases) * 100.0, 2)
        vals = [round(per_case.get(cn, 0.0), 2) for cn in case_nos]
        mean_v = round(sum(vals) / n_cases, 2)
        min_v = round(min(vals), 2)
        max_v = round(max(vals), 2)
        stdev_v = round(statistics.pstdev(vals), 2) if n_cases > 1 else 0.0
        cv = round((stdev_v / mean_v) * 100.0, 2) if mean_v > 0 else 0.0

        row = {
            "standard_category": std_c,
            "sub_category": sub_c,
            "coverage_pct": coverage_pct,
            "present_cases": present_cnt,
            "mean_amount": mean_v,
            "min_amount": min_v,
            "max_amount": max_v,
            "spread": round(max_v - min_v, 2),
            "cv_pct": cv,
            "case_nos": sorted(per_case.keys()),
        }
        if coverage_pct >= 70.0:
            common_items.append(row)
        if cv >= 35.0 or (max_v - min_v) >= 800.0:
            discrete_items.append(row)

    common_items.sort(key=lambda x: x["mean_amount"], reverse=True)
    discrete_items.sort(key=lambda x: x["spread"], reverse=True)

    return {
        "drg_code": drg_code,
        "drg_name": cases[0].drg_name,
        "case_count": n_cases,
        "cases": [
            {
                "case_no": c.case_no,
                "department_name": dept_map.get(c.department_id, ""),
                "physician_name": c.physician_name,
                "los_days": c.los_days,
                "total_cost": c.total_cost,
                "drg_payable": c.drg_payable,
                "profit_loss": c.profit_loss,
                "surplus_ratio": c.surplus_ratio,
                "drug_ratio": c.drug_ratio,
                "consumable_ratio": c.consumable_ratio,
                "exam_ratio": c.exam_ratio,
            }
            for c in cases
        ],
        "common_items": common_items,
        "discrete_items": discrete_items,
        "ai_reserved_notice": RESERVED_NOTICE,
    }


def get_single_case_detail(
    db: Session,
    case_no: str,
    department_id: Optional[int] = None,
) -> Optional[dict[str, Any]]:
    q = db.query(DrgCase).filter(DrgCase.case_no == case_no)
    if department_id is not None:
        q = q.filter(DrgCase.department_id == department_id)
    case = q.first()
    if not case:
        return None

    dept = db.get(Department, case.department_id)
    fees = db.query(CaseFeeDetail).filter(CaseFeeDetail.case_no == case_no).order_by(CaseFeeDetail.order_date.asc(), CaseFeeDetail.id.asc()).all()

    by_cat: dict[str, float] = defaultdict(float)
    by_sub: dict[str, float] = defaultdict(float)
    for f in fees:
        by_cat[f.standard_category] += f.amount
        by_sub[f"{f.standard_category} / {f.sub_category}"] += f.amount

    total_detail_amt = round(sum(f.amount for f in fees), 2)
    category_breakdown = [
        {
            "category": k,
            "amount": round(v, 2),
            "ratio_pct": round((v / total_detail_amt) * 100.0, 2) if total_detail_amt > 0 else 0.0,
        }
        for k, v in sorted(by_cat.items(), key=lambda kv: kv[1], reverse=True)
    ]
    sub_breakdown = [
        {
            "sub_category": k,
            "amount": round(v, 2),
            "ratio_pct": round((v / total_detail_amt) * 100.0, 2) if total_detail_amt > 0 else 0.0,
        }
        for k, v in sorted(by_sub.items(), key=lambda kv: kv[1], reverse=True)
    ]

    return {
        "case": {
            "case_no": case.case_no,
            "department_name": dept.name if dept else "",
            "physician_name": case.physician_name,
            "admission_count_raw": case.admission_count_raw,
            "admission_count_cleaned": case.admission_count_cleaned,
            "insurance_type": case.insurance_type,
            "settlement_date": case.settlement_date.isoformat(),
            "discharge_way": case.discharge_way,
            "gender": case.gender,
            "age": case.age,
            "admit_date": case.admit_date.isoformat(),
            "discharge_date": case.discharge_date.isoformat(),
            "main_diag_code": case.main_diag_code,
            "main_diag_name": case.main_diag_name,
            "other_diags": case.other_diags,
            "surgery_code": case.surgery_code,
            "surgery_name": case.surgery_name,
            "los_days": case.los_days,
            "total_cost": case.total_cost,
            "pooled_fund": case.pooled_fund,
            "major_illness_fund": case.major_illness_fund,
            "reimbursement_ratio": case.reimbursement_ratio,
            "drg_code": case.drg_code,
            "drg_name": case.drg_name,
            "weight": case.weight,
            "rate": case.rate,
            "drg_payable": case.drg_payable,
            "drg_standard": case.drg_standard,
            "profit_loss": case.profit_loss,
            "surplus_ratio": case.surplus_ratio,
            "medical_rev_ratio": case.medical_rev_ratio,
            "exam_ratio": case.exam_ratio,
            "drug_ratio": case.drug_ratio,
            "consumable_ratio": case.consumable_ratio,
            "homepage_issue": case.homepage_issue,
            "coding_issue": case.coding_issue,
            "is_demo": case.is_demo,
        },
        "total_detail_amount": total_detail_amt,
        "category_breakdown": category_breakdown,
        "sub_category_breakdown": sub_breakdown,
        "fee_items": [
            {
                "id": f.id,
                "order_date": f.order_date.isoformat(),
                "financial_subject": f.financial_subject,
                "standard_category": f.standard_category,
                "sub_category": f.sub_category,
                "item_name": f.item_name,
                "spec": f.spec,
                "unit_price": f.unit_price,
                "quantity": f.quantity,
                "amount": f.amount,
                "is_tcm_item": f.is_tcm_item,
                "is_antibiotic": f.is_antibiotic,
            }
            for f in fees
        ],
        "ai_reserved_notice": RESERVED_NOTICE,
    }
