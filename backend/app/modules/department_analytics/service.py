import calendar
import statistics
from collections import defaultdict
from datetime import date
from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.tables import (
    CaseFeeDetail,
    DailyOperationalRecord,
    Department,
    DrgCase,
    Hospital,
)


def _month_bounds(y: int, m: int) -> tuple[date, date]:
    return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])


def _shift_month(y: int, m: int, delta: int) -> tuple[int, int]:
    total = y * 12 + (m - 1) + delta
    return total // 12, (total % 12) + 1


def _pct_change(curr: Optional[float], prev: Optional[float]) -> Optional[float]:
    if curr is None or prev is None or prev == 0:
        return None
    return round(((curr - prev) / abs(prev)) * 100.0, 2)


def _agg_ops(db: Session, dept_id: int, start_d: date, end_d: date) -> dict[str, Any]:
    rows = (
        db.query(DailyOperationalRecord)
        .filter(
            DailyOperationalRecord.department_id == dept_id,
            DailyOperationalRecord.record_date >= start_d,
            DailyOperationalRecord.record_date <= end_d,
        )
        .all()
    )
    if not rows:
        return {
            "has_data": False,
            "outpatient_visits": 0.0,
            "discharges": 0.0,
            "surgeries": 0.0,
            "bed_occupancy_rate": None,
            "avg_los": None,
            "medical_revenue": 0.0,
            "medical_expense": 0.0,
            "consumables_expense": 0.0,
            "net_surplus": 0.0,
            "suspect_count": 0,
        }

    visits = sum(r.outpatient_visits or 0 for r in rows)
    discharges = sum(r.discharges or 0 for r in rows)
    surgeries = sum(r.surgeries or 0 for r in rows)
    open_bd = sum(r.open_bed_days or 0.0 for r in rows)
    occ_bd = sum(r.occupied_bed_days or 0.0 for r in rows)
    rev = round(sum(r.medical_revenue or 0.0 for r in rows), 2)
    exp = round(sum(r.medical_expense or 0.0 for r in rows), 2)
    cons = round(sum(r.consumables_expense or 0.0 for r in rows), 2)
    suspect_cnt = sum(1 for r in rows if r.is_suspect)

    return {
        "has_data": True,
        "outpatient_visits": round(float(visits), 2),
        "discharges": round(float(discharges), 2),
        "surgeries": round(float(surgeries), 2),
        "bed_occupancy_rate": round((occ_bd / open_bd) * 100.0, 2) if open_bd > 0 else None,
        "avg_los": round(occ_bd / discharges, 2) if discharges > 0 else None,
        "medical_revenue": rev,
        "medical_expense": exp,
        "consumables_expense": cons,
        "net_surplus": round(rev - exp, 2),
        "suspect_count": suspect_cnt,
    }


