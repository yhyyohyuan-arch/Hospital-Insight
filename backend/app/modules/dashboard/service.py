import calendar
from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.tables import (
    DailyOperationalRecord,
    DataBatch,
    DataQualityRecord,
    Department,
    DrgCase,
    Hospital,
    IndicatorDefinition,
)
from app.modules.ai.generator import RESERVED_NOTICE


def _month_bounds(y: int, m: int) -> tuple[date, date]:
    last_day = calendar.monthrange(y, m)[1]
    return date(y, m, 1), date(y, m, last_day)


def _shift_month(y: int, m: int, delta: int) -> tuple[int, int]:
    total = y * 12 + (m - 1) + delta
    return total // 12, (total % 12) + 1


def _period_ranges(period: str, anchor: date) -> tuple[tuple[date, date], tuple[date, date], tuple[date, date], str]:
    if period == "day":
        cur = (anchor, anchor)
        prev = (anchor - timedelta(days=1), anchor - timedelta(days=1))
        yoy = (date(anchor.year - 1, anchor.month, min(anchor.day, calendar.monthrange(anchor.year - 1, anchor.month)[1])),) * 2
        label = anchor.isoformat()
    elif period == "week":
        start = anchor - timedelta(days=anchor.weekday())
        end = start + timedelta(days=6)
        cur = (start, end)
        prev = (start - timedelta(days=7), end - timedelta(days=7))
        yoy = (start - timedelta(days=364), end - timedelta(days=364))
        label = f"{start.isoformat()} ~ {end.isoformat()}"
    elif period == "year":
        cur = (date(anchor.year, 1, 1), date(anchor.year, 12, 31))
        prev = (date(anchor.year - 1, 1, 1), date(anchor.year - 1, 12, 31))
        yoy = prev
        label = f"{anchor.year}年"
    else:  # month
        cur = _month_bounds(anchor.year, anchor.month)
        py, pm = _shift_month(anchor.year, anchor.month, -1)
        prev = _month_bounds(py, pm)
        yoy = _month_bounds(anchor.year - 1, anchor.month)
        label = f"{anchor.year}年{anchor.month:02d}月"
    return cur, prev, yoy, label


def _aggregate_window(
    db: Session,
    start_d: date,
    end_d: date,
    department_id: Optional[int] = None,
) -> dict[str, Any]:
    q = db.query(DailyOperationalRecord).filter(
        DailyOperationalRecord.record_date >= start_d,
        DailyOperationalRecord.record_date <= end_d,
    )
    if department_id is not None:
        q = q.filter(DailyOperationalRecord.department_id == department_id)
    rows = q.all()

    if not rows:
        return {"has_data": False, "record_count": 0, "suspect_count": 0, "suspect_reasons": [], "batch_ids": []}

    visits = sum(r.outpatient_visits or 0 for r in rows)
    discharges = sum(r.discharges or 0 for r in rows)
    surgeries = sum(r.surgeries or 0 for r in rows)
    open_bd = sum(r.open_bed_days or 0.0 for r in rows)
    occ_bd = sum(r.occupied_bed_days or 0.0 for r in rows)
    rev = sum(r.medical_revenue or 0.0 for r in rows)
    exp = sum(r.medical_expense or 0.0 for r in rows)
    cons = sum(r.consumables_expense or 0.0 for r in rows)

    bed_occ = round((occ_bd / open_bd) * 100.0, 2) if open_bd > 0 else None
    avg_los = round(occ_bd / discharges, 2) if discharges > 0 else None
    suspect_rows = [r for r in rows if r.is_suspect]
    suspect_reasons = list({r.suspect_reason for r in suspect_rows if r.suspect_reason})
    batch_ids = sorted({r.batch_id for r in rows})

    return {
        "has_data": True,
        "record_count": len(rows),
        "suspect_count": len(suspect_rows),
        "suspect_reasons": suspect_reasons,
        "batch_ids": batch_ids,
        "metrics": {
            "outpatient_visits": round(float(visits), 2),
            "discharges": round(float(discharges), 2),
            "surgeries": round(float(surgeries), 2),
            "bed_occupancy_rate": bed_occ,
            "avg_los": avg_los,
            "medical_revenue": round(rev, 2),
            "medical_expense": round(exp, 2),
            "consumables_expense": round(cons, 2),
        },
    }


