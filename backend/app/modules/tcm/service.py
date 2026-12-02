from collections import defaultdict
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models.tables import (
    CaseFeeDetail,
    Department,
    DrgCase,
    DrgVersionMapping,
    Hospital,
    TcmAdvantageDisease,
)
from app.modules.ai.generator import RESERVED_NOTICE


def build_tcm_overview(
    db: Session,
    department_id: Optional[int] = None,
) -> dict[str, Any]:
    hosp = db.query(Hospital).first()
    target_pct = hosp.tcm_reimbursement_target_pct if hosp else 40.0

    q = db.query(DrgCase)
    if department_id is not None:
        q = q.filter(DrgCase.department_id == department_id)
    cases = q.all()
    if not cases:
        return {"summary": {"total_cases": 0}, "department_tcm": [], "advantage_disease_check": [], "ai_reserved_notice": RESERVED_NOTICE}

    case_nos = [c.case_no for c in cases]
    fees = db.query(CaseFeeDetail).filter(CaseFeeDetail.case_no.in_(case_nos)).all()
    dept_map = {d.id: d.name for d in db.query(Department).all()}

    fee_by_case: dict[str, list[CaseFeeDetail]] = defaultdict(list)
    for f in fees:
        fee_by_case[f.case_no].append(f)

    total_cost = round(sum(c.total_cost for c in cases), 2)
    herb_amt = round(sum(f.amount for f in fees if f.sub_category == "中药饮片"), 2)
    patent_amt = round(sum(f.amount for f in fees if f.sub_category == "中成药"), 2)
    tech_amt = round(sum(f.amount for f in fees if f.sub_category == "中医适宜技术"), 2)
    tcm_total = round(herb_amt + patent_amt + tech_amt, 2)
    tcm_ratio = round((tcm_total / total_cost) * 100.0, 2) if total_cost > 0 else 0.0

    tcm_covered_cases = sum(
        1 for cn in case_nos if any(f.is_tcm_item for f in fee_by_case.get(cn, []))
    )
    coverage_pct = round((tcm_covered_cases / len(cases)) * 100.0, 2)

    # By department
    by_dept: dict[int, list[DrgCase]] = defaultdict(list)
    for c in cases:
        by_dept[c.department_id].append(c)

    dept_tcm = []
    for did, d_cases in by_dept.items():
        d_total = round(sum(c.total_cost for c in d_cases), 2)
        d_fees = [f for c in d_cases for f in fee_by_case.get(c.case_no, [])]
        d_herb = round(sum(f.amount for f in d_fees if f.sub_category == "中药饮片"), 2)
        d_pat = round(sum(f.amount for f in d_fees if f.sub_category == "中成药"), 2)
        d_tech = round(sum(f.amount for f in d_fees if f.sub_category == "中医适宜技术"), 2)
        d_tcm = round(d_herb + d_pat + d_tech, 2)
        dept_tcm.append({
            "department_id": did,
            "department_name": dept_map.get(did, ""),
            "case_count": len(d_cases),
            "total_cost": d_total,
            "herb_amount": d_herb,
            "patent_amount": d_pat,
            "tech_amount": d_tech,
            "tcm_total_amount": d_tcm,
            "tcm_ratio_pct": round((d_tcm / d_total) * 100.0, 2) if d_total > 0 else 0.0,
        })
    dept_tcm.sort(key=lambda x: x["tcm_ratio_pct"], reverse=True)

    # Policy catalog check: TCM advantage diseases
    catalog = db.query(TcmAdvantageDisease).order_by(TcmAdvantageDisease.id.asc()).all()
    advantage_check = []
    for item in catalog:
        matched = [c for c in cases if c.drg_code == item.drg_code]
        m_cost = round(sum(c.total_cost for c in matched), 2)
        m_fees = [f for c in matched for f in fee_by_case.get(c.case_no, []) if f.is_tcm_item]
        m_tcm = round(sum(f.amount for f in m_fees), 2)
        actual_pct = round((m_tcm / m_cost) * 100.0, 2) if m_cost > 0 else None
        advantage_check.append({
            "drg_code": item.drg_code,
            "disease_name": item.disease_name,
            "policy_name": item.policy_name,
            "policy_version": item.policy_version,
            "effective_date": item.effective_date.isoformat(),
            "source_org": item.source_org,
            "target_pct": item.tcm_ratio_target_pct,
            "matched_case_count": len(matched),
            "actual_tcm_ratio_pct": actual_pct,
            "gap_pct": round(actual_pct - item.tcm_ratio_target_pct, 2) if actual_pct is not None else None,
            "is_met": (actual_pct >= item.tcm_ratio_target_pct) if actual_pct is not None else None,
            "case_nos": [c.case_no for c in matched],
            "notes": item.notes,
        })

    return {
        "summary": {
            "total_cases": len(cases),
            "tcm_covered_cases": tcm_covered_cases,
            "tcm_coverage_pct": coverage_pct,
            "total_cost": total_cost,
            "herb_amount": herb_amt,
            "patent_amount": patent_amt,
            "tech_amount": tech_amt,
            "tcm_total_amount": tcm_total,
            "tcm_ratio_pct": tcm_ratio,
        },
        "policy_target_checker": {
            "target_pct": target_pct,
            "actual_pct": tcm_ratio,
            "gap_pct": round(tcm_ratio - target_pct, 2),
            "is_met": tcm_ratio >= target_pct,
            "numerator_definition": "统计范围内住院病例的中药饮片费 + 中成药费 + 中医适宜技术治疗费总和",
            "denominator_definition": "统计范围内住院病例的医疗总费用总和",
            "scope": "已入库去标识化住院 DRG 病例费用明细（DEMO 口径）",
            "compliance_notice": "该核查器仅客观比对政策目标口径与实际发生比例，严禁为追求达标人为增加不必要的中药或中医治疗项目。",
        },
        "department_tcm": dept_tcm,
        "advantage_disease_check": advantage_check,
        "ai_reserved_notice": RESERVED_NOTICE,
    }