def build_department_panorama(
    db: Session,
    month: Optional[str] = None,
    scoped_department_id: Optional[int] = None,
) -> dict[str, Any]:
    """1. 科室经营全景：汇总全院或授权科室的收入、支出、差额、出院人数、平均住院日、CMI 与 DRG 病组数。"""
    if month:
        yr, mo = map(int, month.split("-"))
    else:
        max_d = db.query(func.max(DailyOperationalRecord.record_date)).scalar() or date(2026, 11, 30)
        yr, mo = max_d.year, max_d.month
        month = f"{yr}-{mo:02d}"

    cur_s, cur_e = _month_bounds(yr, mo)
    py, pm = _shift_month(yr, mo, -1)
    prev_s, prev_e = _month_bounds(py, pm)

    q = db.query(Department).filter(Department.is_active == True)  # noqa: E712
    if scoped_department_id is not None:
        q = q.filter(Department.id == scoped_department_id)
    depts = q.order_by(Department.has_inpatient.desc(), Department.id.asc()).all()

    all_drg = db.query(DrgCase).all()
    drg_by_dept: dict[int, list[DrgCase]] = defaultdict(list)
    for c in all_drg:
        drg_by_dept[c.department_id].append(c)

    hosp = db.query(Hospital).first()
    att_th = hosp.attention_threshold_pct if hosp else 10.0

    items = []
    for d in depts:
        cur = _agg_ops(db, d.id, cur_s, cur_e)
        prev = _agg_ops(db, d.id, prev_s, prev_e)
        d_cases = drg_by_dept.get(d.id, [])
        drg_group_cnt = len({c.drg_code for c in d_cases})
        cmi = round(sum(c.weight for c in d_cases) / len(d_cases), 2) if d_cases else None
        drg_pl = round(sum(c.profit_loss for c in d_cases), 2) if d_cases else None

        rev_mom = _pct_change(cur["medical_revenue"], prev["medical_revenue"])
        exp_mom = _pct_change(cur["medical_expense"], prev["medical_expense"])
        los_mom = _pct_change(cur["avg_los"], prev["avg_los"])

        # Objective attention flag
        flag_reasons = []
        if cur["suspect_count"] > 0:
            flag_reasons.append("数据存疑")
        if exp_mom is not None and rev_mom is not None and (exp_mom - rev_mom) >= 8.0:
            flag_reasons.append("支出增速高于收入增速")
        if exp_mom is not None and exp_mom >= att_th:
            flag_reasons.append(f"支出环比+{exp_mom:.2f}%")
        if drg_pl is not None and drg_pl < 0:
            flag_reasons.append("DRG 累计亏损")

        items.append({
            "department_id": d.id,
            "department_code": d.code,
            "department_name": d.name,
            "category": "住院/DRG科室" if d.has_inpatient else "纯门急诊科室",
            "has_inpatient": d.has_inpatient,
            "has_drg": d.has_drg,
            "outpatient_visits": cur["outpatient_visits"],
            "discharges": cur["discharges"],
            "surgeries": cur["surgeries"],
            "bed_occupancy_rate": cur["bed_occupancy_rate"],
            "avg_los": cur["avg_los"],
            "los_mom_pct": los_mom,
            "medical_revenue": cur["medical_revenue"],
            "revenue_mom_pct": rev_mom,
            "medical_expense": cur["medical_expense"],
            "expense_mom_pct": exp_mom,
            "consumables_expense": cur["consumables_expense"],
            "net_surplus": cur["net_surplus"],
            "cmi": cmi,
            "drg_group_count": drg_group_cnt,
            "drg_case_count": len(d_cases),
            "drg_profit_loss": drg_pl,
            "is_suspect": cur["suspect_count"] > 0,
            "status": "suspect" if cur["suspect_count"] > 0 else ("attention" if flag_reasons else "normal"),
            "flag_reasons": flag_reasons,
        })

    return {
        "month": month,
        "period_range": {"start": cur_s.isoformat(), "end": cur_e.isoformat()},
        "prev_month": f"{py}-{pm:02d}",
        "department_count": len(items),
        "attention_department_count": sum(1 for x in items if x["status"] != "normal"),
        "departments": items,
    }