def _pct_change(cur: Optional[float], base: Optional[float]) -> Optional[float]:
    if cur is None or base is None or base == 0:
        return None
    return round(((cur - base) / abs(base)) * 100.0, 2)


def _evaluate_status(
    polarity: str,
    cur_val: Optional[float],
    mom_pct: Optional[float],
    is_suspect: bool,
    att_th: float,
    anom_th: float,
) -> tuple[str, str]:
    """Return (status_code, direction_semantic): status in normal|attention|anomaly|suspect."""
    if is_suspect or cur_val is None:
        return "suspect", "suspect"
    if polarity == "target_band":
        if cur_val < 65.0 or cur_val > 105.0:
            return "anomaly", "bad"
        if cur_val < 75.0 or cur_val > 95.0:
            return "attention", "warn"
        return "normal", "good"
    if mom_pct is None:
        return "normal", "neutral"

    # Deterioration check based on polarity
    is_bad_dir = (polarity == "higher_better" and mom_pct < 0) or (polarity == "lower_better" and mom_pct > 0)
    abs_chg = abs(mom_pct)
    if is_bad_dir:
        if abs_chg >= anom_th:
            return "anomaly", "bad"
        if abs_chg >= att_th:
            return "attention", "warn"
    else:
        if abs_chg >= anom_th * 1.5:
            return "attention", "warn"  # Sudden spike still worth checking
    return "normal", "good" if not is_bad_dir else "neutral"


