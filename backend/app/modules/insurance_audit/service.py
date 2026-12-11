from collections import Counter
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models.tables import CaseFeeDetail, Department, DrgCase, Hospital
from app.modules.ai.generator import RESERVED_NOTICE


def audit_single_case(db: Session, case: DrgCase, group_avg_los: float) -> dict[str, Any]:
    """
    Deterministic Medical Insurance 5-Reasonableness Audit Engine.
    Verdicts strictly limited to:
      - 明确异常 (backed by direct billing/homepage facts)
      - 疑似风险 (statistical or rule clue requiring manual chart review)
      - 无法判断（缺少医嘱/病程数据） (clinical indication / necessity cannot be guessed without EMR)
    """
    dept = db.get(Department, case.department_id)
    fees = db.query(CaseFeeDetail).filter(CaseFeeDetail.case_no == case.case_no).all()
    hosp = db.query(Hospital).first()
    exam_limit = float(getattr(hosp, "audit_exam_ratio_pct", None) or 26.0)
    drug_limit = float(getattr(hosp, "audit_drug_ratio_pct", None) or 38.0)
    cons_limit = float(getattr(hosp, "audit_consumable_ratio_pct", None) or 32.0)

    dimensions: list[dict[str, Any]] = []

    # 1. 合理检查
    exam_items = [f for f in fees if f.standard_category == "检查检验费用"]
    dup_exam = [
        (k, cnt) for k, cnt in Counter((f.order_date, f.item_name) for f in exam_items).items() if cnt > 1
    ]
    if dup_exam:
        dup_desc = "；".join(f"{d.isoformat()} 重复计费《{name}》×{cnt}" for (d, name), cnt in dup_exam)
        dup_amt = round(sum(f.amount for f in exam_items if any(f.order_date == d and f.item_name == n for (d, n), _ in dup_exam)), 2)
        dimensions.append({
            "dimension": "合理检查",
            "verdict": "明确异常",
            "involved_amount": dup_amt,
            "finding": f"同日存在完全相同的重复检查/检验计费：{dup_desc}。",
            "rule_reference": "医保基金使用合理检查核查规则：同日重复开具相同检查项目需核实必要性及是否存在重复计费。",
            "evidence_provenance": f"病案号 {case.case_no} 费用明细清单",
            "manual_verify_required": "核对检验/影像报告单及医嘱记录，确认是否因病情变化复查或误计费。",
        })
    elif case.exam_ratio > exam_limit:
        dimensions.append({
            "dimension": "合理检查",
            "verdict": "疑似风险",
            "involved_amount": round(sum(f.amount for f in exam_items), 2),
            "finding": f"检查检验费用占比达 {case.exam_ratio:.2f}%（高于 {exam_limit:.2f}% 监控线）。",
            "rule_reference": "二级医院单病种检查占比监控参考线。",
            "evidence_provenance": f"病案号 {case.case_no} 结算明细",
            "manual_verify_required": "需结合病程记录与检验结果核查检查项目与主诊断相关性。",
        })
    else:
        dimensions.append({
            "dimension": "合理检查",
            "verdict": "无法判断（缺少医嘱/病程数据）",
            "involved_amount": round(sum(f.amount for f in exam_items), 2),
            "finding": f"费用清单未检出同日重复检查计费（检查占比 {case.exam_ratio:.2f}%）；因缺少医嘱与检查结果原文，无法判定每项检查的临床适应证。",
            "rule_reference": "客观性红线：缺乏病程与检查结果时禁止臆断检查是否必要。",
            "evidence_provenance": f"病案号 {case.case_no} 费用明细清单",
            "manual_verify_required": "如需完整临床合理性审查，请人工调阅完整住院病历。",
        })

    # 2. 合理用药
    abx_items = [f for f in fees if f.is_antibiotic]
    abx_amt = round(sum(f.amount for f in abx_items), 2)
    abx_ratio = round((abx_amt / case.total_cost) * 100.0, 2) if case.total_cost else 0.0
    if case.drug_ratio > drug_limit or abx_ratio > 15.0:
        dimensions.append({
            "dimension": "合理用药",
            "verdict": "疑似风险",
            "involved_amount": abx_amt if abx_ratio > 15.0 else round(case.total_cost * case.drug_ratio / 100.0, 2),
            "finding": f"药品费用占比 {case.drug_ratio:.2f}%（监控线 {drug_limit:.2f}%），抗菌药物占比 {abx_ratio:.2f}%（金额 {abx_amt:.2f} 元），高于参考监控阈值。",
            "rule_reference": "抗菌药物临床应用管理办法及药占比监控参考指标。",
            "evidence_provenance": f"病案号 {case.case_no} 药品费用明细",
            "manual_verify_required": "药剂科及临床需结合微生物送检结果、用药指征及疗程人工复核。",
        })
    else:
        dimensions.append({
            "dimension": "合理用药",
            "verdict": "无法判断（缺少医嘱/病程数据）",
            "involved_amount": abx_amt,
            "finding": f"药占比 {case.drug_ratio:.2f}%、抗菌药占比 {abx_ratio:.2f}% 未超比例监控线；因缺少完整医嘱、剂量及过敏/病原学记录，无法判定临床用药适应证。",
            "rule_reference": "客观性红线：不得仅凭收费清单判定处方临床合理性。",
            "evidence_provenance": f"病案号 {case.case_no} 费用明细清单",
            "manual_verify_required": "由临床药师结合处方医嘱及病程记录抽查核实。",
        })

    # 3. 合理治疗
    surg_cons = [f for f in fees if ("手术" in f.item_name or "吻合器" in f.item_name) and f.standard_category == "手术及材料费用"]
    if not case.surgery_code and surg_cons:
        amt = round(sum(f.amount for f in surg_cons), 2)
        dimensions.append({
            "dimension": "合理治疗",
            "verdict": "明确异常",
            "involved_amount": amt,
            "finding": f"病案首页无手术操作编码，但费用明细中存在手术类耗材/操作计费（{'、'.join(f.item_name for f in surg_cons)}，共 {amt:.2f} 元）。",
            "rule_reference": "医保五合理核查规则：手术相关治疗/耗材计费必须与病案首页手术编码及手术记录一致。",
            "evidence_provenance": f"病案号 {case.case_no} 首页手术字段与费用明细交叉校验",
            "manual_verify_required": "核查病案首页是否漏填手术编码，或存在误记账耗材。",
        })
    else:
        dimensions.append({
            "dimension": "合理治疗",
            "verdict": "无法判断（缺少医嘱/病程数据）",
            "involved_amount": round(sum(f.amount for f in fees if f.standard_category == "治疗费用"), 2),
            "finding": "费用明细与病案首页手术标识未见直接冲突；因缺少治疗执行记录单与病程记录，无法核实治疗项目的临床指征。",
            "rule_reference": "客观性红线：缺少执行单及病程依据时标示为无法判断。",
            "evidence_provenance": f"病案号 {case.case_no} 首页及治疗费用明细",
            "manual_verify_required": "抽查治疗执行单与护理记录核实真实开展情况。",
        })

    # 4. 合理收费
    bed_items = [f for f in fees if f.financial_subject == "床位费"]
    bed_qty = round(sum(f.quantity for f in bed_items), 2)
    charge_issues = []
    charge_amt = 0.0
    if bed_qty > case.los_days + 1:
        charge_issues.append(f"床位费计费数量（{bed_qty:.2f} 日）大于实际住院天数（{case.los_days} 天）")
        charge_amt += sum(f.amount for f in bed_items)
    if case.coding_issue and case.coding_issue.strip().lower() not in ("nan", "none", "null"):
        charge_issues.append(f"编码问题：{case.coding_issue}")
    if case.homepage_issue and case.homepage_issue.strip().lower() not in ("nan", "none", "null"):
        charge_issues.append(f"首页问题：{case.homepage_issue}")

    if charge_issues:
        dimensions.append({
            "dimension": "合理收费",
            "verdict": "明确异常",
            "involved_amount": round(charge_amt, 2),
            "finding": "；".join(charge_issues) + "。",
            "rule_reference": "医疗服务项目价格规范及病案首页/DRG 编码质控规则。",
            "evidence_provenance": f"病案号 {case.case_no} 床位计费数量与首页质控字段",
            "manual_verify_required": "财务科与病案室联合核对入出院时间、床位费明细及诊断编码。",
        })
    elif case.consumable_ratio > cons_limit:
        dimensions.append({
            "dimension": "合理收费",
            "verdict": "疑似风险",
            "involved_amount": round(case.total_cost * case.consumable_ratio / 100.0, 2),
            "finding": f"耗材费用占比达 {case.consumable_ratio:.2f}%（高于 {cons_limit:.2f}% 预警线），需核实高值耗材计费依据与条码追溯。",
            "rule_reference": "医用耗材收费规范与高值耗材追溯要求。",
            "evidence_provenance": f"病案号 {case.case_no} 耗材费用明细",
            "manual_verify_required": "核查耗材使用登记与手术记录是否一致。",
        })
    else:
        dimensions.append({
            "dimension": "合理收费",
            "verdict": "无法判断（缺少医嘱/病程数据）",
            "involved_amount": round(case.total_cost, 2),
            "finding": f"床位计费日数（{bed_qty:.2f} 日）与住院天数（{case.los_days} 天）匹配，未见首页/编码异常标记；逐项物价合规需结合医嘱单复核。",
            "rule_reference": "医保收费核查基础逻辑校验。",
            "evidence_provenance": f"病案号 {case.case_no} 收费明细",
            "manual_verify_required": "按抽检计划核对物价编码与医嘱一致性。",
        })

    # 5. 合理住院
    hosp_risks = []
    if case.admission_count_raw > 1:
        hosp_risks.append(f"病案首页记录存在多次住院（住院次数={case.admission_count_raw}），需核查是否属于分解住院或合理复诊")
    if group_avg_los > 0 and case.los_days > group_avg_los * 1.5 and case.los_days >= 12:
        hosp_risks.append(f"实际住院天数 {case.los_days} 天，明显高于同 DRG 病组均值（{group_avg_los:.2f} 天）")
    if case.los_days <= 2 and case.total_cost < 1500:
        hosp_risks.append(f"极短住院日（{case.los_days} 天）且低费用（{case.total_cost:.2f} 元），需核查住院指征")

    if hosp_risks:
        dimensions.append({
            "dimension": "合理住院",
            "verdict": "疑似风险",
            "involved_amount": round(case.total_cost, 2),
            "finding": "；".join(hosp_risks) + "。",
            "rule_reference": "医保基金合理住院核查规则：排查分解住院、挂床住院与超长住院。",
            "evidence_provenance": f"病案号 {case.case_no} 入出院记录及同病组均值对照",
            "manual_verify_required": "医保办结合入院记录、出院小结及病情转归核实是否存在分解住院或病情复杂导致延长住院。",
        })
    else:
        dimensions.append({
            "dimension": "合理住院",
            "verdict": "无法判断（缺少医嘱/病程数据）",
            "involved_amount": round(case.total_cost, 2),
            "finding": f"实际住院天数 {case.los_days} 天（同病组均值 {group_avg_los:.2f} 天），未触发分解/超长住院统计预警；入院临床指征需查阅入院记录确认。",
            "rule_reference": "客观性红线：入院必要性需依据完整入院体征与病历判断。",
            "evidence_provenance": f"病案号 {case.case_no} 入出院记录",
            "manual_verify_required": "由临床专家依据入院标准抽查病历。",
        })

    explicit_cnt = sum(1 for d in dimensions if d["verdict"] == "明确异常")
    suspected_cnt = sum(1 for d in dimensions if d["verdict"] == "疑似风险")
    indet_cnt = sum(1 for d in dimensions if d["verdict"].startswith("无法判断"))
    overall_level = "高风险(明确异常)" if explicit_cnt > 0 else ("中风险(疑似风险)" if suspected_cnt > 0 else "待病历复核(未见显性异常)")

    return {
        "case_no": case.case_no,
        "department_id": case.department_id,
        "department_name": dept.name if dept else "",
        "physician_name": case.physician_name,
        "drg_code": case.drg_code,
        "drg_name": case.drg_name,
        "main_diag_name": case.main_diag_name,
        "los_days": case.los_days,
        "total_cost": case.total_cost,
        "profit_loss": case.profit_loss,
        "overall_level": overall_level,
        "explicit_anomaly_count": explicit_cnt,
        "suspected_risk_count": suspected_cnt,
        "indeterminate_count": indet_cnt,
        "dimensions": dimensions,
        "compliance_boundary_notice": "本核查仅基于已入库的 DRG 结算表、病案首页摘要及费用明细清单执行确定性规则校验；严禁将“疑似风险”等同于“医保违规”，涉及临床适应证的判定已严格标记为“无法判断（缺少医嘱/病程数据）”。",
        "ai_reserved_notice": RESERVED_NOTICE,
    }