def build_department_detail(
    db: Session,
    department_id: int,
    month: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    """
    Task 03 完整科室深度分析：
    1. 科室经营概览与近 6 个月收支趋势
    2. 科室收入与支出变化来源拆解（药品/检查检验/手术耗材/治疗/中医/床位护理 + 病例量对比）
    3. 科室 DRG 病组分析（含病例盈亏分布与完整病案号）
    4. 科室 5 类确定性异常发现（数据依据 + 统计周期 + 规则阈值 + 待核查方向）
    5. 科室 6 段式客观经营分析报告
    """
    dept = db.get(Department, department_id)
    if not dept:
        return None

    hosp = db.query(Hospital).first()
    att_th = hosp.attention_threshold_pct if hosp else 10.0
    anom_th = hosp.anomaly_threshold_pct if hosp else 20.0

    if month:
        yr, mo = map(int, month.split("-"))
    else:
        max_d = db.query(func.max(DailyOperationalRecord.record_date)).scalar() or date(2026, 11, 30)
        yr, mo = max_d.year, max_d.month
        month = f"{yr}-{mo:02d}"

    cur_s, cur_e = _month_bounds(yr, mo)
    py, pm = _shift_month(yr, mo, -1)
    prev_s, prev_e = _month_bounds(py, pm)

    cur_ops = _agg_ops(db, dept.id, cur_s, cur_e)
    prev_ops = _agg_ops(db, dept.id, prev_s, prev_e)

    # 6-month operational trend
    monthly_trend = []
    for i in range(5, -1, -1):
        ty, tm = _shift_month(yr, mo, -i)
        ms, me = _month_bounds(ty, tm)
        m_agg = _agg_ops(db, dept.id, ms, me)
        monthly_trend.append({
            "month": f"{ty}-{tm:02d}",
            "medical_revenue": m_agg["medical_revenue"],
            "medical_expense": m_agg["medical_expense"],
            "consumables_expense": m_agg["consumables_expense"],
            "net_surplus": m_agg["net_surplus"],
            "outpatient_visits": m_agg["outpatient_visits"],
            "discharges": m_agg["discharges"],
            "avg_los": m_agg["avg_los"],
            "suspect": m_agg["suspect_count"] > 0,
        })

    # Hospital-wide DRG averages for benchmarking
    all_cases = db.query(DrgCase).all()
    dept_cases = [c for c in all_cases if c.department_id == dept.id]
    dept_case_nos = [c.case_no for c in dept_cases]

    hosp_avg_drug = round(sum(c.drug_ratio for c in all_cases) / len(all_cases), 2) if all_cases else 0.0
    hosp_avg_exam = round(sum(c.exam_ratio for c in all_cases) / len(all_cases), 2) if all_cases else 0.0
    hosp_avg_cons = round(sum(c.consumable_ratio for c in all_cases) / len(all_cases), 2) if all_cases else 0.0

    # Fee category breakdown for department (current month vs previous month if DRG cases exist, else all dept cases)
    fees = db.query(CaseFeeDetail).filter(CaseFeeDetail.case_no.in_(dept_case_nos)).all() if dept_case_nos else []
    case_month_map = {c.case_no: c.settlement_date.strftime("%Y-%m") for c in dept_cases}

    cat_totals: dict[str, float] = defaultdict(float)
    cat_curr_m: dict[str, float] = defaultdict(float)
    cat_prev_m: dict[str, float] = defaultdict(float)
    prev_month_str = f"{py}-{pm:02d}"

    for f in fees:
        cat_totals[f.standard_category] += f.amount
        cm = case_month_map.get(f.case_no)
        if cm == month:
            cat_curr_m[f.standard_category] += f.amount
        elif cm == prev_month_str:
            cat_prev_m[f.standard_category] += f.amount

    total_fee_amt = round(sum(cat_totals.values()), 2)
    expense_decomposition = []
    for cat_name, total_v in sorted(cat_totals.items(), key=lambda kv: kv[1], reverse=True):
        c_v = round(cat_curr_m.get(cat_name, 0.0), 2)
        p_v = round(cat_prev_m.get(cat_name, 0.0), 2)
        expense_decomposition.append({
            "category": cat_name,
            "total_amount": round(total_v, 2),
            "ratio_pct": round((total_v / total_fee_amt) * 100.0, 2) if total_fee_amt > 0 else 0.0,
            "curr_month_amount": c_v,
            "prev_month_amount": p_v,
            "mom_diff": round(c_v - p_v, 2),
            "mom_pct": _pct_change(c_v, p_v),
        })

    # DRG group analysis for this department
    by_drg: dict[str, list[DrgCase]] = defaultdict(list)
    for c in dept_cases:
        by_drg[c.drg_code].append(c)

    drg_groups = []
    high_variance_groups = []
    for gcode, g_cases in by_drg.items():
        cnt = len(g_cases)
        g_pay = round(sum(x.drg_payable for x in g_cases), 2)
        g_cost = round(sum(x.total_cost for x in g_cases), 2)
        g_pl = round(sum(x.profit_loss for x in g_cases), 2)
        g_sr = round((g_pl / g_pay) * 100.0, 2) if g_pay else 0.0
        g_cmi = round(sum(x.weight for x in g_cases) / cnt, 2)
        g_los = round(sum(x.los_days for x in g_cases) / cnt, 2)

        costs = [x.total_cost for x in g_cases]
        spread = round(max(costs) - min(costs), 2) if cnt > 1 else 0.0
        cv = round((statistics.pstdev(costs) / (sum(costs) / cnt)) * 100.0, 2) if cnt > 1 and sum(costs) > 0 else 0.0
        if cv >= 18.0 or spread >= 2500.0:
            high_variance_groups.append((gcode, g_cases[0].drg_name, spread, cv, cnt))

        drg_groups.append({
            "drg_code": gcode,
            "drg_name": g_cases[0].drg_name,
            "case_count": cnt,
            "loss_case_count": sum(1 for x in g_cases if x.profit_loss < 0),
            "cmi": g_cmi,
            "avg_los": g_los,
            "drg_payable": g_pay,
            "total_cost": g_cost,
            "profit_loss": g_pl,
            "surplus_ratio": g_sr,
            "cost_spread": spread,
            "cost_cv_pct": cv,
            "status": "关注" if g_pl < 0 or g_sr < 0 else "正向",
            "case_nos": [x.case_no for x in g_cases],
        })
    drg_groups.sort(key=lambda x: x["profit_loss"])

    # 4. Deterministic 5-Type Department Anomaly Detection Engine
    rev_mom = _pct_change(cur_ops["medical_revenue"], prev_ops["medical_revenue"])
    exp_mom = _pct_change(cur_ops["medical_expense"], prev_ops["medical_expense"])
    cons_mom = _pct_change(cur_ops["consumables_expense"], prev_ops["consumables_expense"])
    los_mom = _pct_change(cur_ops["avg_los"], prev_ops["avg_los"])

    anomalies: list[dict[str, Any]] = []

    if cur_ops["suspect_count"] > 0:
        anomalies.append({
            "type": "数据质量异常",
            "severity": "suspect",
            "title": f"{dept.name}本期存在 {cur_ops['suspect_count']} 条数据存疑记录",
            "evidence": f"{month} 周期内检出缺失或质检未通过记录 {cur_ops['suspect_count']} 条。",
            "period": month,
            "threshold": "完整率需达 100%",
            "verify_direction": "请先在数据中心核对缺失日期的原始科室报表，数据补齐前不作确定性结论。",
        })

    if exp_mom is not None and (exp_mom >= att_th or (rev_mom is not None and exp_mom - rev_mom >= 8.0)):
        anomalies.append({
            "type": "收支异常波动",
            "severity": "anomaly" if exp_mom >= anom_th else "attention",
            "title": f"医疗支出环比变化 {exp_mom:+.2f}%（同期收入环比 {rev_mom if rev_mom is not None else 0:+.2f}%）",
            "evidence": f"{month} 医疗支出 {cur_ops['medical_expense'] / 10000:.2f} 万元（上月 {prev_ops['medical_expense'] / 10000:.2f} 万元），耗材支出环比 {cons_mom if cons_mom is not None else 0:+.2f}%。",
            "period": f"{prev_month_str} → {month}",
            "threshold": f"支出环比 ≥ +{att_th:.2f}% 或支出增速高于收入增速 ≥ 8.00 个百分点",
            "verify_direction": "核查费用拆解表中增幅最高的费用类别（药品/耗材/检查），并结合同期病例量与手术台次确认是否为业务结构变化。",
        })

    if los_mom is not None and abs(los_mom) >= att_th:
        anomalies.append({
            "type": "平均住院日波动",
            "severity": "anomaly" if abs(los_mom) >= anom_th else "attention",
            "title": f"平均住院日环比变化 {los_mom:+.2f}%",
            "evidence": f"本期平均住院日 {cur_ops['avg_los']:.2f} 天（上期 {prev_ops['avg_los']:.2f} 天）。",
            "period": f"{prev_month_str} → {month}",
            "threshold": f"环比波动 ≥ ±{att_th:.2f}%",
            "verify_direction": "核查是否存在重症疑难病例集中出院或住院流程衔接延误。",
        })

    loss_groups = [g for g in drg_groups if g["profit_loss"] < 0]
    if loss_groups:
        worst_g = loss_groups[0]
        anomalies.append({
            "type": "DRG 病组收支差额异常",
            "severity": "anomaly",
            "title": f"{len(loss_groups)} 个 DRG 病组处于亏损状态（最大亏损组：{worst_g['drg_code']}）",
            "evidence": f"{worst_g['drg_code']}（{worst_g['drg_name']}）共 {worst_g['case_count']} 例，累计盈亏 {worst_g['profit_loss']:.2f} 元，结余比 {worst_g['surplus_ratio']:.2f}%。",
            "period": "已入库 DRG 结算周期",
            "threshold": "DRG 病组累计盈亏 < 0 元",
            "verify_direction": "点击下方 DRG 病组展开病案号清单，结合并发症与手术复杂度逐例核对费用构成，勿简单归咎于管理不善。",
        })

    if dept_cases:
        d_drug = round(sum(c.drug_ratio for c in dept_cases) / len(dept_cases), 2)
        d_exam = round(sum(c.exam_ratio for c in dept_cases) / len(dept_cases), 2)
        d_cons = round(sum(c.consumable_ratio for c in dept_cases) / len(dept_cases), 2)
        exceeded = []
        if d_cons > hosp_avg_cons + 5.0:
            exceeded.append(f"耗材占比 {d_cons:.2f}%（高于全院均值 {hosp_avg_cons:.2f}%）")
        if d_drug > hosp_avg_drug + 5.0:
            exceeded.append(f"药占比 {d_drug:.2f}%（高于全院均值 {hosp_avg_drug:.2f}%）")
        if d_exam > hosp_avg_exam + 5.0:
            exceeded.append(f"检查占比 {d_exam:.2f}%（高于全院均值 {hosp_avg_exam:.2f}%）")
        if exceeded:
            anomalies.append({
                "type": "费用结构占比偏高",
                "severity": "attention",
                "title": "科室费用结构部分科目显著高于全院均值",
                "evidence": "；".join(exceeded) + "。",
                "period": "已入库 DRG 结算周期",
                "threshold": "高于全院均值 +5.00 个百分点",
                "verify_direction": "结合本科室专科手术/诊疗属性核实高占比科目，排查是否存在高值耗材或辅助用药集中波动。",
            })

    if high_variance_groups:
        hg = high_variance_groups[0]
        anomalies.append({
            "type": "同病组费用离散度偏大",
            "severity": "attention",
            "title": f"{hg[0]} 病组内不同病例费用差异较大（极差 {hg[2]:.2f} 元）",
            "evidence": f"{hg[0]}（{hg[1]}）{hg[4]} 例病例总费用变异系数 CV = {hg[3]:.2f}%，高低极差 {hg[2]:.2f} 元。",
            "period": "已入库 DRG 结算周期",
            "threshold": "组内费用 CV ≥ 18.00% 或极差 ≥ 2500.00 元",
            "verify_direction": "展开该病组查看“离散费用科目”，核查差异是否源于病情严重度、合并症或手术方式不同。",
        })

    # 5. 6-Section Structured Objective Department Report Summary
    top_cat_desc = (
        f"费用占比最高为「{expense_decomposition[0]['category']}」（{expense_decomposition[0]['ratio_pct']:.2f}%）"
        if expense_decomposition
        else "本科室为纯门急诊科室，暂无住院费用明细清单。"
    )
    report_sections = [
        {
            "index": 1,
            "title": "经营整体情况",
            "content": f"{month} 本院{dept.name}（{'住院/DRG科室' if dept.has_inpatient else '纯门急诊科室'}）完成门诊 {cur_ops['outpatient_visits']:.2f} 人次、出院 {cur_ops['discharges']:.2f} 人、手术 {cur_ops['surgeries']:.2f} 台次；医疗收入 {cur_ops['medical_revenue'] / 10000:.2f} 万元，医疗支出 {cur_ops['medical_expense'] / 10000:.2f} 万元，收支差额 {cur_ops['net_surplus'] / 10000:.2f} 万元。",
        },
        {
            "index": 2,
            "title": "收入与支出趋势",
            "content": f"较上月（{prev_month_str}），医疗收入环比 {rev_mom if rev_mom is not None else 0:+.2f}%，医疗支出环比 {exp_mom if exp_mom is not None else 0:+.2f}%，耗材支出环比 {cons_mom if cons_mom is not None else 0:+.2f}%。近 6 个月趋势已由程序按日级记录聚合生成，无人工估算。",
        },
        {
            "index": 3,
            "title": "费用结构拆解",
            "content": f"{top_cat_desc}（已入库住院费用明细总额 {total_fee_amt:.2f} 元）。系统仅呈现客观科目占比与环比变化，不直接替代临床合理性判断。",
        },
        {
            "index": 4,
            "title": "DRG 病组表现",
            "content": (
                f"本科室共纳入 {len(drg_groups)} 个 DRG 病组、{len(dept_cases)} 例结算病例，其中亏损病组 {len(loss_groups)} 个。"
                if dept.has_drg
                else "本科室不含住院病区，不涉及 DRG 住院病组结算。"
            ),
        },
        {
            "index": 5,
            "title": "重点关注问题",
            "content": (
                f"本期确定性规则共识别 {len(anomalies)} 项待核查异常：" + "；".join(f"【{a['type']}】{a['title']}" for a in anomalies)
                if anomalies
                else "本期未触发预设规则阈值异常。"
            ),
        },
        {
            "index": 6,
            "title": "数据证据与核查方向",
            "content": "所有数字均来自本系统统一模拟数据批次，支持下钻至具体 DRG 病组与完整病案号清单。核查时应结合病例严重程度、并发症及手术复杂度综合研判；管理整改任务跟踪为 Hospital Insight 独立规划能力（不依赖 TraceLens），报告后续可扩展 Excel/HTML/PPT 导出。",
        },
    ]

    return {
        "department": {
            "id": dept.id,
            "code": dept.code,
            "name": dept.name,
            "category": "住院/DRG科室" if dept.has_inpatient else "纯门急诊科室",
            "has_inpatient": dept.has_inpatient,
            "has_drg": dept.has_drg,
            "open_beds": dept.open_beds,
        },
        "month": month,
        "prev_month": prev_month_str,
        "overview": {
            **cur_ops,
            "revenue_mom_pct": rev_mom,
            "expense_mom_pct": exp_mom,
            "consumables_mom_pct": cons_mom,
            "los_mom_pct": los_mom,
            "cmi": round(sum(c.weight for c in dept_cases) / len(dept_cases), 2) if dept_cases else None,
            "drg_group_count": len(drg_groups),
            "drg_case_count": len(dept_cases),
        },
        "monthly_trend": monthly_trend,
        "expense_decomposition": expense_decomposition,
        "drg_groups": drg_groups,
        "drg_complexity_notice": "注：病组盈亏分析需结合病例严重程度、并发症与手术复杂度综合判断，不能简单拿不同患者费用直接横向攀比，也不得将 DRG 亏损直接等同于科室管理不善。",
        "anomalies": anomalies,
        "report_sections": report_sections,
        "export_roadmap_notice": "本科室经营分析报告汇总已就绪；后续阶段将扩展一键导出 Excel / HTML / PPT，且整改追踪为 Hospital Insight 独立规划模块（不依赖 TraceLens）。",
    }