def build_overview_dashboard(
    db: Session,
    period: str = "month",
    anchor_date: Optional[date] = None,
    department_id: Optional[int] = None,
) -> dict[str, Any]:
    hosp = db.query(Hospital).first()
    att_th = hosp.attention_threshold_pct if hosp else 10.0
    anom_th = hosp.anomaly_threshold_pct if hosp else 20.0
    consec_n = hosp.consecutive_decline_periods if hosp else 2

    if anchor_date is None:
        max_d = db.query(func.max(DailyOperationalRecord.record_date)).scalar()
        anchor_date = max_d or date(2026, 11, 30)

    cur_range, prev_range, yoy_range, period_label = _period_ranges(period, anchor_date)
    cur_agg = _aggregate_window(db, cur_range[0], cur_range[1], department_id)
    prev_agg = _aggregate_window(db, prev_range[0], prev_range[1], department_id)
    yoy_agg = _aggregate_window(db, yoy_range[0], yoy_range[1], department_id)

    defs = db.query(IndicatorDefinition).order_by(IndicatorDefinition.id.asc()).all()
    batches = {b.id: b for b in db.query(DataBatch).all()}
    source_batches = [
        {
            "batch_code": batches[bid].batch_code,
            "filename": batches[bid].filename,
            "is_demo": batches[bid].is_demo,
            "created_at": batches[bid].created_at.isoformat(),
        }
        for bid in cur_agg.get("batch_ids", [])
        if bid in batches
    ]

    # Build trend windows (for chart & consecutive deterioration detection)
    trend_points = []
    if period == "day":
        for i in range(13, -1, -1):
            d = anchor_date - timedelta(days=i)
            agg = _aggregate_window(db, d, d, department_id)
            m = agg.get("metrics", {})
            trend_points.append({"label": d.strftime("%m-%d"), "start": d.isoformat(), "end": d.isoformat(), "suspect": agg.get("suspect_count", 0) > 0, **m})
    elif period == "week":
        base_start = anchor_date - timedelta(days=anchor_date.weekday())
        for i in range(11, -1, -1):
            ws = base_start - timedelta(days=7 * i)
            we = ws + timedelta(days=6)
            agg = _aggregate_window(db, ws, we, department_id)
            m = agg.get("metrics", {})
            trend_points.append({"label": ws.strftime("%m/%d周"), "start": ws.isoformat(), "end": we.isoformat(), "suspect": agg.get("suspect_count", 0) > 0, **m})
    elif period == "year":
        for y in range(anchor_date.year - 1, anchor_date.year + 1):
            ys, ye = date(y, 1, 1), date(y, 12, 31)
            agg = _aggregate_window(db, ys, ye, department_id)
            if agg["has_data"]:
                m = agg.get("metrics", {})
                trend_points.append({"label": f"{y}年", "start": ys.isoformat(), "end": ye.isoformat(), "suspect": agg.get("suspect_count", 0) > 0, **m})
    else:  # month (last 12 months)
        for i in range(11, -1, -1):
            ty, tm = _shift_month(anchor_date.year, anchor_date.month, -i)
            ms, me = _month_bounds(ty, tm)
            agg = _aggregate_window(db, ms, me, department_id)
            m = agg.get("metrics", {})
            trend_points.append({"label": f"{ty}-{tm:02d}", "start": ms.isoformat(), "end": me.isoformat(), "suspect": agg.get("suspect_count", 0) > 0, **m})

    cards = []
    anomalies = []
    is_period_suspect = cur_agg.get("suspect_count", 0) > 0

    for d in defs:
        cur_v = cur_agg.get("metrics", {}).get(d.code) if cur_agg["has_data"] else None
        prev_v = prev_agg.get("metrics", {}).get(d.code) if prev_agg["has_data"] else None
        yoy_v = yoy_agg.get("metrics", {}).get(d.code) if yoy_agg["has_data"] else None

        mom = _pct_change(cur_v, prev_v)
        yoy = _pct_change(cur_v, yoy_v)
        status_code, semantic = _evaluate_status(d.polarity, cur_v, mom, is_period_suspect, att_th, anom_th)

        # Check consecutive N periods deterioration
        consec_bad = False
        if len(trend_points) >= consec_n + 1 and not is_period_suspect:
            vals = [tp.get(d.code) for tp in trend_points[-(consec_n + 1):]]
            if all(v is not None for v in vals):
                diffs = [vals[i + 1] - vals[i] for i in range(consec_n)]
                if d.polarity == "higher_better" and all(df < 0 for df in diffs):
                    consec_bad = True
                elif d.polarity == "lower_better" and all(df > 0 for df in diffs):
                    consec_bad = True

        if consec_bad and status_code == "normal":
            status_code = "attention"
            semantic = "warn"

        sparkline = [tp.get(d.code) for tp in trend_points[-6:]]
        cards.append({
            "code": d.code,
            "name": d.name,
            "dimension": d.dimension,
            "unit": d.unit,
            "is_monetary": d.code in ("medical_revenue", "medical_expense", "consumables_expense"),
            "polarity": d.polarity,
            "current_value": cur_v,
            "previous_value": prev_v,
            "yoy_value": yoy_v,
            "mom_pct": mom,
            "yoy_pct": yoy,
            "status": status_code,
            "semantic": semantic,
            "consecutive_worsening": consec_bad,
            "sparkline": sparkline,
            "provenance": {
                "business_definition": d.business_definition,
                "formula": d.formula,
                "data_source": d.data_source,
                "owner_department": d.owner_department,
                "validation_rule": d.validation_rule,
                "version": d.version,
                "period_range": f"{cur_range[0].isoformat()} ~ {cur_range[1].isoformat()}",
                "record_count": cur_agg.get("record_count", 0),
                "suspect_count": cur_agg.get("suspect_count", 0),
                "suspect_reasons": cur_agg.get("suspect_reasons", []),
                "batches": source_batches,
            },
        })

        if status_code in ("attention", "anomaly", "suspect") or consec_bad:
            if status_code == "suspect":
                fact_desc = f"本期存在 {cur_agg['suspect_count']} 条质检存疑记录（{'；'.join(cur_agg['suspect_reasons'])}），已禁用确定性结论。"
                verify_items = ["核对缺失日期原始报表", "检查数据中心质检记录"]
            elif consec_bad:
                fact_desc = f"{d.name}已连续 {consec_n} 个统计周期呈恶化趋势，本期环比变化 {mom if mom is not None else 0:.2f}%。"
                verify_items = ["核查相关科室业务量变化", "核对统计口径及季节性因素"]
            else:
                fact_desc = f"{d.name}本期环比变化 {mom if mom is not None else 0:.2f}%（关注阈值 ±{att_th:.2f}%，异常阈值 ±{anom_th:.2f}%）。"
                verify_items = ["核对高波动科室明细", "排查是否存在集中结算或口径调整"]
            anomalies.append({
                "indicator_code": d.code,
                "indicator_name": d.name,
                "severity": status_code,
                "mom_pct": mom,
                "fact_summary": fact_desc,
                "items_to_verify": verify_items,
                "ai_explanation_reserved": RESERVED_NOTICE,
            })

    # Department breakdown for current period
    dept_q = db.query(Department).filter(Department.is_active == True)  # noqa: E712
    if department_id is not None:
        dept_q = dept_q.filter(Department.id == department_id)
    depts = dept_q.order_by(Department.has_inpatient.desc(), Department.id.asc()).all()

    dept_breakdown = []
    for dept in depts:
        d_agg = _aggregate_window(db, cur_range[0], cur_range[1], dept.id)
        m = d_agg.get("metrics", {})
        dept_breakdown.append({
            "department_id": dept.id,
            "department_name": dept.name,
            "category": "住院/DRG科室" if dept.has_inpatient else "纯门急诊科室",
            "has_inpatient": dept.has_inpatient,
            "outpatient_visits": m.get("outpatient_visits", 0.0),
            "discharges": m.get("discharges", 0.0),
            "surgeries": m.get("surgeries", 0.0),
            "bed_occupancy_rate": m.get("bed_occupancy_rate"),
            "avg_los": m.get("avg_los"),
            "medical_revenue": m.get("medical_revenue", 0.0),
            "medical_expense": m.get("medical_expense", 0.0),
            "consumables_expense": m.get("consumables_expense", 0.0),
            "net_surplus": round((m.get("medical_revenue") or 0.0) - (m.get("medical_expense") or 0.0), 2),
            "is_suspect": d_agg.get("suspect_count", 0) > 0,
        })

    unresolved_q = db.query(DataQualityRecord).filter(DataQualityRecord.is_resolved == False).count()  # noqa: E712
    latest_batch = db.query(DataBatch).order_by(DataBatch.id.desc()).first()

    # Top DRG focus groups (sorted by lowest profit_loss for executive attention)
    drg_q = db.query(DrgCase)
    if department_id is not None:
        drg_q = drg_q.filter(DrgCase.department_id == department_id)
    drg_cases = drg_q.all()
    dept_name_map = {d.id: d.name for d in db.query(Department).all()}
    drg_by_code: dict[str, list[DrgCase]] = defaultdict(list)
    for c in drg_cases:
        drg_by_code[c.drg_code].append(c)

    top_drg_focus = []
    for gcode, g_cases in drg_by_code.items():
        cnt = len(g_cases)
        g_pay = round(sum(x.drg_payable for x in g_cases), 2)
        g_cost = round(sum(x.total_cost for x in g_cases), 2)
        g_pl = round(sum(x.profit_loss for x in g_cases), 2)
        g_sr = round((g_pl / g_pay) * 100.0, 2) if g_pay else 0.0
        top_drg_focus.append({
            "drg_code": gcode,
            "drg_name": g_cases[0].drg_name,
            "departments": sorted({dept_name_map.get(x.department_id, "") for x in g_cases}),
            "case_count": cnt,
            "loss_case_count": sum(1 for x in g_cases if x.profit_loss < 0),
            "avg_cost": round(g_cost / cnt, 2),
            "avg_payable": round(g_pay / cnt, 2),
            "profit_loss": g_pl,
            "surplus_ratio": g_sr,
            "case_nos": [x.case_no for x in g_cases],
        })
    top_drg_focus.sort(key=lambda x: x["profit_loss"])

    # Synthesize Top 3 objective management focus items (strictly factual, zero AI advice)
    top_three_focus: list[dict[str, Any]] = []
    if is_period_suspect:
        top_three_focus.append({
            "rank": len(top_three_focus) + 1,
            "category": "数据质量拦截",
            "title": f"本期检出 {cur_agg['suspect_count']} 条数据存疑记录",
            "highlight": "数据存疑",
            "severity": "suspect",
            "fact_summary": f"涉及原因：{'；'.join(cur_agg['suspect_reasons'])}。系统已暂停自动确定性判断，请先核对源报表。",
            "verify_points": ["核对缺失日期报表", "查看数据中心质检记录"],
            "drilldown_type": "data_center",
            "drilldown_target": None,
            "ai_reserved_notice": RESERVED_NOTICE,
        })

    for anom in anomalies:
        if len(top_three_focus) >= 2:
            break
        if anom["severity"] == "suspect":
            continue
        top_three_focus.append({
            "rank": len(top_three_focus) + 1,
            "category": "经营指标异动",
            "title": f"{anom['indicator_name']}触发{('异常' if anom['severity'] == 'anomaly' else '关注')}预警",
            "highlight": f"环比 {anom['mom_pct']:+.2f}%" if anom["mom_pct"] is not None else "趋势关注",
            "severity": anom["severity"],
            "fact_summary": anom["fact_summary"],
            "verify_points": anom["items_to_verify"],
            "drilldown_type": "indicator",
            "drilldown_target": anom["indicator_code"],
            "ai_reserved_notice": RESERVED_NOTICE,
        })

    if top_drg_focus and len(top_three_focus) < 3:
        worst = top_drg_focus[0]
        top_three_focus.append({
            "rank": len(top_three_focus) + 1,
            "category": "DRG 重点病组",
            "title": f"{worst['drg_code']} {worst['drg_name'][:14]}盈亏承压",
            "highlight": f"{worst['profit_loss']:+.2f} 元",
            "severity": "anomaly" if worst["profit_loss"] < 0 else "attention",
            "fact_summary": f"涉及{'、'.join(worst['departments'])}，共 {worst['case_count']} 例（亏损 {worst['loss_case_count']} 例），综合结余比 {worst['surplus_ratio']:.2f}%。",
            "verify_points": ["对比同病组离散费用项", "追溯亏损病案号费用明细"],
            "drilldown_type": "drg_group",
            "drilldown_target": worst["drg_code"],
            "ai_reserved_notice": RESERVED_NOTICE,
        })

    if len(top_three_focus) < 3 and dept_breakdown:
        sorted_depts = sorted(dept_breakdown, key=lambda x: x["net_surplus"])
        low_d = sorted_depts[0]
        top_three_focus.append({
            "rank": len(top_three_focus) + 1,
            "category": "科室收支观察",
            "title": f"{low_d['department_name']}本期收支结余偏低",
            "highlight": f"{low_d['net_surplus'] / 10000:.2f} 万元",
            "severity": "attention" if low_d["net_surplus"] >= 0 else "anomaly",
            "fact_summary": f"本期医疗收入 {low_d['medical_revenue'] / 10000:.2f} 万元，医疗支出 {low_d['medical_expense'] / 10000:.2f} 万元，耗材支出 {low_d['consumables_expense'] / 10000:.2f} 万元。",
            "verify_points": ["下钻查看本科室 DRG 盈亏分布", "核对本科室耗材与药品占比"],
            "drilldown_type": "department",
            "drilldown_target": low_d["department_id"],
            "ai_reserved_notice": RESERVED_NOTICE,
        })

    return {
        "hospital_name": hosp.name if hosp else "本院",
        "hospital_level": hosp.hospital_level if hosp else "二级中医综合医院",
        "period": period,
        "period_label": period_label,
        "date_range": {"start": cur_range[0].isoformat(), "end": cur_range[1].isoformat()},
        "anchor_date": anchor_date.isoformat(),
        "data_quality": {
            "status": "suspect" if is_period_suspect else "passed",
            "period_suspect_records": cur_agg.get("suspect_count", 0),
            "suspect_reasons": cur_agg.get("suspect_reasons", []),
            "total_unresolved_issues": unresolved_q,
            "latest_updated_at": latest_batch.created_at.isoformat() if latest_batch else None,
            "is_demo_included": any(b["is_demo"] for b in source_batches),
        },
        "thresholds": {
            "attention_pct": att_th,
            "anomaly_pct": anom_th,
            "consecutive_periods": consec_n,
        },
        "cards": cards,
        "trend": trend_points,
        "anomalies": anomalies,
        "top_three_focus": top_three_focus,
        "top_drg_focus": top_drg_focus[:6],
        "department_breakdown": dept_breakdown,
        "ai_reserved_notice": RESERVED_NOTICE,
    }