def list_audited_cases(
    db: Session,
    department_id: Optional[int] = None,
    only_flagged: bool = False,
) -> dict[str, Any]:
    q = db.query(DrgCase)
    if department_id is not None:
        q = q.filter(DrgCase.department_id == department_id)
    cases = q.order_by(DrgCase.settlement_date.desc(), DrgCase.case_no.asc()).all()

    # Precompute DRG group average LOS
    los_by_group: dict[str, list[int]] = {}
    for c in cases:
        los_by_group.setdefault(c.drg_code, []).append(c.los_days)
    avg_los_map = {k: sum(v) / len(v) for k, v in los_by_group.items()}

    results = []
    for c in cases:
        res = audit_single_case(db, c, avg_los_map.get(c.drg_code, 7.0))
        if only_flagged and res["explicit_anomaly_count"] == 0 and res["suspected_risk_count"] == 0:
            continue
        results.append({
            "case_no": res["case_no"],
            "department_name": res["department_name"],
            "physician_name": res["physician_name"],
            "drg_code": res["drg_code"],
            "drg_name": res["drg_name"],
            "los_days": res["los_days"],
            "total_cost": res["total_cost"],
            "profit_loss": res["profit_loss"],
            "overall_level": res["overall_level"],
            "explicit_anomaly_count": res["explicit_anomaly_count"],
            "suspected_risk_count": res["suspected_risk_count"],
            "indeterminate_count": res["indeterminate_count"],
        })

    results.sort(key=lambda x: (x["explicit_anomaly_count"], x["suspected_risk_count"]), reverse=True)
    return {
        "total_audited": len(cases),
        "explicit_anomaly_cases": sum(1 for r in results if r["explicit_anomaly_count"] > 0),
        "suspected_risk_cases": sum(1 for r in results if r["explicit_anomaly_count"] == 0 and r["suspected_risk_count"] > 0),
        "cases": results,
        "ai_reserved_notice": RESERVED_NOTICE,
    }