def build_drg30_simulation(
    db: Session,
    department_id: Optional[int] = None,
) -> dict[str, Any]:
    mappings = db.query(DrgVersionMapping).order_by(DrgVersionMapping.id.asc()).all()
    map_by_old = {m.old_drg_code: m for m in mappings}

    q = db.query(DrgCase)
    if department_id is not None:
        q = q.filter(DrgCase.department_id == department_id)
    cases = q.all()

    by_old: dict[str, list[DrgCase]] = defaultdict(list)
    for c in cases:
        by_old[c.drg_code].append(c)

    simulation_rows = []
    unsimulatable_cases = []
    total_v2_pl = 0.0
    total_v3_pl = 0.0

    for old_code, g_cases in sorted(by_old.items()):
        rule = map_by_old.get(old_code)
        if not rule:
            unsimulatable_cases.extend([
                {"case_no": c.case_no, "drg_code": old_code, "reason": "当前政策版本对照表缺少该 DRG 2.0 病组的 3.0 映射规则，无法可靠模拟"}
                for c in g_cases
            ])
            continue

        valid_cases = []
        for c in g_cases:
            if rule.requires_surgery_check and not c.surgery_code:
                unsimulatable_cases.append({
                    "case_no": c.case_no,
                    "drg_code": old_code,
                    "reason": "该手术组在 DRG 3.0 需校验主手术操作编码，当前病例缺少手术编码，无法可靠模拟",
                })
            else:
                valid_cases.append(c)

        if not valid_cases:
            continue

        v2_pay = round(sum(c.drg_payable for c in valid_cases), 2)
        v2_cost = round(sum(c.total_cost for c in valid_cases), 2)
        v2_pl = round(v2_pay - v2_cost, 2)

        v3_pay = round(sum(c.drg_payable * rule.weight_change_ratio for c in valid_cases), 2)
        v3_pl = round(v3_pay - v2_cost, 2)
        delta_pl = round(v3_pl - v2_pl, 2)

        total_v2_pl += v2_pl
        total_v3_pl += v3_pl

        simulation_rows.append({
            "old_drg_code": rule.old_drg_code,
            "old_drg_name": rule.old_drg_name,
            "new_drg_code": rule.new_drg_code,
            "new_drg_name": rule.new_drg_name,
            "effective_date": rule.effective_date.isoformat(),
            "policy_source": rule.policy_source,
            "weight_change_ratio": rule.weight_change_ratio,
            "simulated_case_count": len(valid_cases),
            "v2_payable": v2_pay,
            "v3_estimated_payable": v3_pay,
            "v2_profit_loss": v2_pl,
            "v3_estimated_profit_loss": v3_pl,
            "profit_loss_delta": delta_pl,
            "rule_note": rule.rule_note,
            "case_nos": [c.case_no for c in valid_cases],
        })

    simulation_rows.sort(key=lambda x: x["profit_loss_delta"])
    return {
        "from_version": "CHS-DRG 2.0",
        "to_version": "CHS-DRG 3.0",
        "effective_date": "2027-01-01",
        "summary": {
            "total_cases": len(cases),
            "simulated_cases": sum(r["simulated_case_count"] for r in simulation_rows),
            "unsimulatable_cases": len(unsimulatable_cases),
            "v2_total_profit_loss": round(total_v2_pl, 2),
            "v3_estimated_profit_loss": round(total_v3_pl, 2),
            "estimated_delta": round(total_v3_pl - total_v2_pl, 2),
        },
        "simulation_rows": simulation_rows,
        "unsimulatable_list": unsimulatable_cases,
        "methodology_notice": "DRG 3.0 模拟测算基于已维护的版本权重映射系数与病例字段执行，仅作测算参考；凡缺少映射规则或关键手术编码的病例均已单独标出“无法可靠模拟”，不作盲目外推。",
        "ai_reserved_notice": RESERVED_NOTICE,
    }
