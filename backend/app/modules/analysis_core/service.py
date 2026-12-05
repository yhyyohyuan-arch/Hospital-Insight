"""Unified Business Analysis & Cockpit Service (Stage B + Stage D).

Reads existing SQLite tables (DailyOperationalRecord, Department, DataQualityRecord, DrgCase)
and produces standardized Stage A AnalysisResult & EvidenceRecord outputs with Decimal precision,
comparable MTD/full-month time windows, explicit anomaly rules, data quality status, and strict
department-scope isolation.
"""

from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.tables import DailyOperationalRecord, DataQualityRecord, Department, DrgCase
from app.modules.analysis_core.enums import (
    AnalysisResultStatus,
    ConfidenceLevel,
    DataQualityStatus,
    DepartmentScopeType,
    EvidenceSourceType,
    FindingLevel,
)
from app.modules.analysis_core.metric_registry import DEFAULT_METRIC_REGISTRY
from app.modules.analysis_core.schemas import AnalysisFinding, AnalysisResult, EvidenceRecord


def _d(val: Any) -> Decimal:
    if val is None:
        return Decimal("0")
    return Decimal(str(val))


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _q4(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _dept_map(db: Session) -> Dict[int, Department]:
    return {d.id: d for d in db.query(Department).filter(Department.is_active == True).all()}  # noqa: E712


def _empty_bucket() -> Dict[str, Any]:
    return {
        "revenue": Decimal("0"),
        "expense": Decimal("0"),
        "consumables": Decimal("0"),
        "outpatient_visits": Decimal("0"),
        "discharges": Decimal("0"),
        "surgeries": Decimal("0"),
        "suspect_rows": Decimal("0"),
        "row_count": 0,
        "dates": set(),
    }


def _aggregate_rows(rows: List[DailyOperationalRecord]) -> Dict[str, Any]:
    b = _empty_bucket()
    for r in rows:
        b["revenue"] += _d(r.medical_revenue)
        b["expense"] += _d(r.medical_expense)
        b["consumables"] += _d(r.consumables_expense)
        b["outpatient_visits"] += _d(r.outpatient_visits)
        b["discharges"] += _d(r.discharges)
        b["surgeries"] += _d(r.surgeries)
        if r.is_suspect:
            b["suspect_rows"] += Decimal("1")
        b["row_count"] += 1
        b["dates"].add(r.record_date)
    return b


def _aggregate_monthly_ops(
    db: Session,
    department_id: Optional[int] = None,
) -> Tuple[Dict[str, Dict[str, Any]], List[DailyOperationalRecord]]:
    q = db.query(DailyOperationalRecord)
    if department_id is not None:
        q = q.filter(DailyOperationalRecord.department_id == department_id)
    rows = q.all()

    by_month: Dict[str, List[DailyOperationalRecord]] = defaultdict(list)
    for r in rows:
        by_month[r.record_date.strftime("%Y-%m")].append(r)

    monthly: Dict[str, Dict[str, Any]] = {}
    for ym in sorted(by_month.keys()):
        agg = _aggregate_rows(by_month[ym])
        y, m = int(ym[:4]), int(ym[5:7])
        total_days = calendar.monthrange(y, m)[1]
        min_d: date = min(agg["dates"])
        max_d: date = max(agg["dates"])
        covered_days = len(agg["dates"])
        agg["coverage_start"] = min_d.isoformat()
        agg["coverage_end"] = max_d.isoformat()
        agg["covered_days"] = covered_days
        agg["month_total_days"] = total_days
        agg["is_partial_month"] = covered_days < total_days or min_d.day != 1 or max_d.day != total_days
        monthly[ym] = agg
    return monthly, rows


def _build_comparable_previous(
    all_rows: List[DailyOperationalRecord],
    target_month: str,
    cur_bucket: Dict[str, Any],
    monthly: Dict[str, Dict[str, Any]],
) -> Tuple[Optional[Dict[str, Any]], Optional[str], str]:
    """Build a fair comparable previous period (full-month vs full-month, or MTD vs prev-month MTD)."""
    y, m = int(target_month[:4]), int(target_month[5:7])
    prev_y, prev_m = (y - 1, 12) if m == 1 else (y, m - 1)
    prev_ym = f"{prev_y:04d}-{prev_m:02d}"
    if prev_ym not in monthly:
        return None, None, "not_comparable"

    if not cur_bucket["is_partial_month"]:
        prev_full = monthly[prev_ym]
        if prev_full["is_partial_month"]:
            return None, None, "not_comparable"
        return prev_full, prev_ym, "full_month_mom"

    # Partial month -> MTD same-day range against previous month
    cur_start = date.fromisoformat(cur_bucket["coverage_start"])
    cur_end = date.fromisoformat(cur_bucket["coverage_end"])
    prev_max_day = calendar.monthrange(prev_y, prev_m)[1]
    prev_start = date(prev_y, prev_m, min(cur_start.day, prev_max_day))
    prev_end = date(prev_y, prev_m, min(cur_end.day, prev_max_day))

    prev_mtd_rows = [
        r for r in all_rows if prev_start <= r.record_date <= prev_end
    ]
    if not prev_mtd_rows:
        return None, None, "not_comparable"

    prev_agg = _aggregate_rows(prev_mtd_rows)
    prev_agg["coverage_start"] = prev_start.isoformat()
    prev_agg["coverage_end"] = prev_end.isoformat()
    prev_agg["covered_days"] = len(prev_agg["dates"])
    prev_agg["is_partial_month"] = True
    return prev_agg, f"{prev_start.isoformat()}..{prev_end.isoformat()}", "mtd_same_period"


def _build_scope(
    depts: Dict[int, Department],
    department_id: Optional[int],
) -> Tuple[DepartmentScopeType, List[int], List[str]]:
    if department_id is not None:
        d = depts.get(department_id)
        if d is None:
            return DepartmentScopeType.UNKNOWN, [], []
        return DepartmentScopeType.SINGLE_DEPARTMENT, [d.id], [d.name]
    all_ids = sorted(depts.keys())
    all_names = [depts[i].name for i in all_ids]
    return DepartmentScopeType.ALL_HOSPITAL, all_ids, all_names


def generate_unified_analyses(
    db: Session,
    department_id: Optional[int] = None,
    month: Optional[str] = None,
) -> Tuple[List[AnalysisResult], Dict[str, EvidenceRecord]]:
    """Generate deterministic Stage D AnalysisResult + EvidenceRecord objects with fair MTD/full-month windows."""
    depts = _dept_map(db)
    scope_type, dept_ids, dept_names = _build_scope(depts, department_id)
    monthly, all_rows = _aggregate_monthly_ops(db, department_id=department_id)
    months = sorted(monthly.keys())
    if not months:
        return [], {}

    target_month = month if (month and month in monthly) else months[-1]
    cur = monthly[target_month]
    prev, comp_period_label, comparison_basis = _build_comparable_previous(
        all_rows=all_rows,
        target_month=target_month,
        cur_bucket=cur,
        monthly=monthly,
    )

    cur_period_label = (
        f"{cur['coverage_start']}..{cur['coverage_end']}"
        if cur["is_partial_month"]
        else target_month
    )
    basis_cn = {
        "full_month_mom": "完整自然月环比",
        "mtd_same_period": "月内同期(MTD)对比",
        "not_comparable": "不可比窗口（不计算环比）",
    }[comparison_basis]

    scope_tag = f"dept_{department_id}" if department_id is not None else "all_hospital"
    results: List[AnalysisResult] = []
    evidences: Dict[str, EvidenceRecord] = {}

    # Rule D1-1: Medical revenue comparable change
    rev_cur = _q2(cur["revenue"])
    rev_prev = _q2(prev["revenue"]) if prev is not None else None
    rev_delta = _q2(rev_cur - rev_prev) if rev_prev is not None else None
    rev_ratio = (
        _q4(rev_delta / rev_prev)
        if (rev_delta is not None and rev_prev is not None and rev_prev > 0)
        else None
    )
    ev_rev_id = f"ev:rev:{scope_tag}:{target_month}"
    evidences[ev_rev_id] = EvidenceRecord(
        evidence_id=ev_rev_id,
        evidence_type=EvidenceSourceType.INTERNAL_METRIC,
        source_module="analysis_core",
        source_record_ref=f"daily_operational_records:{scope_tag}:{cur_period_label}",
        metric_id="hosp_medical_revenue",
        observed_value=rev_cur,
        reference_value=rev_prev,
        delta_value=rev_delta,
        delta_ratio=rev_ratio,
        unit="yuan",
        period=cur_period_label,
        comparison_period=comp_period_label,
        department_scope=scope_type,
        department_ids=dept_ids,
        dimensions={
            "rule": "mom_threshold_15pct",
            "comparison_basis": comparison_basis,
            "is_partial_month": cur["is_partial_month"],
            "covered_days": cur["covered_days"],
            "month_total_days": cur["month_total_days"],
            "row_count": cur["row_count"],
        },
        calculation_method=f"SUM(medical_revenue) {basis_cn}",
        calculation_version="analysis_d1_v1.1",
        data_quality_status=(
            DataQualityStatus.NOT_COMPARABLE
            if comparison_basis == "not_comparable"
            else (DataQualityStatus.PARTIAL if (cur["is_partial_month"] or cur["suspect_rows"] > 0) else DataQualityStatus.COMPLETE)
        ),
        confidence=(
            ConfidenceLevel.LOW
            if (cur["is_partial_month"] or prev is None)
            else ConfidenceLevel.HIGH
        ),
        limitations=f"DEMO_ONLY 演示数据；口径={basis_cn}（当期覆盖 {cur['coverage_start']}~{cur['coverage_end']}，共 {cur['covered_days']}/{cur['month_total_days']} 天）。",
        demo_only=True,
    )
    is_rev_anom = (
        comparison_basis != "not_comparable"
        and rev_ratio is not None
        and abs(rev_ratio) >= Decimal("0.15")
    )
    results.append(
        AnalysisResult(
            analysis_id=f"ana:rev_mom:{scope_tag}:{target_month}",
            analysis_type="revenue_mom_change",
            title=f"{target_month} 医疗收入{basis_cn}{'显著波动' if is_rev_anom else '监测'}",
            summary=(
                f"{cur_period_label} 医疗收入 ¥{rev_cur:,.2f}"
                + (
                    f"，较 {comp_period_label}（{basis_cn}）变动 {rev_ratio * 100:+.2f}%"
                    if rev_ratio is not None
                    else "（无同口径可比上期，不计算环比）"
                )
            ),
            metric_ids=["hosp_medical_revenue"],
            analysis_period=cur_period_label,
            comparison_period=comp_period_label,
            department_scope=scope_type,
            department_ids=dept_ids,
            department_names=dept_names,
            dimensions={
                "threshold_pct": "15%",
                "triggered": is_rev_anom,
                "comparison_basis": comparison_basis,
                "is_partial_month": cur["is_partial_month"],
                "covered_days": cur["covered_days"],
            },
            result_status=(
                AnalysisResultStatus.NOT_COMPARABLE
                if comparison_basis == "not_comparable"
                else (AnalysisResultStatus.PARTIAL if cur["is_partial_month"] else AnalysisResultStatus.AVAILABLE)
            ),
            findings=[
                AnalysisFinding(
                    finding_level=FindingLevel.FACT,
                    statement=(
                        f"当期（{cur_period_label}）医疗收入 ¥{rev_cur:,.2f}"
                        + (f"，按{basis_cn}较 {comp_period_label} 变动 {rev_ratio * 100:+.2f}%。" if rev_ratio is not None else "，缺少可比上期窗口。")
                    ),
                    evidence_refs=[ev_rev_id],
                    limitations="不完整月份仅执行 MTD 同日窗口比较，禁止与上月整月直接环比。",
                )
            ],
            evidence_refs=[ev_rev_id],
            limitations=[
                "DEMO_ONLY 模拟数据，不可用于真实财务核算。",
                f"当前对比口径：{basis_cn}。",
            ],
            data_quality_status=(
                DataQualityStatus.PARTIAL if (cur["is_partial_month"] or cur["suspect_rows"] > 0) else DataQualityStatus.COMPLETE
            ),
            calculation_version="analysis_d1_v1.1",
            demo_only=True,
        )
    )

    # Rule D1-2: Operating balance & expense structure
    bal_cur = _q2(cur["revenue"] - cur["expense"])
    bal_prev = _q2(prev["revenue"] - prev["expense"]) if prev is not None else None
    bal_delta = _q2(bal_cur - bal_prev) if bal_prev is not None else None
    cons_ratio = _q4(cur["consumables"] / cur["expense"]) if cur["expense"] > 0 else None
    ev_bal_id = f"ev:bal:{scope_tag}:{target_month}"
    evidences[ev_bal_id] = EvidenceRecord(
        evidence_id=ev_bal_id,
        evidence_type=EvidenceSourceType.INTERNAL_METRIC,
        source_module="analysis_core",
        source_record_ref=f"daily_operational_records:{scope_tag}:{cur_period_label}",
        metric_id="hosp_operating_balance",
        observed_value=bal_cur,
        reference_value=bal_prev,
        delta_value=bal_delta,
        delta_ratio=cons_ratio,
        unit="yuan",
        period=cur_period_label,
        comparison_period=comp_period_label,
        department_scope=scope_type,
        department_ids=dept_ids,
        dimensions={
            "consumables_ratio": str(cons_ratio) if cons_ratio is not None else None,
            "comparison_basis": comparison_basis,
            "is_partial_month": cur["is_partial_month"],
        },
        calculation_method=f"SUM(medical_revenue) - SUM(medical_expense) ({basis_cn})",
        calculation_version="analysis_d1_v1.1",
        data_quality_status=DataQualityStatus.PARTIAL if cur["is_partial_month"] else DataQualityStatus.COMPLETE,
        confidence=ConfidenceLevel.LOW if cur["is_partial_month"] else ConfidenceLevel.MEDIUM,
        limitations="DEMO_ONLY 演示数据；未含间接行政成本分摊。",
        demo_only=True,
    )
    high_cons = cons_ratio is not None and cons_ratio > Decimal("0.25")
    results.append(
        AnalysisResult(
            analysis_id=f"ana:balance_struct:{scope_tag}:{target_month}",
            analysis_type="expense_structure_anomaly",
            title=f"{target_month} 业务结余与耗材结构{'预警' if high_cons else '监测'}",
            summary=(
                f"{cur_period_label} 医疗业务结余 ¥{bal_cur:,.2f}"
                + (f"，耗材占医疗费用比 {cons_ratio * 100:.2f}%" if cons_ratio is not None else "")
            ),
            metric_ids=["hosp_operating_balance"],
            analysis_period=cur_period_label,
            comparison_period=comp_period_label,
            department_scope=scope_type,
            department_ids=dept_ids,
            department_names=dept_names,
            dimensions={"consumables_threshold": "25%", "triggered": high_cons, "comparison_basis": comparison_basis},
            result_status=AnalysisResultStatus.PARTIAL if cur["is_partial_month"] else AnalysisResultStatus.AVAILABLE,
            findings=[
                AnalysisFinding(
                    finding_level=FindingLevel.FACT,
                    statement=f"当期（{cur_period_label}）业务结余 ¥{bal_cur:,.2f}，耗材费用 ¥{_q2(cur['consumables']):,.2f}。",
                    evidence_refs=[ev_bal_id],
                    limitations="不同科室手术与耗材结构天然存在差异，跨科不可直接排名。",
                )
            ],
            evidence_refs=[ev_bal_id],
            limitations=["DEMO_ONLY 演示数据；耗材占比阈值 25% 为示范阈值。"],
            data_quality_status=DataQualityStatus.PARTIAL if cur["is_partial_month"] else DataQualityStatus.COMPLETE,
            calculation_version="analysis_d1_v1.1",
            demo_only=True,
        )
    )

    # Rule D1-3: Volume vs Revenue divergence
    visits_cur = cur["outpatient_visits"]
    visits_prev = prev["outpatient_visits"] if prev is not None else None
    visits_delta = (visits_cur - visits_prev) if visits_prev is not None else None
    visits_ratio = (
        _q4(visits_delta / visits_prev)
        if (visits_delta is not None and visits_prev is not None and visits_prev > 0)
        else None
    )
    diverged = (
        comparison_basis != "not_comparable"
        and rev_ratio is not None
        and visits_ratio is not None
        and ((rev_ratio > Decimal("0.05") and visits_ratio < Decimal("-0.05")) or (rev_ratio < Decimal("-0.05") and visits_ratio > Decimal("0.05")))
    )
    ev_vis_id = f"ev:visits:{scope_tag}:{target_month}"
    evidences[ev_vis_id] = EvidenceRecord(
        evidence_id=ev_vis_id,
        evidence_type=EvidenceSourceType.INTERNAL_METRIC,
        source_module="analysis_core",
        source_record_ref=f"daily_operational_records:{scope_tag}:{cur_period_label}",
        metric_id="hosp_outpatient_visits",
        observed_value=visits_cur,
        reference_value=visits_prev,
        delta_value=visits_delta,
        delta_ratio=visits_ratio,
        unit="visits",
        period=cur_period_label,
        comparison_period=comp_period_label,
        department_scope=scope_type,
        department_ids=dept_ids,
        dimensions={"diverged_with_revenue": diverged, "comparison_basis": comparison_basis},
        calculation_method=f"SUM(outpatient_visits) vs revenue {basis_cn}",
        calculation_version="analysis_d1_v1.1",
        data_quality_status=DataQualityStatus.PARTIAL if cur["is_partial_month"] else DataQualityStatus.COMPLETE,
        confidence=ConfidenceLevel.LOW if (cur["is_partial_month"] or prev is None) else ConfidenceLevel.MEDIUM,
        limitations="DEMO_ONLY 演示数据；需区分门诊与住院结构变化。",
        demo_only=True,
    )
    results.append(
        AnalysisResult(
            analysis_id=f"ana:vol_rev_div:{scope_tag}:{target_month}",
            analysis_type="volume_revenue_divergence",
            title=f"{target_month} 门急诊量与收入{'背离提示' if diverged else '协同监测'}",
            summary=(
                f"{cur_period_label} 门急诊 {int(visits_cur):,} 人次"
                + (f"（{basis_cn} {visits_ratio * 100:+.2f}%）" if visits_ratio is not None else "")
                + ("，与收入变动方向背离" if diverged else "，与收入变动方向基本一致")
            ),
            metric_ids=["hosp_outpatient_visits", "hosp_medical_revenue"],
            analysis_period=cur_period_label,
            comparison_period=comp_period_label,
            department_scope=scope_type,
            department_ids=dept_ids,
            department_names=dept_names,
            dimensions={"diverged": diverged, "comparison_basis": comparison_basis},
            result_status=AnalysisResultStatus.PARTIAL if cur["is_partial_month"] else AnalysisResultStatus.AVAILABLE,
            findings=[
                AnalysisFinding(
                    finding_level=FindingLevel.STATISTICAL_ASSOCIATION if diverged else FindingLevel.FACT,
                    statement="按可比窗口对比门急诊人次与医疗收入变动方向，用于识别次均费用或病种结构变化。",
                    evidence_refs=[ev_vis_id, ev_rev_id],
                    limitations="未排除住院业务占比变化的影响。",
                )
            ],
            evidence_refs=[ev_vis_id, ev_rev_id],
            limitations=["DEMO_ONLY 演示数据；方向背离仅作复核提示。"],
            data_quality_status=DataQualityStatus.PARTIAL if cur["is_partial_month"] else DataQualityStatus.COMPLETE,
            calculation_version="analysis_d1_v1.1",
            demo_only=True,
        )
    )

    # Rule D1-4: Data quality check
    unresolved_dq = (
        db.query(func.count(DataQualityRecord.id))
        .filter(DataQualityRecord.is_resolved == False)  # noqa: E712
        .scalar()
        or 0
    )
    ev_dq_id = f"ev:dq:{scope_tag}:{target_month}"
    evidences[ev_dq_id] = EvidenceRecord(
        evidence_id=ev_dq_id,
        evidence_type=EvidenceSourceType.DATA_QUALITY,
        source_module="data_quality",
        source_record_ref=f"data_quality_records:unresolved:{target_month}",
        metric_id="hosp_discharges",
        observed_value=cur["discharges"],
        reference_value=None,
        delta_value=None,
        delta_ratio=None,
        unit="cases",
        period=cur_period_label,
        department_scope=scope_type,
        department_ids=dept_ids,
        dimensions={"unresolved_dq_issues": int(unresolved_dq), "suspect_rows": int(cur["suspect_rows"])},
        calculation_method="COUNT(unresolved data_quality_records) + suspect daily_operational_records",
        calculation_version="analysis_d1_v1.1",
        data_quality_status=DataQualityStatus.PARTIAL if (unresolved_dq > 0 or cur["suspect_rows"] > 0) else DataQualityStatus.COMPLETE,
        confidence=ConfidenceLevel.HIGH,
        limitations="仅覆盖已入库质控规则。",
        demo_only=True,
    )
    if unresolved_dq > 0 or cur["suspect_rows"] > 0:
        results.append(
            AnalysisResult(
                analysis_id=f"ana:dq_alert:{scope_tag}:{target_month}",
                analysis_type="data_quality_anomaly",
                title=f"{target_month} 数据质量待核验提醒",
                summary=f"检测到 {int(unresolved_dq)} 条未闭环质控记录、{int(cur['suspect_rows'])} 条可疑运营明细。",
                metric_ids=["hosp_discharges"],
                analysis_period=cur_period_label,
                department_scope=scope_type,
                department_ids=dept_ids,
                department_names=dept_names,
                dimensions={"unresolved_dq_issues": int(unresolved_dq), "suspect_rows": int(cur["suspect_rows"])},
                result_status=AnalysisResultStatus.PARTIAL,
                findings=[
                    AnalysisFinding(
                        finding_level=FindingLevel.FACT,
                        statement=f"存在 {int(unresolved_dq)} 条未处理质控异常，相关经营结论置信度应降级参考。",
                        evidence_refs=[ev_dq_id],
                    )
                ],
                evidence_refs=[ev_dq_id],
                limitations=["DEMO_ONLY 模拟质控数据。"],
                data_quality_status=DataQualityStatus.PARTIAL,
                calculation_version="analysis_d1_v1.1",
                demo_only=True,
            )
        )

    return results, evidences


def build_cockpit_summary(
    db: Session,
    department_id: Optional[int] = None,
    month: Optional[str] = None,
) -> Dict[str, Any]:
    """Stage B: Upgraded Hospital Business Cockpit payload with explicit MTD coverage metadata."""
    depts = _dept_map(db)
    scope_type, dept_ids, dept_names = _build_scope(depts, department_id)
    monthly, all_rows = _aggregate_monthly_ops(db, department_id=department_id)
    months = sorted(monthly.keys())
    target_month = month if (month and month in monthly) else (months[-1] if months else None)

    analyses, evidences = generate_unified_analyses(db, department_id=department_id, month=target_month)

    trends = [
        {
            "month": ym,
            "coverage_start": vals["coverage_start"],
            "coverage_end": vals["coverage_end"],
            "is_partial_month": vals["is_partial_month"],
            "covered_days": vals["covered_days"],
            "month_total_days": vals["month_total_days"],
            "medical_revenue": str(_q2(vals["revenue"])),
            "medical_expense": str(_q2(vals["expense"])),
            "operating_balance": str(_q2(vals["revenue"] - vals["expense"])),
            "consumables_expense": str(_q2(vals["consumables"])),
            "outpatient_visits": int(vals["outpatient_visits"]),
            "discharges": int(vals["discharges"]),
        }
        for ym, vals in monthly.items()
    ]

    cur = monthly.get(target_month) if target_month else None
    _, comp_period_label, comparison_basis = (
        _build_comparable_previous(all_rows, target_month, cur, monthly)
        if (target_month and cur)
        else (None, None, "not_comparable")
    )

    kpis = []
    if cur:
        dq_kpi = "partial" if (cur["is_partial_month"] or cur["suspect_rows"] > 0) else "complete"
        kpis = [
            {
                "metric_id": "hosp_medical_revenue",
                "metric_name": DEFAULT_METRIC_REGISTRY.get("hosp_medical_revenue").metric_name,
                "value": str(_q2(cur["revenue"])),
                "unit": "yuan",
                "period": f"{cur['coverage_start']}..{cur['coverage_end']}" if cur["is_partial_month"] else target_month,
                "comparison_period": comp_period_label,
                "comparison_basis": comparison_basis,
                "is_partial_month": cur["is_partial_month"],
                "data_quality_status": dq_kpi,
            },
            {
                "metric_id": "hosp_operating_balance",
                "metric_name": DEFAULT_METRIC_REGISTRY.get("hosp_operating_balance").metric_name,
                "value": str(_q2(cur["revenue"] - cur["expense"])),
                "unit": "yuan",
                "period": f"{cur['coverage_start']}..{cur['coverage_end']}" if cur["is_partial_month"] else target_month,
                "comparison_period": comp_period_label,
                "comparison_basis": comparison_basis,
                "is_partial_month": cur["is_partial_month"],
                "data_quality_status": dq_kpi,
            },
            {
                "metric_id": "hosp_outpatient_visits",
                "metric_name": DEFAULT_METRIC_REGISTRY.get("hosp_outpatient_visits").metric_name,
                "value": str(int(cur["outpatient_visits"])),
                "unit": "visits",
                "period": f"{cur['coverage_start']}..{cur['coverage_end']}" if cur["is_partial_month"] else target_month,
                "comparison_period": comp_period_label,
                "comparison_basis": comparison_basis,
                "is_partial_month": cur["is_partial_month"],
                "data_quality_status": dq_kpi,
            },
            {
                "metric_id": "hosp_discharges",
                "metric_name": DEFAULT_METRIC_REGISTRY.get("hosp_discharges").metric_name,
                "value": str(int(cur["discharges"])),
                "unit": "cases",
                "period": f"{cur['coverage_start']}..{cur['coverage_end']}" if cur["is_partial_month"] else target_month,
                "comparison_period": comp_period_label,
                "comparison_basis": comparison_basis,
                "is_partial_month": cur["is_partial_month"],
                "data_quality_status": dq_kpi,
            },
        ]

    dept_overview = []
    target_depts = [depts[department_id]] if (department_id and department_id in depts) else list(depts.values())
    for d in target_depts:
        d_monthly, _ = _aggregate_monthly_ops(db, department_id=d.id)
        d_cur = d_monthly.get(target_month) if target_month else None
        if not d_cur:
            continue
        dept_overview.append(
            {
                "department_id": d.id,
                "department_name": d.name,
                "category": d.category,
                "has_drg": d.has_drg,
                "medical_revenue": str(_q2(d_cur["revenue"])),
                "operating_balance": str(_q2(d_cur["revenue"] - d_cur["expense"])),
                "outpatient_visits": int(d_cur["outpatient_visits"]),
                "discharges": int(d_cur["discharges"]),
                "comparability_note": "不同学科病种与手术结构差异显著，仅作当期结构观察，不作跨科绩效排名。",
            }
        )

    drg_q = db.query(DrgCase)
    if department_id is not None:
        drg_q = drg_q.filter(DrgCase.department_id == department_id)
    drg_count = drg_q.count()
    drg_profit = drg_q.with_entities(func.coalesce(func.sum(DrgCase.profit_loss), 0.0)).scalar() or 0.0

    unresolved_dq = (
        db.query(func.count(DataQualityRecord.id))
        .filter(DataQualityRecord.is_resolved == False)  # noqa: E712
        .scalar()
        or 0
    )

    return {
        "demo_only": True,
        "period": target_month,
        "coverage_start": cur["coverage_start"] if cur else None,
        "coverage_end": cur["coverage_end"] if cur else None,
        "is_partial_month": cur["is_partial_month"] if cur else False,
        "comparison_period": comp_period_label,
        "comparison_basis": comparison_basis,
        "available_months": months,
        "department_scope": scope_type.value,
        "department_ids": dept_ids,
        "department_names": dept_names,
        "kpis": kpis,
        "trends": trends,
        "structure": {
            "medical_revenue": str(_q2(cur["revenue"])) if cur else None,
            "medical_expense": str(_q2(cur["expense"])) if cur else None,
            "consumables_expense": str(_q2(cur["consumables"])) if cur else None,
            "non_consumables_expense": str(_q2(cur["expense"] - cur["consumables"])) if cur else None,
        },
        "department_overview": dept_overview,
        "key_findings": [a.model_dump(mode="json") for a in analyses[:4]],
        "data_quality": {
            "status": "partial" if (unresolved_dq > 0 or (cur and cur["is_partial_month"])) else "complete",
            "unresolved_issues": int(unresolved_dq),
            "confidence_note": (
                f"当前月份为不完整月（覆盖 {cur['coverage_start']}~{cur['coverage_end']}），已自动切换为 MTD 同期对照口径。"
                if (cur and cur["is_partial_month"])
                else "DEMO_ONLY 模拟经营数据，所有结论均附带证据链与适用限制。"
            ),
        },
        "drg_summary": {
            "case_count": drg_count,
            "total_profit_loss": str(_q2(_d(drg_profit))),
            "entry_route": "/drg-intelligence",
        },
        "evidence_count": len(evidences),
    }


def get_analysis_detail_with_scope_check(
    db: Session,
    analysis_id: str,
    scoped_dept_id: Optional[int],
    month: Optional[str] = None,
) -> Dict[str, Any]:
    """Fetch a single AnalysisResult + its EvidenceRecords + grounded AI explanation with IDOR protection."""
    if scoped_dept_id is not None:
        if ":all_hospital:" in analysis_id:
            raise HTTPException(status_code=403, detail="无权访问全院级分析结果")
        if ":dept_" in analysis_id and f":dept_{scoped_dept_id}:" not in analysis_id:
            raise HTTPException(status_code=403, detail="无权跨科室访问其他科室的分析结果")

    analyses, evidences = generate_unified_analyses(db, department_id=scoped_dept_id, month=month)
    for item in analyses:
        if item.analysis_id == analysis_id:
            linked_ev = [evidences[eid].model_dump(mode="json") for eid in item.evidence_refs if eid in evidences]
            return {
                "analysis": item.model_dump(mode="json"),
                "evidences": linked_ev,
                "ai_explanation": {
                    "mode": "grounded_template_demo",
                    "summary": f"基于已核验数据（{item.analysis_period}），{item.summary}。请结合关联证据与临床/运营实际情况人工复核。",
                    "disclaimer": "智能解释仅基于已验证证据生成摘要，不自行计算未入库指标，不构成因果结论或管理指令。",
                },
            }
    raise HTTPException(status_code=404, detail=f"未找到分析结果: {analysis_id}")
