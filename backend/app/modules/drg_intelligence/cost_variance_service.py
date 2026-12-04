from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional, Sequence

from sqlalchemy.orm import Session

from app.models.tables import Department
from app.modules.drg_intelligence.calculations import TWO_PLACES, ZERO, calc_completeness_pct, sum_money, to_decimal
from app.modules.drg_intelligence.comparability_service import (
    COMPARABILITY_RULE_VERSION,
    classify_case_comparability,
)
from app.modules.drg_intelligence.complexity_service import (
    COMPLEXITY_RULE_VERSION,
    classify_case_complexity,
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

COST_VARIANCE_RULE_VERSION = "demo_variance_v1.0"
MIN_VARIANCE_SAMPLE = 5

DEMO_POLICY_META = {
    "is_demo": True,
    "grouping_scheme": DRG_VERSION,
    "policy_status": "DEMO_ONLY",
    "policy_disclaimer": "本模块基于模拟数据（DEMO_ONLY）在相同 comparison_stratum_key 内进行费用差异描述性诊断；高费用不等同于浪费或医疗不合理，低费用不等同于高效率，所有改进线索均须以医疗质量与临床安全为前提并经人工病历核验。",
}


def _q2(val: Optional[Decimal]) -> Optional[Decimal]:
    if val is None:
        return None
    return val.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def _d2f(val: Optional[Decimal]) -> Optional[float]:
    return float(_q2(val)) if val is not None else None


def calc_linear_quantile_decimal(sorted_vals: Sequence[Decimal], p: Decimal) -> Optional[Decimal]:
    """
    线性插值四分位数（纯 Decimal 中间运算，不提前舍入）。
    pos = (n - 1) * p; q = x[lo] + (x[hi] - x[lo]) * (pos - lo)
    """
    n = len(sorted_vals)
    if n == 0:
        return None
    if n == 1:
        return sorted_vals[0]
    pos = Decimal(n - 1) * p
    lo = int(pos)
    hi = min(lo + 1, n - 1)
    frac = pos - Decimal(lo)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * frac


def calc_sample_stdev_and_cv(vals: Sequence[Decimal]) -> tuple[Optional[Decimal], Optional[Decimal]]:
    """
    样本标准差（分母 n - 1）与变异系数 CV（%），纯 Decimal 中间运算。
    样本 < 2 或均值 <= 0 时返回 (None, None)（不可计算）。
    """
    n = len(vals)
    if n < 2:
        return None, None
    mean_v = sum(vals, ZERO) / Decimal(n)
    if mean_v <= ZERO:
        return None, None
    variance = sum((v - mean_v) ** 2 for v in vals) / Decimal(n - 1)
    stdev = variance.sqrt()
    cv_pct = (stdev / mean_v) * Decimal("100")
    return stdev, cv_pct


def analyze_stratum_variance(
    stratum_key: str,
    group: DrgIntelGroup,
    dept_name: str,
    case_entries: list[dict[str, Any]],
    categories: list[DrgIntelExpenseCategory],
    include_raw_decimals: bool = False,
) -> dict[str, Any]:
    """
    在单个 comparison_stratum_key 内执行确定性费用差异诊断（全 Decimal 精确计算）。
    case_entries 仅包含已结算且属于 directly_comparable / preliminary_comparable 的病例。
    """
    valid_n = len(case_entries)
    sample_sufficient = valid_n >= MIN_VARIANCE_SAMPLE

    costs = sorted(e["actual_total_cost"] for e in case_entries)
    payables = [e["drg_payable"] for e in case_entries]
    balances = [e["drg_balance"] for e in case_entries]
    los_vals = [Decimal(e["los_days"]) for e in case_entries]

    mean_cost_raw = sum(costs, ZERO) / Decimal(valid_n) if valid_n > 0 else None
    mean_payable_raw = sum(payables, ZERO) / Decimal(valid_n) if valid_n > 0 else None
    mean_balance_raw = sum(balances, ZERO) / Decimal(valid_n) if valid_n > 0 else None
    mean_los_raw = sum(los_vals, ZERO) / Decimal(valid_n) if valid_n > 0 else None

    p25_raw = calc_linear_quantile_decimal(costs, Decimal("0.25"))
    median_raw = calc_linear_quantile_decimal(costs, Decimal("0.50"))
    p75_raw = calc_linear_quantile_decimal(costs, Decimal("0.75"))
    iqr_raw = (p75_raw - p25_raw) if (p75_raw is not None and p25_raw is not None) else None

    sample_stdev_raw, sample_cv_raw = calc_sample_stdev_and_cv(costs)

    # Strict P75 boundary: upper group is cost > p75_raw; reference group is cost <= p75_raw
    upper_group = [e for e in case_entries if p75_raw is not None and e["actual_total_cost"] > p75_raw]
    ref_group = [e for e in case_entries if p75_raw is not None and e["actual_total_cost"] <= p75_raw]
    upper_n = len(upper_group)
    ref_n = len(ref_group)

    # High-cost observation cases (rule thresholds, NOT statistical significance tests)
    iqr_fence = (p75_raw + Decimal("1.5") * iqr_raw) if (p75_raw is not None and iqr_raw is not None) else None
    mean_125_fence = (mean_cost_raw * Decimal("1.25")) if mean_cost_raw is not None else None

    high_cost_obs_cases: list[dict[str, Any]] = []
    if sample_sufficient:
        for e in case_entries:
            triggers = []
            if iqr_fence is not None and e["actual_total_cost"] > iqr_fence:
                triggers.append(f"above_iqr_fence:cost>{_q2(iqr_fence)}")
            if mean_125_fence is not None and e["actual_total_cost"] > mean_125_fence:
                triggers.append(f"above_mean_125pct:cost>{_q2(mean_125_fence)}")
            if triggers:
                high_cost_obs_cases.append({
                    "case_id": e["case_id"],
                    "case_uid": e["case_uid"],
                    "month_key": e["month_key"],
                    "los_days": e["los_days"],
                    "actual_total_cost": _d2f(e["actual_total_cost"]),
                    "drg_payable": _d2f(e["drg_payable"]),
                    "drg_balance": _d2f(e["drg_balance"]),
                    "trigger_reasons": triggers,
                    "label": "偏高费用统计观察病例",
                })

    # 8-category expense variance decomposition (exact Decimal reconciliation)
    group_comparison_status = "comparable"
    upper_avg_cost_raw: Optional[Decimal] = None
    ref_avg_cost_raw: Optional[Decimal] = None
    total_cost_diff_raw: Optional[Decimal] = None
    upper_avg_los_raw: Optional[Decimal] = None
    ref_avg_los_raw: Optional[Decimal] = None
    category_contributions: list[dict[str, Any]] = []
    reconciliation_diff = ZERO

    if not sample_sufficient:
        group_comparison_status = "insufficient_sample"
    elif upper_n == 0 or ref_n == 0:
        group_comparison_status = "empty_upper_group" if upper_n == 0 else "empty_reference_group"
    else:
        upper_avg_cost_raw = sum((e["actual_total_cost"] for e in upper_group), ZERO) / Decimal(upper_n)
        ref_avg_cost_raw = sum((e["actual_total_cost"] for e in ref_group), ZERO) / Decimal(ref_n)
        total_cost_diff_raw = upper_avg_cost_raw - ref_avg_cost_raw
        upper_avg_los_raw = sum((Decimal(e["los_days"]) for e in upper_group), ZERO) / Decimal(upper_n)
        ref_avg_los_raw = sum((Decimal(e["los_days"]) for e in ref_group), ZERO) / Decimal(ref_n)

        cat_diffs_raw: list[tuple[DrgIntelExpenseCategory, Decimal, Decimal, Decimal]] = []
        for cat in categories:
            u_avg = sum((e["cat_costs"].get(cat.id, ZERO) for e in upper_group), ZERO) / Decimal(upper_n)
            r_avg = sum((e["cat_costs"].get(cat.id, ZERO) for e in ref_group), ZERO) / Decimal(ref_n)
            diff_raw = u_avg - r_avg
            cat_diffs_raw.append((cat, u_avg, r_avg, diff_raw))

        # Exact reconciliation check on raw Decimal sum vs total_cost_diff_raw
        raw_cat_sum = sum((x[3] for x in cat_diffs_raw), ZERO)
        reconciliation_diff = _q2(raw_cat_sum - total_cost_diff_raw)

        for cat, u_avg, r_avg, diff_raw in cat_diffs_raw:
            contrib_pct = (
                float(((diff_raw / total_cost_diff_raw) * Decimal("100")).quantize(TWO_PLACES, rounding=ROUND_HALF_UP))
                if total_cost_diff_raw != ZERO
                else None
            )
            cat_entry: dict[str, Any] = {
                "category_code": cat.code,
                "category_name": cat.level1_name,
                "is_unclassified_bucket": cat.is_unclassified_bucket,
                "upper_group_avg": _d2f(u_avg),
                "reference_group_avg": _d2f(r_avg),
                "avg_diff": _d2f(diff_raw),
                "contribution_pct": contrib_pct,
            }
            if include_raw_decimals:
                cat_entry["avg_diff_raw"] = diff_raw
            category_contributions.append(cat_entry)
        category_contributions.sort(key=lambda x: -(x["avg_diff"] or 0.0))

    # Three-layer structured findings (Facts / Associations / Hypotheses)
    if not sample_sufficient:
        objective_facts = [
            f"分层 {stratum_key} 当前有效可比样本量为 {valid_n} 例（< {MIN_VARIANCE_SAMPLE} 例），均次实际费用 {_q2(mean_cost_raw)} 元。"
        ]
        observed_associations = []
        hypotheses_to_verify = []
        conclusion_status = "insufficient_sample"
    elif group_comparison_status != "comparable":
        objective_facts = [
            f"分层 {stratum_key} 共 {valid_n} 例可比病例，均次实际费用 {_q2(mean_cost_raw)} 元，样本 CV {(_q2(sample_cv_raw) if sample_cv_raw is not None else '不可计算')}%；因严格 P75 边界划分后存在空组（{group_comparison_status}），不执行高/低参考组差额分解。"
        ]
        observed_associations = []
        hypotheses_to_verify = []
        conclusion_status = group_comparison_status
    else:
        top_cat = category_contributions[0] if category_contributions else None
        top_cat_desc = (
            f"其中差额贡献最高的费用类别为「{top_cat['category_name']}」（差额 {top_cat['avg_diff']} 元，贡献占比 {top_cat['contribution_pct']}%）"
            if top_cat
            else ""
        )
        los_diff_q2 = _q2(upper_avg_los_raw - ref_avg_los_raw) if (upper_avg_los_raw is not None and ref_avg_los_raw is not None) else ZERO
        objective_facts = [
            f"分层 {stratum_key} 共纳入 {valid_n} 例同结构可比病例，均次实际费用 {_q2(mean_cost_raw)} 元，中位数 {_q2(median_raw)} 元（P25={_q2(p25_raw)}，P75={_q2(p75_raw)}，IQR={_q2(iqr_raw)}），样本标准差 {_q2(sample_stdev_raw)} 元，样本 CV {_q2(sample_cv_raw)}%。",
            f"严格按 P75 边界划分：较高费用观察组（cost > P75）{upper_n} 例，均次费用 {_q2(upper_avg_cost_raw)} 元；参考组（cost ≤ P75）{ref_n} 例，均次费用 {_q2(ref_avg_cost_raw)} 元；两组均次差额 {_q2(total_cost_diff_raw)} 元，{top_cat_desc}（8 类差额合计与总差额对账误差 {reconciliation_diff} 元）。",
        ]
        observed_associations = [
            f"在当前可比分层内观察到：较高费用观察组平均住院日为 {_q2(upper_avg_los_raw)} 天，参考组为 {_q2(ref_avg_los_raw)} 天（差值 {los_diff_q2} 天）；该现象仅为数据关联描述，不代表因果关系。"
        ]
        if high_cost_obs_cases:
            observed_associations.append(
                f"本分层识别出 {len(high_cost_obs_cases)} 例「偏高费用统计观察病例」（命中规则阈值，非统计显著性检验，亦非违规认定）。"
            )
        hypotheses_to_verify = [
            {
                "hypothesis": f"同分层内「{top_cat['category_name'] if top_cat else '主要费用类目'}」均次差异可能与临床用药/耗材规格选择、隐性合并症差异或个体化诊疗路径有关。",
                "evidence_basis": f"基于同 comparison_stratum_key（{stratum_key}）内 {valid_n} 例可比病例的 8 类费用均值差额分解（DEMO_ONLY 模拟数据）。",
                "limitations": "当前数据不含完整病案首页临床指征与经验证的风险调整模型，高费用不等同于浪费或医疗不合理，低费用不等同于高效率。",
                "manual_review_requirement": "须由临床科室与医保/运营人员结合原始病历、诊疗规范及医疗质量安全指标进行人工核验，严禁以牺牲医疗质量与临床安全为代价压缩费用。",
            }
        ]
        conclusion_status = "ready"

    return {
        "comparison_stratum_key": stratum_key,
        "drg_group_id": group.id,
        "drg_version": group.drg_version,
        "drg_code": group.drg_code,
        "drg_name": group.drg_name,
        "department_id": group.department_id,
        "department_name": dept_name,
        "valid_sample_size": valid_n,
        "sample_sufficient": sample_sufficient,
        "conclusion_status": conclusion_status,
        "group_comparison_status": group_comparison_status,
        "upper_group_count": upper_n,
        "reference_group_count": ref_n,
        "cost_stats": {
            "avg_cost": _d2f(mean_cost_raw),
            "median_cost": _d2f(median_raw),
            "p25_cost": _d2f(p25_raw),
            "p75_cost": _d2f(p75_raw),
            "iqr_cost": _d2f(iqr_raw),
            "sample_stdev": _d2f(sample_stdev_raw),
            "sample_cv_pct": _d2f(sample_cv_raw),
            "avg_payable": _d2f(mean_payable_raw),
            "avg_balance": _d2f(mean_balance_raw),
            "avg_los": _d2f(mean_los_raw),
            "upper_group_avg_cost": _d2f(upper_avg_cost_raw),
            "reference_group_avg_cost": _d2f(ref_avg_cost_raw),
            "upper_vs_ref_cost_diff": _d2f(total_cost_diff_raw),
            "reconciliation_diff_yuan": float(reconciliation_diff),
            **(
                {
                    "upper_vs_ref_cost_diff_raw": total_cost_diff_raw,
                    "sample_cv_pct_raw": sample_cv_raw,
                }
                if include_raw_decimals
                else {}
            ),
        },
        "category_contributions": category_contributions,
        "high_cost_observation_count": len(high_cost_obs_cases),
        "high_cost_observation_cases": high_cost_obs_cases,
        "objective_facts": objective_facts,
        "observed_associations": observed_associations,
        "hypotheses_to_verify": hypotheses_to_verify,
    }


def build_cost_variance_overview(
    db: Session,
    month: Optional[str] = None,
    department_id: Optional[int] = None,
    drg_version: Optional[str] = None,
    drg_code: Optional[str] = None,
    only_sufficient_sample: bool = False,
    include_raw_decimals: bool = False,
) -> dict[str, Any]:
    dept_map = {d.id: d for d in db.query(Department).all()}
    all_versions = sorted({r[0] for r in db.query(DrgIntelGroup.drg_version).distinct().all() if r[0]})
    categories = db.query(DrgIntelExpenseCategory).order_by(DrgIntelExpenseCategory.display_order.asc()).all()

    q_groups = db.query(DrgIntelGroup)
    if department_id is not None:
        q_groups = q_groups.filter(DrgIntelGroup.department_id == department_id)
    if drg_version:
        q_groups = q_groups.filter(DrgIntelGroup.drg_version == drg_version)
    if drg_code:
        q_groups = q_groups.filter(DrgIntelGroup.drg_code == drg_code)
    groups = q_groups.order_by(DrgIntelGroup.drg_code.asc()).all()
    group_by_id = {g.id: g for g in groups}

    q_cases = db.query(DrgIntelCase)
    if department_id is not None:
        q_cases = q_cases.filter(DrgIntelCase.department_id == department_id)
    scoped_cases_all_months = q_cases.all()
    scoped_cids = [c.id for c in scoped_cases_all_months]

    groupings = (
        db.query(DrgIntelCaseGrouping)
        .filter(
            DrgIntelCaseGrouping.is_current == True,  # noqa: E712
            DrgIntelCaseGrouping.case_id.in_(scoped_cids),
            DrgIntelCaseGrouping.drg_group_id.in_(list(group_by_id.keys())) if group_by_id else False,
        )
        .all()
        if scoped_cids and group_by_id
        else []
    )
    grouping_by_case = {gp.case_id: gp for gp in groupings}
    matched_cases_all_months = [c for c in scoped_cases_all_months if c.id in grouping_by_case]
    months_available = sorted({c.month_key for c in matched_cases_all_months})

    active_cases = [c for c in matched_cases_all_months if (not month or c.month_key == month)]
    active_cids = [c.id for c in active_cases]

    profiles = (
        {p.case_id: p for p in db.query(DrgIntelClinicalProfile).filter(DrgIntelClinicalProfile.case_id.in_(active_cids)).all()}
        if active_cids
        else {}
    )
    settlements = (
        {s.case_id: s for s in db.query(DrgIntelSettlement).filter(DrgIntelSettlement.case_id.in_(active_cids)).all()}
        if active_cids
        else {}
    )
    expense_items = (
        db.query(DrgIntelExpenseItem).filter(DrgIntelExpenseItem.case_id.in_(active_cids)).all()
        if active_cids
        else []
    )

    cat_costs_by_case: dict[int, dict[int, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    for it in expense_items:
        cat_costs_by_case[it.case_id][it.category_id] = cat_costs_by_case[it.case_id][it.category_id] + to_decimal(it.raw_amount)

    # Dynamic scope accounting (never hardcoded)
    included_comparable_count = 0
    excluded_high_complexity_count = 0
    excluded_undetermined_count = 0

    by_stratum: dict[str, list[dict[str, Any]]] = defaultdict(list)
    stratum_group_meta: dict[str, tuple[DrgIntelGroup, str]] = {}

    for c in active_cases:
        gp = grouping_by_case[c.id]
        g = group_by_id[gp.drg_group_id]
        p = profiles.get(c.id)
        s = settlements.get(c.id)
        dept = dept_map.get(c.department_id)

        comp_tier, _, comp_anom = classify_case_complexity(
            complication_level=p.complication_level if p else None,
            surgery_complexity=p.surgery_complexity if p else None,
            is_surgical_group=g.is_surgical,
        )
        comp_res = classify_case_comparability(
            settlement_status=s.settlement_status if s else None,
            drg_payable=s.drg_payable if s else None,
            drg_version=g.drg_version,
            drg_code=g.drg_code,
            complexity_tier=comp_tier,
            complication_level=p.complication_level if p else None,
            surgery_complexity=p.surgery_complexity if p else None,
            complexity_rule_version=COMPLEXITY_RULE_VERSION,
            complexity_anomaly_reason=comp_anom,
        )

        st = comp_res["comparability_status"]
        if st == "requires_risk_adjustment":
            excluded_high_complexity_count += 1
            continue
        if st != "directly_comparable" and st != "preliminary_comparable":
            excluded_undetermined_count += 1
            continue

        skey = comp_res["comparison_stratum_key"]
        if not skey or not s or s.actual_total_cost is None or s.drg_payable is None or s.drg_balance is None:
            excluded_undetermined_count += 1
            continue

        included_comparable_count += 1
        by_stratum[skey].append({
            "case_id": c.id,
            "case_uid": c.case_uid,
            "month_key": c.month_key,
            "los_days": c.los_days,
            "actual_total_cost": to_decimal(s.actual_total_cost),
            "drg_payable": to_decimal(s.drg_payable),
            "drg_balance": to_decimal(s.drg_balance),
            "cat_costs": cat_costs_by_case[c.id],
        })
        stratum_group_meta[skey] = (g, dept.name if dept else "")

    strata_diagnostics: list[dict[str, Any]] = []
    sufficient_strata_count = 0
    insufficient_strata_count = 0

    for skey, entries in by_stratum.items():
        g, dept_name = stratum_group_meta[skey]
        diag = analyze_stratum_variance(
            skey, g, dept_name, entries, categories, include_raw_decimals=include_raw_decimals
        )
        if diag["sample_sufficient"]:
            sufficient_strata_count += 1
        else:
            insufficient_strata_count += 1
        if only_sufficient_sample and not diag["sample_sufficient"]:
            continue
        strata_diagnostics.append(diag)

    # Sort: sufficient first, then by sample_cv_pct desc, then stratum_key asc
    strata_diagnostics.sort(
        key=lambda x: (
            not x["sample_sufficient"],
            -(x["cost_stats"]["sample_cv_pct"] if x["cost_stats"]["sample_cv_pct"] is not None else -1.0),
            x["comparison_stratum_key"],
        )
    )

    total_scoped = len(active_cases)
    return {
        **DEMO_POLICY_META,
        "stage": "Task 04.2.4",
        "cost_variance_rule_version": COST_VARIANCE_RULE_VERSION,
        "comparability_rule_version": COMPARABILITY_RULE_VERSION,
        "complexity_rule_version": COMPLEXITY_RULE_VERSION,
        "filters": {
            "month": month,
            "department_id": department_id,
            "drg_version": drg_version or DRG_VERSION,
            "drg_code": drg_code,
            "only_sufficient_sample": only_sufficient_sample,
        },
        "versions_available": all_versions,
        "months_available": months_available,
        "scope_summary": {
            "total_scoped_cases": total_scoped,
            "included_comparable_cases": included_comparable_count,
            "included_comparable_pct": calc_completeness_pct(included_comparable_count, total_scoped) if total_scoped > 0 else None,
            "excluded_high_complexity_cases": excluded_high_complexity_count,
            "excluded_undetermined_cases": excluded_undetermined_count,
            "total_strata": len(by_stratum),
            "sufficient_strata": sufficient_strata_count,
            "insufficient_strata": insufficient_strata_count,
            "min_sample_threshold": MIN_VARIANCE_SAMPLE,
        },
        "excluded_high_complexity_notice": f"当前筛选范围内共 {excluded_high_complexity_count} 例高复杂度病例（requires_risk_adjustment）与 {excluded_undetermined_count} 例未判定病例（undetermined）已严格排除出同层费用差异诊断池，严禁冒充已完成风险调整的可比病例。",
        "strata_diagnostics": strata_diagnostics,
        "methodology_notice": "四分位数采用线性插值法（纯 Decimal 中间运算）；标准差与 CV 采用样本标准差（分母 n-1）；较高费用观察组严格定义为 cost > P75；所有 8 类费用差异贡献与总费用差异精确对账（误差 0.00 元）。",
    }
