from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional, Sequence

from sqlalchemy.orm import Session

from app.models.tables import Department
from app.modules.drg_intelligence.calculations import TWO_PLACES, ZERO, calc_completeness_pct, to_decimal
from app.modules.drg_intelligence.comparability_service import classify_case_comparability
from app.modules.drg_intelligence.complexity_service import COMPLEXITY_RULE_VERSION, classify_case_complexity
from app.modules.drg_intelligence.cost_variance_service import (
    COST_VARIANCE_RULE_VERSION,
    MIN_VARIANCE_SAMPLE,
    build_cost_variance_overview,
)
from app.modules.drg_intelligence.models import (
    DrgIntelCase,
    DrgIntelCaseGrouping,
    DrgIntelClinicalProfile,
    DrgIntelExpenseItem,
    DrgIntelGroup,
    DrgIntelSettlement,
)
from app.modules.drg_intelligence.seed_synthetic import DRG_VERSION

SCORE_RULE_VERSION = "demo_opportunity_v1.2"

# Official 8 expense categories from drg_intel_expense_categories (Task 04.0 / Task 04.2.4)
OFFICIAL_EXPENSE_CATEGORY_CODES = frozenset({
    "CAT_DRUG",
    "CAT_EXAM",
    "CAT_SURG",
    "CAT_CONS",
    "CAT_THERAPY",
    "CAT_TCM",
    "CAT_BED",
    "CAT_OTHER",
})

# DEMO_ONLY initial ranking parameters (NOT industry standards or validated clinical thresholds)
DEMO_COST_GAP_REF = Decimal("3000")
DEMO_UPPER_SCALE_REF = Decimal("5")
DEMO_CV_BASE_PCT = Decimal("10")

REFERENCE_GAP_SEMANTICS = (
    "仅描述观察组(cost>P75)与参考组(cost≤P75)均次费用差异对应的统计量级，"
    "不是科室预算、医生绩效、成本压缩目标或应扣减金额。"
)

DEMO_POLICY_META = {
    "is_demo": True,
    "grouping_scheme": DRG_VERSION,
    "policy_status": "DEMO_ONLY",
    "policy_disclaimer": (
        "本模块基于模拟数据（DEMO_ONLY）与初始演示排序参数生成改进机会参考排序，"
        "不构成行业标准、临床风险评分或医生/科室绩效评价；严禁以牺牲医疗质量与临床安全为代价压缩费用。"
    ),
}


def _q2(val: Optional[Decimal]) -> Optional[Decimal]:
    if val is None:
        return None
    return val.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def _d2f(val: Optional[Decimal]) -> Optional[float]:
    return float(_q2(val)) if val is not None else None


def calc_positive_concentration(
    category_contributions: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    """
    基于 Task 04.2.4 的 8 类原始正负费用差额，计算正向费用类目集中度（纯 Decimal）。
    - positive_contribution_i = max(0, category_delta_i)
    - positive_total = sum(positive_contribution_i)
    - positive_total > 0 -> concentration = max(pos_i) / positive_total * 100
    - positive_total == 0 -> concentration_status = "not_computable"
    """
    positive_items: list[tuple[str, str, Decimal]] = []
    positive_total = ZERO
    seen_codes: set[str] = set()

    def _nc(notice: str, reason: Optional[str], pos_total: Optional[Decimal] = None) -> dict[str, Any]:
        return {
            "concentration_status": "not_computable",
            "positive_contribution_total_raw": pos_total,
            "positive_concentration_raw": None,
            "positive_concentration_pct": None,
            "primary_driver_category": None,
            "primary_driver_notice": notice,
            "concentration_anomaly_reason": reason,
        }

    for item in category_contributions:
        code = str(item.get("category_code") or "").strip()
        name = str(item.get("category_name") or "").strip()
        if not code:
            return _nc("存在空费用类别编码，集中度不可计算", "empty_category_code")
        if code not in OFFICIAL_EXPENSE_CATEGORY_CODES:
            return _nc(f"存在未定义费用类别编码({code})，集中度不可计算", f"unknown_category_code:{code}")
        if code in seen_codes:
            return _nc(f"存在重复费用类别编码({code})，集中度不可计算", f"duplicate_category_code:{code}")
        seen_codes.add(code)

        # Strict raw Decimal channel: MUST use avg_diff_raw; NEVER fall back to rounded avg_diff
        if "avg_diff_raw" not in item or item["avg_diff_raw"] is None:
            return _nc("缺少原始精度费用贡献字段 avg_diff_raw，集中度不可计算", f"missing_category_delta:{code}")
        raw_delta = item["avg_diff_raw"]
        if not isinstance(raw_delta, Decimal):
            return _nc("原始费用贡献字段必须为 Decimal，集中度不可计算", f"invalid_category_delta:{code}={raw_delta!r}")
        delta = raw_delta
        if not delta.is_finite():
            return _nc("存在非有限 Decimal 费用贡献项，集中度不可计算", f"non_finite_category_delta:{code}={raw_delta!r}")
        if delta > ZERO:
            positive_items.append((code, name, delta))
            positive_total += delta

    missing_codes = sorted(OFFICIAL_EXPENSE_CATEGORY_CODES - seen_codes)
    if missing_codes:
        return _nc(
            f"缺少正式费用类别记录({','.join(missing_codes)})，集中度不可计算",
            f"missing_categories:{','.join(missing_codes)}",
        )

    if positive_total <= ZERO or not positive_items:
        return _nc("无正向主导类目", None, pos_total=ZERO)

    # Tie-break by category_code ascending for determinism
    positive_items.sort(key=lambda x: (-x[2], x[0]))
    top_code, top_name, top_delta = positive_items[0]
    conc_raw = (top_delta / positive_total) * Decimal("100")

    return {
        "concentration_status": "computable",
        "positive_contribution_total_raw": positive_total,
        "positive_concentration_raw": conc_raw,
        "positive_concentration_pct": _d2f(conc_raw),
        "primary_driver_category": {
            "category_code": top_code,
            "category_name": top_name,
            "positive_delta": _d2f(top_delta),
            "positive_share_pct": _d2f(conc_raw),
        },
        "primary_driver_notice": None,
        "concentration_anomaly_reason": None,
    }


def calc_quality_completeness(quality_complete_flags: Sequence[Optional[bool]]) -> dict[str, Any]:
    """
    计算质量相关数据留档完整率（仅代表留档完整性，不是医疗质量评分）。
    """
    total = len(quality_complete_flags)
    if total == 0:
        return {
            "quality_complete_count": 0,
            "quality_incomplete_count": 0,
            "quality_total_count": 0,
            "quality_completeness_rate": None,
            "quality_completeness_status": "not_computable",
            "quality_completeness_notice": "quality_data_complete 仅表示质量相关数据留档完整性，不是医疗质量评分。",
        }

    complete_cnt = sum(1 for f in quality_complete_flags if f is True)
    incomplete_cnt = total - complete_cnt
    rate = calc_completeness_pct(complete_cnt, total)

    if complete_cnt == total:
        status = "complete"
    elif complete_cnt == 0:
        status = "empty"
    else:
        status = "partial"

    return {
        "quality_complete_count": complete_cnt,
        "quality_incomplete_count": incomplete_cnt,
        "quality_total_count": total,
        "quality_completeness_rate": rate,
        "quality_completeness_status": status,
        "quality_completeness_notice": "quality_data_complete 仅表示质量相关数据留档完整性，不是医疗质量评分。",
    }


def _resolve_department_attribution(
    department_ids: Sequence[int],
    department_names: Sequence[str],
) -> dict[str, Any]:
    """
    以 department_id 为主键进行部门归属去重与一致性校验：
    - 长度不一致 -> ValueError（禁止 zip 静默截断）
    - 同 department_id 对应多个不同名称 -> ValueError（禁止静默选择）
    - 空列表 -> department_scope = "unknown"（禁止标记为 multi_department）
    - 单科室 -> single_department + department_id/department_name
    - 多科室 -> multi_department + department_id=None/department_name=None
    """
    if len(department_ids) != len(department_names):
        raise ValueError(
            f"department_ids length ({len(department_ids)}) != department_names length ({len(department_names)})"
        )

    dept_map: dict[int, str] = {}
    for did, dname in zip(department_ids, department_names):
        if isinstance(did, bool) or not isinstance(did, int) or did <= 0:
            raise ValueError(f"department_id must be a positive int, got {did!r}")
        if dname is None or not isinstance(dname, str) or not dname.strip():
            raise ValueError(f"department_name must be a non-empty string for department_id={did}, got {dname!r}")
        name_clean = dname.strip()
        if did in dept_map and dept_map[did] != name_clean:
            raise ValueError(
                f"conflicting department_name for department_id={did}: {dept_map[did]!r} vs {name_clean!r}"
            )
        dept_map[did] = name_clean

    d_ids = sorted(dept_map.keys())
    d_names = [dept_map[did] for did in d_ids]

    if len(d_ids) == 0:
        return {
            "department_scope": "unknown",
            "department_ids": [],
            "department_names": [],
            "department_id": None,
            "department_name": None,
        }
    if len(d_ids) == 1:
        return {
            "department_scope": "single_department",
            "department_ids": d_ids,
            "department_names": d_names,
            "department_id": d_ids[0],
            "department_name": d_names[0],
        }
    return {
        "department_scope": "multi_department",
        "department_ids": d_ids,
        "department_names": d_names,
        "department_id": None,
        "department_name": None,
    }


def score_comparable_cost_opportunity(
    comparison_stratum_key: str,
    drg_version: str,
    drg_code: str,
    drg_name: str,
    valid_sample_size: int,
    upper_group_count: Optional[int],
    reference_group_count: Optional[int],
    upper_vs_ref_cost_diff: Optional[Decimal],
    sample_cv_pct: Optional[Decimal],
    category_contributions: Sequence[dict[str, Any]],
    quality_complete_flags: Sequence[Optional[bool]],
    department_ids: Sequence[int],
    department_names: Sequence[str],
) -> Optional[dict[str, Any]]:
    """
    A 类同层可比费用差异机会评分器（demo_opportunity_v1.2，纯 Decimal 中间运算）。
    差额 <= 0 或无效样本量 < 5 或空组时，不产生正向改进机会，返回 None。
    """
    # 1. 校验 valid_sample_size 类型和正数条件
    if isinstance(valid_sample_size, bool) or not isinstance(valid_sample_size, int) or valid_sample_size <= 0:
        raise ValueError(f"valid_sample_size must be a positive int, got {valid_sample_size!r}")

    # 2. 校验 upper_group_count、reference_group_count 类型与合法性
    if upper_group_count is not None:
        if isinstance(upper_group_count, bool) or not isinstance(upper_group_count, int) or upper_group_count < 0:
            raise ValueError(f"upper_group_count must be a non-negative int, got {upper_group_count!r}")
    if reference_group_count is not None:
        if isinstance(reference_group_count, bool) or not isinstance(reference_group_count, int) or reference_group_count < 0:
            raise ValueError(f"reference_group_count must be a non-negative int, got {reference_group_count!r}")

    # 3. 校验两组样本数量与 valid_sample_size 一致
    if upper_group_count is not None and reference_group_count is not None:
        if upper_group_count + reference_group_count != valid_sample_size:
            raise ValueError(
                f"upper_group_count ({upper_group_count}) + reference_group_count ({reference_group_count}) != valid_sample_size ({valid_sample_size})"
            )

    # 4. 校验 quality_complete_flags 长度
    if len(quality_complete_flags) != valid_sample_size:
        raise ValueError(
            f"quality_complete_flags length ({len(quality_complete_flags)}) != valid_sample_size ({valid_sample_size})"
        )

    # 5. 校验部门归属
    dept_attr = _resolve_department_attribution(department_ids, department_names)

    # 6. 最后判断样本量是否小于 5 或存在空组（合法但样本不足时才返回 None）
    if valid_sample_size < 5:
        return None
    if upper_group_count is None or reference_group_count is None:
        return None
    if upper_group_count == 0 or reference_group_count == 0:
        return None

    diff_raw: Optional[Decimal] = None
    diff_invalid_reason: Optional[str] = None
    if upper_vs_ref_cost_diff is None:
        diff_invalid_reason = "missing_cost_diff_raw"
    elif not isinstance(upper_vs_ref_cost_diff, Decimal):
        diff_invalid_reason = f"invalid_cost_diff_type:{type(upper_vs_ref_cost_diff).__name__}={upper_vs_ref_cost_diff!r}"
    elif not upper_vs_ref_cost_diff.is_finite():
        diff_invalid_reason = f"non_finite_cost_diff_raw:{upper_vs_ref_cost_diff!r}"
    elif upper_vs_ref_cost_diff <= ZERO:
        return None
    else:
        diff_raw = upper_vs_ref_cost_diff

    cv_raw: Optional[Decimal] = None
    cv_invalid_reason: Optional[str] = None
    if sample_cv_pct is not None:
        if not isinstance(sample_cv_pct, Decimal):
            cv_invalid_reason = f"invalid_cv_type:{type(sample_cv_pct).__name__}={sample_cv_pct!r}"
        elif not sample_cv_pct.is_finite() or sample_cv_pct < ZERO:
            cv_invalid_reason = f"invalid_cv_input:{sample_cv_pct!r}"
        else:
            cv_raw = sample_cv_pct

    conc_info = calc_positive_concentration(category_contributions)
    qual_info = calc_quality_completeness(quality_complete_flags)

    # 1. cost_gap_score (0~35)
    if diff_raw is None:
        c_uncapped = None
        c_capped = None
        dim_cost_gap = {
            "status": "not_computable",
            "weight": 35,
            "raw_input": None,
            "uncapped_score": None,
            "capped_score": None,
            "params": {"demo_cost_gap_ref_yuan": 3000, "is_demo_param": True},
            "formula": "min(35, max(0, (upper_vs_ref_cost_diff / 3000) * 35))",
            "anomaly_reason": diff_invalid_reason,
        }
    else:
        c_uncapped = (diff_raw / DEMO_COST_GAP_REF) * Decimal("35")
        c_capped = min(Decimal("35"), max(ZERO, c_uncapped))
        dim_cost_gap = {
            "status": "computable",
            "weight": 35,
            "raw_input": _d2f(diff_raw),
            "uncapped_score": _d2f(c_uncapped),
            "capped_score": _d2f(c_capped),
            "params": {"demo_cost_gap_ref_yuan": 3000, "is_demo_param": True},
            "formula": "min(35, max(0, (upper_vs_ref_cost_diff / 3000) * 35))",
        }

    # 2. scale_score (0~25)
    s_uncapped = (Decimal(upper_group_count) / DEMO_UPPER_SCALE_REF) * Decimal("25")
    s_capped = min(Decimal("25"), max(ZERO, s_uncapped))
    dim_scale = {
        "status": "computable",
        "weight": 25,
        "raw_input": upper_group_count,
        "uncapped_score": _d2f(s_uncapped),
        "capped_score": _d2f(s_capped),
        "params": {"demo_upper_scale_ref_cases": 5, "is_demo_param": True},
        "formula": "min(25, max(0, (upper_group_count / 5) * 25))",
    }

    # 3. dispersion_score (0~20)
    if cv_raw is None:
        d_capped_raw = None
        dim_dispersion = {
            "status": "not_computable",
            "weight": 20,
            "raw_input": None,
            "uncapped_score": None,
            "capped_score": None,
            "params": {"demo_cv_base_pct": 10, "is_demo_param": True},
            "formula": "min(20, max(0, (sample_cv_pct - 10) * 1.0))",
            "anomaly_reason": cv_invalid_reason,
        }
    else:
        d_uncapped = (cv_raw - DEMO_CV_BASE_PCT) * Decimal("1.0")
        d_capped_raw = min(Decimal("20"), max(ZERO, d_uncapped))
        dim_dispersion = {
            "status": "computable",
            "weight": 20,
            "raw_input": _d2f(cv_raw),
            "uncapped_score": _d2f(d_uncapped),
            "capped_score": _d2f(d_capped_raw),
            "params": {"demo_cv_base_pct": 10, "is_demo_param": True},
            "formula": "min(20, max(0, (sample_cv_pct - 10) * 1.0))",
        }

    # 4. concentration_score (0~20, formula: concentration * 0.20)
    if conc_info["concentration_status"] != "computable" or conc_info["positive_concentration_raw"] is None:
        k_capped_raw = None
        dim_concentration = {
            "status": "not_computable",
            "weight": 20,
            "raw_input": None,
            "uncapped_score": None,
            "capped_score": None,
            "params": {"multiplier": 0.20, "is_demo_param": True},
            "formula": "min(20, max(0, positive_concentration_pct * 0.20))",
            "anomaly_reason": conc_info.get("concentration_anomaly_reason"),
        }
    else:
        conc_raw = conc_info["positive_concentration_raw"]
        k_uncapped = conc_raw * Decimal("0.20")
        k_capped_raw = min(Decimal("20"), max(ZERO, k_uncapped))
        dim_concentration = {
            "status": "computable",
            "weight": 20,
            "raw_input": _d2f(conc_raw),
            "uncapped_score": _d2f(k_uncapped),
            "capped_score": _d2f(k_capped_raw),
            "params": {"multiplier": 0.20, "is_demo_param": True},
            "formula": "min(20, max(0, positive_concentration_pct * 0.20))",
        }

    score_breakdown = {
        "cost_gap_score": dim_cost_gap,
        "scale_score": dim_scale,
        "dispersion_score": dim_dispersion,
        "concentration_score": dim_concentration,
    }
    not_comp_dims = [k for k, v in score_breakdown.items() if v["status"] != "computable"]

    if not not_comp_dims:
        priority_score_raw: Optional[Decimal] = c_capped + s_capped + d_capped_raw + k_capped_raw  # type: ignore[operator]
        score_status = "complete"
        score_comp_status = "comparable_full_score"
        ranking_eligibility = True
        ranking_exclusion_reason = None
    else:
        priority_score_raw = None
        score_status = "partial_not_computable"
        score_comp_status = "not_directly_rankable"
        ranking_eligibility = False
        ranking_exclusion_reason = f"存在不可计算评分维度({','.join(not_comp_dims)})，不补分、不归一化，不参与正式排行榜。"

    ref_gap_raw: Optional[Decimal] = (diff_raw * Decimal(upper_group_count)) if diff_raw is not None else None

    return {
        "opportunity_id": f"OPP-A-{comparison_stratum_key}",
        "issue_category": "comparable_cost_opportunity",
        "comparison_stratum_key": comparison_stratum_key,
        "drg_version": drg_version,
        "drg_code": drg_code,
        "drg_name": drg_name,
        **dept_attr,
        "valid_sample_size": valid_sample_size,
        "upper_group_count": upper_group_count,
        "reference_group_count": reference_group_count,
        "score_rule_version": SCORE_RULE_VERSION,
        "score_status": score_status,
        "score_comparability_status": score_comp_status,
        "ranking_eligibility": ranking_eligibility,
        "ranking_exclusion_reason": ranking_exclusion_reason,
        "priority_score": _d2f(priority_score_raw),
        "score_inputs": {
            "upper_vs_ref_cost_diff": _d2f(diff_raw),
            "upper_group_count": upper_group_count,
            "sample_cv_pct": _d2f(cv_raw),
            "positive_concentration_pct": conc_info["positive_concentration_pct"],
        },
        "score_breakdown": score_breakdown,
        "score_cap_details": {
            "cost_gap_capped": (c_uncapped is not None and c_uncapped > Decimal("35")),
            "scale_capped": s_uncapped > Decimal("25"),
            "dispersion_capped": (cv_raw is not None and (cv_raw - DEMO_CV_BASE_PCT) > Decimal("20")),
            "concentration_capped": (conc_info["positive_concentration_raw"] is not None and conc_info["positive_concentration_raw"] * Decimal("0.20") > Decimal("20")),
            "not_computable_dimensions": not_comp_dims,
        },
        "concentration_status": conc_info["concentration_status"],
        "primary_driver_category": conc_info["primary_driver_category"],
        "positive_concentration_pct": conc_info["positive_concentration_pct"],
        "reference_gap_amount": _d2f(ref_gap_raw),
        "reference_gap_semantics": REFERENCE_GAP_SEMANTICS,
        "is_savings_target": False,
        **qual_info,
        "evidence_summary": (
            f"同分层 {comparison_stratum_key} 共 {valid_sample_size} 例可比病例，观察组（{upper_group_count} 例）均次费用较参考组（{reference_group_count} 例）高 {_q2(diff_raw)} 元。"
            if diff_raw is not None
            else f"同分层 {comparison_stratum_key} 共 {valid_sample_size} 例可比病例，原始均次费用差额不可计算（{diff_invalid_reason}），不参与正式排序。"
        ),
        "limitations": "评分参数为 DEMO_ONLY 初始排序参数，仅用于同层可比机会内部排序，不构成浪费认定、临床风险评分或医生/科室绩效评价。",
        "manual_verification_checklist": [
            "结合原始病历核验观察组与参考组在隐性合并症、耗材/药品规格选择上的临床指征差异。",
            "核查质量留档不完整病例的围术期及临床安全指标，确保任何改进不降低医疗质量。",
        ],
        # Internal full-precision Decimal sort keys (stripped after ranking)
        "_raw_priority_score": priority_score_raw,
        "_raw_reference_gap_amount": ref_gap_raw,
    }


def rank_class_a_opportunities(
    opportunities: Sequence[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    分离正式排行榜（complete）与部分可计算机会（partial_not_computable）。
    正式排行榜严格使用未舍入的完整精度 Decimal 排序：
      1. priority_score_raw 降序
      2. reference_gap_amount_raw 降序
      3. valid_sample_size 降序
      4. comparison_stratum_key 字典序升序
    """
    ranked_raw: list[dict[str, Any]] = []
    partial_raw: list[dict[str, Any]] = []

    for o in opportunities:
        status = o.get("score_status")
        elig = o.get("ranking_eligibility")
        if status == "complete" and elig is True:
            if o.get("_raw_priority_score") is None or o.get("_raw_reference_gap_amount") is None:
                raise ValueError(f"complete opportunity missing raw Decimal sort keys: {o.get('opportunity_id')}")
            ranked_raw.append(o)
        elif status == "partial_not_computable" and elig is False:
            partial_raw.append(o)
        else:
            raise ValueError(
                f"invalid or inconsistent ranking state: score_status={status!r}, ranking_eligibility={elig!r}"
            )

    ranked_raw.sort(
        key=lambda o: (
            -(o["_raw_priority_score"]),
            -(o["_raw_reference_gap_amount"]),
            -o["valid_sample_size"],
            o["comparison_stratum_key"],
        )
    )
    partial_raw.sort(
        key=lambda o: (
            o.get("_raw_reference_gap_amount") is None,
            -(o["_raw_reference_gap_amount"]) if o.get("_raw_reference_gap_amount") is not None else ZERO,
            -o["valid_sample_size"],
            o["comparison_stratum_key"],
        )
    )

    def _strip(item: dict[str, Any], rank_idx: Optional[int] = None) -> dict[str, Any]:
        out = {k: v for k, v in item.items() if not k.startswith("_raw_")}
        if rank_idx is not None:
            out["rank"] = rank_idx
        return out

    ranked = [_strip(o, idx + 1) for idx, o in enumerate(ranked_raw)]
    partial = [_strip(o, None) for o in partial_raw]
    return ranked, partial


def score_stratum_from_variance_result(
    stratum_diag: dict[str, Any],
    quality_complete_flags: Sequence[Optional[bool]],
    department_ids: Sequence[int],
    department_names: Sequence[str],
) -> Optional[dict[str, Any]]:
    """
    显式消费 Task 04.2.4 (include_raw_decimals=True) 的原始 Decimal 字段进行 Stage A 评分。
    绝不使用舍入后的 float 展示字段替代原始 Decimal。
    """
    cost_stats = stratum_diag.get("cost_stats") or {}
    diff_raw = cost_stats.get("upper_vs_ref_cost_diff_raw")
    cv_raw = cost_stats.get("sample_cv_pct_raw")
    return score_comparable_cost_opportunity(
        comparison_stratum_key=stratum_diag["comparison_stratum_key"],
        drg_version=stratum_diag["drg_version"],
        drg_code=stratum_diag["drg_code"],
        drg_name=stratum_diag["drg_name"],
        valid_sample_size=stratum_diag["valid_sample_size"],
        upper_group_count=stratum_diag.get("upper_group_count"),
        reference_group_count=stratum_diag.get("reference_group_count"),
        upper_vs_ref_cost_diff=diff_raw,
        sample_cv_pct=cv_raw,
        category_contributions=stratum_diag.get("category_contributions") or [],
        quality_complete_flags=quality_complete_flags,
        department_ids=department_ids,
        department_names=department_names,
    )


# =============================================================================
# Task 04.2.5 Stage B: High Complexity Pressure Identification (high_complexity_pressure)
# =============================================================================

STAGE_B_RULE_VERSION = "demo_high_complexity_pressure_v1.2"
DEMO_HIGH_COMPLEXITY_RATIO_THRESHOLD_PCT = Decimal("15")

STAGE_B_POLICY_META = {
    "is_demo": True,
    "grouping_scheme": DRG_VERSION,
    "policy_status": "DEMO_ONLY",
    "threshold_pct": 15.0,
    "threshold_is_demo_only": True,
    "threshold_semantics": "15% 仅为 DEMO_ONLY 初始观察阈值，不是行业标准、临床标准或医保政策标准。",
    "policy_disclaimer": (
        "本模块仅对同 DRG 病组（drg_version + drg_code）内高复杂度病例占比（A 口径）与已结算收支差额进行描述性并列识别，"
        "不构成因果关系推断，不得声称高复杂度导致亏损，亦不得将高费用直接认定为浪费或医疗不合理。"
    ),
}


def _as_raw_decimal(val: Any, field_name: str = "amount") -> Optional[Decimal]:
    if val is None:
        return None
    if isinstance(val, bool) or not isinstance(val, Decimal):
        raise ValueError(f"{field_name} must be Decimal or None, got {type(val).__name__}={val!r}")
    if not val.is_finite():
        raise ValueError(f"{field_name} must be a finite Decimal, got {val!r}")
    return val


def _build_unique_current_grouping_map(groupings: Sequence[Any]) -> dict[int, Any]:
    """
    校验每个 case_id 至多只有一条 current grouping；若存在重复立即报错，禁止字典覆盖静默选择。
    """
    grouping_by_case: dict[int, Any] = {}
    for gp in groupings:
        if gp.case_id in grouping_by_case:
            raise ValueError(f"duplicate current grouping detected for case_id={gp.case_id}")
        grouping_by_case[gp.case_id] = gp
    return grouping_by_case


def identify_high_complexity_pressure_from_records(
    records: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    """
    Task 04.2.5 Stage B 纯函数：按 (drg_version, drg_code) 聚合，识别 high_complexity_pressure 机会。
    - 复用 Task 04.2.2 classify_case_complexity (demo_complexity_v1.1)
    - 高复杂度比例采用 A 口径: high / (high + medium + low) * 100（纯 Decimal，不提前舍入）
    - undetermined 单独统计，不进入比例分子或分母；全部 undetermined 时比例为 None
    - 仅 settlement_status == "settled" 且 drg_payable/actual_total_cost 均非缺失的病例进入 settled_balance
    - 区分 missing payable（缺失不按 0 补齐）与 zero payable（0 拨付参与余额计算）
    - 识别条件: high_complexity_ratio_pct_raw >= Decimal("15") 且 settled_balance_raw < Decimal("0")
    - 不修改输入记录，不引入 Stage A 评分体系
    """
    seen_case_ids: set[Any] = set()
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)

    for rec in records:
        cid = rec.get("case_id")
        if cid is not None:
            if cid in seen_case_ids:
                raise ValueError(f"duplicate case_id detected in Stage B input: {cid!r}")
            seen_case_ids.add(cid)
        drg_ver = str(rec.get("drg_version") or "").strip()
        drg_cd = str(rec.get("drg_code") or "").strip()
        if not drg_ver or not drg_cd:
            raise ValueError(f"drg_version and drg_code are required, got ({drg_ver!r}, {drg_cd!r})")
        grouped[(drg_ver, drg_cd)].append(rec)

    group_evaluations: list[dict[str, Any]] = []
    opportunities: list[dict[str, Any]] = []

    for drg_ver, drg_cd in sorted(grouped.keys()):
        g_recs = grouped[(drg_ver, drg_cd)]
        drg_name = next((str(r.get("drg_name")) for r in g_recs if r.get("drg_name")), "")

        high_cnt = 0
        med_cnt = 0
        low_cnt = 0
        undet_cnt = 0

        settled_cnt = 0
        unsettled_cnt = 0
        missing_settlement_cnt = 0
        unknown_settlement_status_cnt = 0
        balance_calc_cnt = 0
        missing_payable_cnt = 0
        missing_cost_cnt = 0
        zero_payable_cnt = 0
        settled_balance_raw = ZERO

        dept_ids: list[int] = []
        dept_names: list[str] = []
        incomplete_dept_cnt = 0

        for r in g_recs:
            tier, _, _ = classify_case_complexity(
                complication_level=r.get("complication_level"),
                surgery_complexity=r.get("surgery_complexity"),
                is_surgical_group=r.get("is_surgical_group"),
            )
            if tier == "high":
                high_cnt += 1
            elif tier == "medium":
                med_cnt += 1
            elif tier == "low":
                low_cnt += 1
            else:
                undet_cnt += 1

            did = r.get("department_id")
            dname = r.get("department_name")
            if did is None or dname is None or (isinstance(dname, str) and not dname.strip()):
                incomplete_dept_cnt += 1
            else:
                dept_ids.append(did)
                dept_names.append(dname)

            # 严格金额校验覆盖全部输入记录（避免未结算/异常状态分支隐藏非法金额类型或非有限值）
            payable = _as_raw_decimal(r.get("drg_payable"), "drg_payable")
            cost = _as_raw_decimal(r.get("actual_total_cost"), "actual_total_cost")

            st = r.get("settlement_status")
            if st is None:
                missing_settlement_cnt += 1
                continue
            if st == "unsettled":
                unsettled_cnt += 1
                continue
            if st != "settled":
                unknown_settlement_status_cnt += 1
                continue

            settled_cnt += 1
            if payable is None:
                missing_payable_cnt += 1
            elif payable == ZERO:
                zero_payable_cnt += 1
            if cost is None:
                missing_cost_cnt += 1
            if payable is None or cost is None:
                continue

            settled_balance_raw += payable - cost
            balance_calc_cnt += 1

        classified_cnt = high_cnt + med_cnt + low_cnt
        total_cnt = classified_cnt + undet_cnt

        if classified_cnt > 0:
            ratio_raw: Optional[Decimal] = (Decimal(high_cnt) / Decimal(classified_cnt)) * Decimal("100")
        else:
            ratio_raw = None

        final_balance_raw: Optional[Decimal] = settled_balance_raw if balance_calc_cnt > 0 else None

        ratio_met = ratio_raw is not None and ratio_raw >= DEMO_HIGH_COMPLEXITY_RATIO_THRESHOLD_PCT
        balance_met = final_balance_raw is not None and final_balance_raw < ZERO
        is_identified = ratio_met and balance_met

        dept_attr = _resolve_department_attribution(dept_ids, dept_names)
        if incomplete_dept_cnt > 0:
            dept_attr = {
                "department_scope": "unknown",
                "department_ids": [],
                "department_names": [],
                "department_id": None,
                "department_name": None,
            }

        undetermined_notice = (
            f"存在 {undet_cnt} 例未判定复杂度病例（undetermined），已按 A 口径排除出比例分母。"
            if undet_cnt > 0
            else "无未判定复杂度病例。"
        )
        ratio_str = f"{_q2(ratio_raw)}%" if ratio_raw is not None else "不可计算（全部病例为 undetermined）"
        bal_str = f"{_q2(final_balance_raw)} 元" if final_balance_raw is not None else "无有效已结算余额"

        entry: dict[str, Any] = {
            "drg_version": drg_ver,
            "drg_code": drg_cd,
            "drg_name": drg_name,
            **dept_attr,
            "incomplete_department_case_count": incomplete_dept_cnt,
            "total_case_count": total_cnt,
            "classified_case_count": classified_cnt,
            "high_complexity_case_count": high_cnt,
            "medium_complexity_case_count": med_cnt,
            "low_complexity_case_count": low_cnt,
            "undetermined_case_count": undet_cnt,
            "high_complexity_ratio_pct": _d2f(ratio_raw),
            "high_complexity_ratio_pct_raw": ratio_raw,
            "settled_case_count": settled_cnt,
            "balance_calculation_case_count": balance_calc_cnt,
            "unsettled_case_count": unsettled_cnt,
            "missing_settlement_case_count": missing_settlement_cnt,
            "unknown_settlement_status_case_count": unknown_settlement_status_cnt,
            "missing_payable_case_count": missing_payable_cnt,
            "missing_cost_case_count": missing_cost_cnt,
            "zero_payable_case_count": zero_payable_cnt,
            "settled_balance": _d2f(final_balance_raw),
            "settled_balance_raw": final_balance_raw,
            "is_identified": is_identified,
            "opportunity_type": "high_complexity_pressure" if is_identified else None,
            "rule_version": STAGE_B_RULE_VERSION,
            "complexity_rule_version": COMPLEXITY_RULE_VERSION,
            "policy": dict(STAGE_B_POLICY_META),
            "identification_basis": {
                "ratio_formula": "high / (high + medium + low) * 100",
                "threshold_pct": 15.0,
                "ratio_condition_met": ratio_met,
                "balance_condition_met": balance_met,
                "undetermined_notice": undetermined_notice,
                "summary": (
                    f"病组 {drg_ver}|{drg_cd} 共 {total_cnt} 例（已判定复杂度 {classified_cnt} 例，高复杂度 {high_cnt} 例，占比 {ratio_str}；"
                    f"未判定 {undet_cnt} 例）；已结算 {settled_cnt} 例，实际参与余额计算 {balance_calc_cnt} 例"
                    f"（未结算 {unsettled_cnt} 例、缺失结算记录 {missing_settlement_cnt} 例、未知状态 {unknown_settlement_status_cnt} 例、"
                    f"缺失拨付 {missing_payable_cnt} 例、缺失费用 {missing_cost_cnt} 例、零拨付 {zero_payable_cnt} 例），"
                    f"已结算收支差额 {bal_str}。"
                ),
            },
        }
        group_evaluations.append(entry)
        if is_identified:
            opportunities.append(entry)

    return {
        "rule_version": STAGE_B_RULE_VERSION,
        "complexity_rule_version": COMPLEXITY_RULE_VERSION,
        "policy": dict(STAGE_B_POLICY_META),
        "total_input_cases": len(records),
        "total_aggregated_cases": sum(g["total_case_count"] for g in group_evaluations),
        "group_count": len(group_evaluations),
        "identified_opportunity_count": len(opportunities),
        "group_evaluations": group_evaluations,
        "opportunities": opportunities,
    }


def identify_high_complexity_pressure(
    db: Session,
    month: Optional[str] = None,
    department_id: Optional[int] = None,
    drg_version: Optional[str] = None,
    drg_code: Optional[str] = None,
) -> dict[str, Any]:
    """
    Task 04.2.5 Stage B 只读数据库入口：加载当前有效分组病例并按 (drg_version, drg_code) 识别高复杂度压力。
    不写入数据库，不修改原始病例。
    """
    dept_map = {d.id: d.name for d in db.query(Department).all()}

    q_groups = db.query(DrgIntelGroup)
    if department_id is not None:
        q_groups = q_groups.filter(DrgIntelGroup.department_id == department_id)
    if drg_version:
        q_groups = q_groups.filter(DrgIntelGroup.drg_version == drg_version)
    if drg_code:
        q_groups = q_groups.filter(DrgIntelGroup.drg_code == drg_code)
    groups = q_groups.all()
    group_by_id = {g.id: g for g in groups}

    q_cases = db.query(DrgIntelCase)
    if department_id is not None:
        q_cases = q_cases.filter(DrgIntelCase.department_id == department_id)
    if month:
        q_cases = q_cases.filter(DrgIntelCase.month_key == month)
    cases = q_cases.all()
    cids = [c.id for c in cases]

    total_scoped_cases = len(cases)
    if not cids:
        empty_res = identify_high_complexity_pressure_from_records([])
        empty_res.update({
            "total_scoped_cases": 0,
            "matched_case_count": 0,
            "excluded_by_drg_filter_case_count": 0,
            "unmatched_case_count": 0,
            "unmatched_case_notice": "当前基础病例范围内无病例。",
        })
        return empty_res

    # 先校验当前病例范围内全部 is_current=True 分组记录的唯一性（禁止被 DRG 筛选条件绕过）
    all_current_groupings = (
        db.query(DrgIntelCaseGrouping)
        .filter(
            DrgIntelCaseGrouping.is_current == True,  # noqa: E712
            DrgIntelCaseGrouping.case_id.in_(cids),
        )
        .all()
    )
    all_current_grouping_by_case = _build_unique_current_grouping_map(all_current_groupings)

    # 真正未匹配：没有任何 is_current=True 分组记录的病例
    unmatched_case_count = sum(1 for c in cases if c.id not in all_current_grouping_by_case)
    # 唯一性校验完成后，再按 DRG 版本/编码/科室病组范围筛选
    matched_cases = [
        c for c in cases
        if c.id in all_current_grouping_by_case and all_current_grouping_by_case[c.id].drg_group_id in group_by_id
    ]
    excluded_by_drg_filter_case_count = total_scoped_cases - unmatched_case_count - len(matched_cases)
    matched_cids = [c.id for c in matched_cases]

    if not matched_cids:
        empty_res = identify_high_complexity_pressure_from_records([])
        empty_res.update({
            "total_scoped_cases": total_scoped_cases,
            "matched_case_count": 0,
            "excluded_by_drg_filter_case_count": excluded_by_drg_filter_case_count,
            "unmatched_case_count": unmatched_case_count,
            "unmatched_case_notice": (
                f"基础病例范围共 {total_scoped_cases} 例：匹配当前 DRG 筛选范围 0 例，"
                f"不属于当前 DRG 筛选范围 {excluded_by_drg_filter_case_count} 例，"
                f"真正无当前有效分组（未匹配）{unmatched_case_count} 例。"
            ),
        })
        return empty_res

    profiles = {
        p.case_id: p
        for p in db.query(DrgIntelClinicalProfile).filter(DrgIntelClinicalProfile.case_id.in_(matched_cids)).all()
    }
    settlements = {
        s.case_id: s
        for s in db.query(DrgIntelSettlement).filter(DrgIntelSettlement.case_id.in_(matched_cids)).all()
    }

    records: list[dict[str, Any]] = []
    for c in matched_cases:
        gp = all_current_grouping_by_case[c.id]
        g = group_by_id[gp.drg_group_id]
        p = profiles.get(c.id)
        s = settlements.get(c.id)
        records.append({
            "case_id": c.id,
            "drg_version": g.drg_version,
            "drg_code": g.drg_code,
            "drg_name": g.drg_name,
            "is_surgical_group": g.is_surgical,
            "complication_level": p.complication_level if p else None,
            "surgery_complexity": p.surgery_complexity if p else None,
            "settlement_status": s.settlement_status if s else None,
            "drg_payable": s.drg_payable if s else None,
            "actual_total_cost": s.actual_total_cost if s else None,
            "department_id": c.department_id,
            "department_name": dept_map.get(c.department_id),
        })

    result = identify_high_complexity_pressure_from_records(records)
    result.update({
        "total_scoped_cases": total_scoped_cases,
        "matched_case_count": len(matched_cases),
        "excluded_by_drg_filter_case_count": excluded_by_drg_filter_case_count,
        "unmatched_case_count": unmatched_case_count,
        "unmatched_case_notice": (
            f"基础病例范围共 {total_scoped_cases} 例：匹配当前 DRG 筛选范围 {len(matched_cases)} 例，"
            f"不属于当前 DRG 筛选范围 {excluded_by_drg_filter_case_count} 例，"
            f"真正无当前有效分组（未匹配）{unmatched_case_count} 例。"
        ),
    })
    return result


# =============================================================================
# Task 04.2.5 Stage C: Data Quality Blocker Identification (data_quality_blocker / C1)
# =============================================================================

STAGE_C_RULE_VERSION = "demo_data_quality_blocker_v1.2"

STAGE_C_REASON_CODES = (
    "missing_required_field",
    "invalid_enum_value",
    "unsupported_combination",
    "missing_payable",
    "zero_payable",
    "unmapped_expense",
)

STAGE_C_POLICY_META = {
    "is_demo": True,
    "grouping_scheme": DRG_VERSION,
    "policy_status": "DEMO_ONLY",
    "policy_disclaimer": (
        "本模块仅基于模拟数据（DEMO_ONLY）识别影响分析可信度的六类数据质量阻断项（C1），"
        "不参与机会评分与排序，不与样本不足（C2）互斥，不自动修复数据或推断缺失值，亦不构成科室/医生绩效评价。"
    ),
}


def identify_data_quality_blockers_from_records(
    records: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    """
    Task 04.2.5 Stage C 纯函数：按 (drg_version, drg_code) 聚合，识别六类数据质量阻断原因（C1）。
    - 三类复杂度异常复用 classify_case_complexity (demo_complexity_v1.1) 的 data_anomaly_reason 前缀
    - missing_payable / zero_payable 严格沿用 Stage B 结算资格（settled）及严格 Decimal 校验
    - unmapped_expense 严格仅认 category_id is None（CAT_OTHER 无论 is_unclassified 真假均不计入）
    - 病例级原因按唯一 case_id 统计；unmapped_expense 按唯一费用明细 id 统计，并额外统计涉及唯一病例数
    - 不修改输入记录，不评分、不排名
    """
    seen_case_ids: set[Any] = set()
    seen_expense_ids: set[Any] = set()
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)

    for idx, rec in enumerate(records):
        cid = rec.get("case_id")
        if cid is not None:
            if cid in seen_case_ids:
                raise ValueError(f"duplicate case_id detected in Stage C input: {cid!r}")
            seen_case_ids.add(cid)
        drg_ver = str(rec.get("drg_version") or "").strip()
        drg_cd = str(rec.get("drg_code") or "").strip()
        if not drg_ver or not drg_cd:
            raise ValueError(f"drg_version and drg_code are required, got ({drg_ver!r}, {drg_cd!r})")
        grouped[(drg_ver, drg_cd)].append(rec)

    groups_out: list[dict[str, Any]] = []
    blocked_groups_out: list[dict[str, Any]] = []
    all_affected_case_keys: set[Any] = set()

    for drg_ver, drg_cd in sorted(grouped.keys()):
        g_recs = grouped[(drg_ver, drg_cd)]
        drg_name = next((str(r.get("drg_name")) for r in g_recs if r.get("drg_name")), "")

        reason_case_sets: dict[str, set[Any]] = {
            "missing_required_field": set(),
            "invalid_enum_value": set(),
            "unsupported_combination": set(),
            "missing_payable": set(),
            "zero_payable": set(),
        }
        unmapped_expense_ids: set[Any] = set()
        unmapped_expense_case_ids: set[Any] = set()
        group_affected_cases: set[Any] = set()

        dept_ids: list[int] = []
        dept_names: list[str] = []
        incomplete_dept_cnt = 0

        for pos, r in enumerate(g_recs):
            case_key = r.get("case_id") if r.get("case_id") is not None else (drg_ver, drg_cd, pos)

            # 1-3. 复用 Task 04.2.2 classify_case_complexity
            _, _, anomaly_reason = classify_case_complexity(
                complication_level=r.get("complication_level"),
                surgery_complexity=r.get("surgery_complexity"),
                is_surgical_group=r.get("is_surgical_group"),
            )
            if anomaly_reason:
                if anomaly_reason.startswith("missing_required_field:"):
                    reason_case_sets["missing_required_field"].add(case_key)
                    group_affected_cases.add(case_key)
                elif anomaly_reason.startswith("invalid_enum_value:"):
                    reason_case_sets["invalid_enum_value"].add(case_key)
                    group_affected_cases.add(case_key)
                elif anomaly_reason.startswith("unsupported_combination:"):
                    reason_case_sets["unsupported_combination"].add(case_key)
                    group_affected_cases.add(case_key)

            # 科室归属完整性收集
            did = r.get("department_id")
            dname = r.get("department_name")
            if did is None or dname is None or (isinstance(dname, str) and not dname.strip()):
                incomplete_dept_cnt += 1
            else:
                dept_ids.append(did)
                dept_names.append(dname)

            # 4-5. 严格金额校验覆盖全部记录；仅 settled 病例参与 missing_payable / zero_payable 识别
            payable = _as_raw_decimal(r.get("drg_payable"), "drg_payable")
            _as_raw_decimal(r.get("actual_total_cost"), "actual_total_cost")
            if r.get("settlement_status") == "settled":
                if payable is None:
                    reason_case_sets["missing_payable"].add(case_key)
                    group_affected_cases.add(case_key)
                elif payable == ZERO:
                    reason_case_sets["zero_payable"].add(case_key)
                    group_affected_cases.add(case_key)

            # 6. 未映射费用：严格仅认 category_id is None，按唯一明细行 id 计数
            exp_items = r.get("expense_items") or []
            for e_idx, item in enumerate(exp_items):
                exp_id = item.get("id")
                if exp_id is not None:
                    if exp_id in seen_expense_ids:
                        raise ValueError(f"duplicate expense_item id detected in Stage C input: {exp_id!r}")
                    seen_expense_ids.add(exp_id)
                exp_key = exp_id if exp_id is not None else (case_key, e_idx)
                if item.get("category_id") is None:
                    unmapped_expense_ids.add(exp_key)
                    unmapped_expense_case_ids.add(case_key)
                    group_affected_cases.add(case_key)

        dept_attr = _resolve_department_attribution(dept_ids, dept_names)
        if incomplete_dept_cnt > 0:
            dept_attr = {
                "department_scope": "unknown",
                "department_ids": [],
                "department_names": [],
                "department_id": None,
                "department_name": None,
            }

        reason_counts = {
            "missing_required_field": len(reason_case_sets["missing_required_field"]),
            "invalid_enum_value": len(reason_case_sets["invalid_enum_value"]),
            "unsupported_combination": len(reason_case_sets["unsupported_combination"]),
            "missing_payable": len(reason_case_sets["missing_payable"]),
            "zero_payable": len(reason_case_sets["zero_payable"]),
            "unmapped_expense": len(unmapped_expense_ids),
        }
        is_blocked = any(v > 0 for v in reason_counts.values())
        all_affected_case_keys.update(group_affected_cases)

        entry: dict[str, Any] = {
            "drg_version": drg_ver,
            "drg_code": drg_cd,
            "drg_name": drg_name,
            **dept_attr,
            "incomplete_department_case_count": incomplete_dept_cnt,
            "total_case_count": len(g_recs),
            "is_blocked": is_blocked,
            "blocker_type": "data_quality_blocker" if is_blocked else None,
            "reason_counts": reason_counts,
            "unmapped_expense_count": len(unmapped_expense_ids),
            "unmapped_expense_case_count": len(unmapped_expense_case_ids),
            "affected_case_count": len(group_affected_cases),
            "rule_version": STAGE_C_RULE_VERSION,
            "complexity_rule_version": COMPLEXITY_RULE_VERSION,
            "policy": dict(STAGE_C_POLICY_META),
        }
        groups_out.append(entry)
        if is_blocked:
            blocked_groups_out.append(entry)

    return {
        "rule_version": STAGE_C_RULE_VERSION,
        "complexity_rule_version": COMPLEXITY_RULE_VERSION,
        "policy": dict(STAGE_C_POLICY_META),
        "summary": {
            "c1_count": len(blocked_groups_out),
            "c1_case_count": len(all_affected_case_keys),
            "total_groups": len(groups_out),
            "total_input_cases": len(records),
            "total_aggregated_cases": sum(g["total_case_count"] for g in groups_out),
        },
        "groups": groups_out,
        "blocked_groups": blocked_groups_out,
    }


def identify_data_quality_blockers(
    db: Session,
    month: Optional[str] = None,
    department_id: Optional[int] = None,
    drg_version: Optional[str] = None,
    drg_code: Optional[str] = None,
) -> dict[str, Any]:
    """
    Task 04.2.5 Stage C 只读数据库入口：加载当前有效分组病例及费用明细，识别六类 C1 数据质量阻断项。
    不写入数据库，不修改原始病例或费用明细。
    """
    dept_map = {d.id: d.name for d in db.query(Department).all()}

    q_groups = db.query(DrgIntelGroup)
    if department_id is not None:
        q_groups = q_groups.filter(DrgIntelGroup.department_id == department_id)
    if drg_version:
        q_groups = q_groups.filter(DrgIntelGroup.drg_version == drg_version)
    if drg_code:
        q_groups = q_groups.filter(DrgIntelGroup.drg_code == drg_code)
    groups = q_groups.all()
    group_by_id = {g.id: g for g in groups}

    q_cases = db.query(DrgIntelCase)
    if department_id is not None:
        q_cases = q_cases.filter(DrgIntelCase.department_id == department_id)
    if month:
        q_cases = q_cases.filter(DrgIntelCase.month_key == month)
    cases = q_cases.all()
    cids = [c.id for c in cases]
    total_scoped_cases = len(cases)

    if not cids:
        empty_res = identify_data_quality_blockers_from_records([])
        empty_res.update({
            "total_scoped_cases": 0,
            "matched_case_count": 0,
            "excluded_by_drg_filter_case_count": 0,
            "unmatched_case_count": 0,
            "unmatched_case_notice": "当前基础病例范围内无病例。",
        })
        return empty_res

    # 先检查基础病例范围内全部 is_current=True 分组唯一性，禁止被 DRG 筛选绕过
    all_current_groupings = (
        db.query(DrgIntelCaseGrouping)
        .filter(
            DrgIntelCaseGrouping.is_current == True,  # noqa: E712
            DrgIntelCaseGrouping.case_id.in_(cids),
        )
        .all()
    )
    all_current_grouping_by_case = _build_unique_current_grouping_map(all_current_groupings)

    unmatched_case_count = sum(1 for c in cases if c.id not in all_current_grouping_by_case)
    matched_cases = [
        c for c in cases
        if c.id in all_current_grouping_by_case and all_current_grouping_by_case[c.id].drg_group_id in group_by_id
    ]
    excluded_by_drg_filter_case_count = total_scoped_cases - unmatched_case_count - len(matched_cases)
    matched_cids = [c.id for c in matched_cases]

    if not matched_cids:
        empty_res = identify_data_quality_blockers_from_records([])
        empty_res.update({
            "total_scoped_cases": total_scoped_cases,
            "matched_case_count": 0,
            "excluded_by_drg_filter_case_count": excluded_by_drg_filter_case_count,
            "unmatched_case_count": unmatched_case_count,
            "unmatched_case_notice": (
                f"基础病例范围共 {total_scoped_cases} 例：匹配当前 DRG 筛选范围 0 例，"
                f"不属于当前 DRG 筛选范围 {excluded_by_drg_filter_case_count} 例，"
                f"真正无当前有效分组（未匹配）{unmatched_case_count} 例。"
            ),
        })
        return empty_res

    profiles = {
        p.case_id: p
        for p in db.query(DrgIntelClinicalProfile).filter(DrgIntelClinicalProfile.case_id.in_(matched_cids)).all()
    }
    settlements = {
        s.case_id: s
        for s in db.query(DrgIntelSettlement).filter(DrgIntelSettlement.case_id.in_(matched_cids)).all()
    }
    expense_items_by_case: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for it in db.query(DrgIntelExpenseItem).filter(DrgIntelExpenseItem.case_id.in_(matched_cids)).all():
        expense_items_by_case[it.case_id].append({
            "id": it.id,
            "category_id": it.category_id,
            "is_unclassified": it.is_unclassified,
        })

    records: list[dict[str, Any]] = []
    for c in matched_cases:
        gp = all_current_grouping_by_case[c.id]
        g = group_by_id[gp.drg_group_id]
        p = profiles.get(c.id)
        s = settlements.get(c.id)
        records.append({
            "case_id": c.id,
            "drg_version": g.drg_version,
            "drg_code": g.drg_code,
            "drg_name": g.drg_name,
            "is_surgical_group": g.is_surgical,
            "complication_level": p.complication_level if p else None,
            "surgery_complexity": p.surgery_complexity if p else None,
            "settlement_status": s.settlement_status if s else None,
            "drg_payable": s.drg_payable if s else None,
            "actual_total_cost": s.actual_total_cost if s else None,
            "department_id": c.department_id,
            "department_name": dept_map.get(c.department_id),
            "expense_items": expense_items_by_case[c.id],
        })

    result = identify_data_quality_blockers_from_records(records)
    result.update({
        "total_scoped_cases": total_scoped_cases,
        "matched_case_count": len(matched_cases),
        "excluded_by_drg_filter_case_count": excluded_by_drg_filter_case_count,
        "unmatched_case_count": unmatched_case_count,
        "unmatched_case_notice": (
            f"基础病例范围共 {total_scoped_cases} 例：匹配当前 DRG 筛选范围 {len(matched_cases)} 例，"
            f"不属于当前 DRG 筛选范围 {excluded_by_drg_filter_case_count} 例，"
            f"真正无当前有效分组（未匹配）{unmatched_case_count} 例。"
        ),
    })
    return result


# =============================================================================
# Task 04.2.5 Stage D: Unified Opportunities Overview Orchestration (A / B / C1 / C2)
# =============================================================================


def _dec_str(val: Any) -> Optional[str]:
    if val is None:
        return None
    d = val if isinstance(val, Decimal) else Decimal(str(val))
    return str(d.quantize(TWO_PLACES, rounding=ROUND_HALF_UP))


def _serialize_stage_b_item(item: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in item.items() if not k.startswith("_raw_") and not k.endswith("_raw")}
    out["high_complexity_ratio_pct"] = _dec_str(item.get("high_complexity_ratio_pct_raw"))
    out["settled_balance"] = _dec_str(item.get("settled_balance_raw"))
    return out


def _serialize_stage_a_item(item: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in item.items() if not k.startswith("_raw_") and not k.endswith("_raw")}
    out["priority_score"] = _dec_str(out.get("priority_score"))
    out["reference_gap_amount"] = _dec_str(out.get("reference_gap_amount"))
    out["positive_concentration_pct"] = _dec_str(out.get("positive_concentration_pct"))
    return out


def _collect_stratum_case_metadata(
    db: Session,
    month: Optional[str] = None,
    department_id: Optional[int] = None,
    drg_version: Optional[str] = None,
    drg_code: Optional[str] = None,
) -> dict[str, dict[str, list[Any]]]:
    """
    只读收集每个 comparison_stratum_key 内可比病例的 quality_complete_flags 与科室归属信息，
    供 Stage A 评分器使用（与 Task 04.2.4 分层口径严格一致）。
    """
    dept_map = {d.id: d.name for d in db.query(Department).all()}
    q_groups = db.query(DrgIntelGroup)
    if department_id is not None:
        q_groups = q_groups.filter(DrgIntelGroup.department_id == department_id)
    if drg_version:
        q_groups = q_groups.filter(DrgIntelGroup.drg_version == drg_version)
    if drg_code:
        q_groups = q_groups.filter(DrgIntelGroup.drg_code == drg_code)
    group_by_id = {g.id: g for g in q_groups.all()}

    q_cases = db.query(DrgIntelCase)
    if department_id is not None:
        q_cases = q_cases.filter(DrgIntelCase.department_id == department_id)
    if month:
        q_cases = q_cases.filter(DrgIntelCase.month_key == month)
    cases = q_cases.all()
    cids = [c.id for c in cases]
    if not cids or not group_by_id:
        return {}

    groupings = (
        db.query(DrgIntelCaseGrouping)
        .filter(
            DrgIntelCaseGrouping.is_current == True,  # noqa: E712
            DrgIntelCaseGrouping.case_id.in_(cids),
            DrgIntelCaseGrouping.drg_group_id.in_(list(group_by_id.keys())),
        )
        .all()
    )
    grouping_by_case = _build_unique_current_grouping_map(groupings)
    matched_cases = [c for c in cases if c.id in grouping_by_case]
    matched_cids = [c.id for c in matched_cases]
    if not matched_cids:
        return {}

    profiles = {
        p.case_id: p
        for p in db.query(DrgIntelClinicalProfile).filter(DrgIntelClinicalProfile.case_id.in_(matched_cids)).all()
    }
    settlements = {
        s.case_id: s
        for s in db.query(DrgIntelSettlement).filter(DrgIntelSettlement.case_id.in_(matched_cids)).all()
    }

    meta_by_stratum: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "quality_complete_flags": [],
            "department_ids": [],
            "department_names": [],
            "incomplete_department_case_count": 0,
        }
    )
    for c in matched_cases:
        gp = grouping_by_case[c.id]
        g = group_by_id[gp.drg_group_id]
        p = profiles.get(c.id)
        s = settlements.get(c.id)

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
        if st not in ("directly_comparable", "preliminary_comparable"):
            continue
        skey = comp_res["comparison_stratum_key"]
        if not skey or not s or s.actual_total_cost is None or s.drg_payable is None or s.drg_balance is None:
            continue

        meta_by_stratum[skey]["quality_complete_flags"].append(
            bool(p.quality_data_complete) if p is not None else False
        )
        dname = dept_map.get(c.department_id)
        if c.department_id is None or not dname or not str(dname).strip():
            meta_by_stratum[skey]["incomplete_department_case_count"] += 1
        else:
            meta_by_stratum[skey]["department_ids"].append(c.department_id)
            meta_by_stratum[skey]["department_names"].append(dname)

    return meta_by_stratum


def build_opportunities_overview(
    db: Session,
    month: Optional[str] = None,
    department_id: Optional[int] = None,
    drg_version: Optional[str] = None,
    drg_code: Optional[str] = None,
) -> dict[str, Any]:
    """
    Task 04.2.5 Stage D 统一编排层：只读调用 Stage A/B/C 与 C2（样本不足），
    fail-fast 暴露模块异常，不修改 Stage A/B/C 识别算法，不泄露内部 *_raw 字段。
    """
    if department_id is None:
        query_dept_scope = "all_hospital"
        query_dept_ids: list[int] = []
        query_dept_names: list[str] = []
    else:
        dept = db.get(Department, department_id)
        query_dept_scope = "single_department"
        query_dept_ids = [department_id]
        query_dept_names = [dept.name] if dept else []

    # 1. Stage A & C2 (from Task 04.2.4 include_raw_decimals=True)
    variance_ov = build_cost_variance_overview(
        db=db,
        month=month,
        department_id=department_id,
        drg_version=drg_version,
        drg_code=drg_code,
        only_sufficient_sample=False,
        include_raw_decimals=True,
    )
    stratum_meta = _collect_stratum_case_metadata(
        db=db,
        month=month,
        department_id=department_id,
        drg_version=drg_version,
        drg_code=drg_code,
    )

    class_a_raw: list[dict[str, Any]] = []
    c2_items: list[dict[str, Any]] = []

    for diag in variance_ov["strata_diagnostics"]:
        skey = diag["comparison_stratum_key"]
        meta = stratum_meta.get(skey) or {
            "quality_complete_flags": [False] * diag["valid_sample_size"],
            "department_ids": [],
            "department_names": [],
            "incomplete_department_case_count": 0,
        }
        if not diag["sample_sufficient"]:
            c2_dept_attr = _resolve_department_attribution(meta["department_ids"], meta["department_names"])
            if meta.get("incomplete_department_case_count", 0) > 0:
                c2_dept_attr = {
                    "department_scope": "unknown",
                    "department_ids": [],
                    "department_names": [],
                    "department_id": None,
                    "department_name": None,
                }
            c2_items.append({
                "issue_category": "insufficient_evaluation_sample",
                "comparison_stratum_key": skey,
                "drg_version": diag["drg_version"],
                "drg_code": diag["drg_code"],
                "drg_name": diag["drg_name"],
                **c2_dept_attr,
                "incomplete_department_case_count": meta.get("incomplete_department_case_count", 0),
                "valid_sample_size": diag["valid_sample_size"],
                "min_sample_threshold": MIN_VARIANCE_SAMPLE,
                "conclusion_status": diag["conclusion_status"],
            })
            continue

        opp = score_stratum_from_variance_result(
            stratum_diag=diag,
            quality_complete_flags=meta["quality_complete_flags"],
            department_ids=meta["department_ids"],
            department_names=meta["department_names"],
        )
        if opp is not None:
            class_a_raw.append(opp)

    ranked_a, partial_a = rank_class_a_opportunities(class_a_raw)
    ranked_a_ser = [_serialize_stage_a_item(o) for o in ranked_a]
    partial_a_ser = [_serialize_stage_a_item(o) for o in partial_a]

    # 2. Stage B (high_complexity_pressure)
    stage_b_res = identify_high_complexity_pressure(
        db=db,
        month=month,
        department_id=department_id,
        drg_version=drg_version,
        drg_code=drg_code,
    )
    b_items = [_serialize_stage_b_item(o) for o in stage_b_res["opportunities"]]

    # 3. Stage C1 (data_quality_blocker)
    stage_c_res = identify_data_quality_blockers(
        db=db,
        month=month,
        department_id=department_id,
        drg_version=drg_version,
        drg_code=drg_code,
    )
    c1_items = stage_c_res["blocked_groups"]

    return {
        "policy": "DEMO_ONLY",
        "policy_meta": dict(DEMO_POLICY_META),
        "filters": {
            "month": month,
            "department_id": department_id,
            "drg_version": drg_version,
            "drg_code": drg_code,
        },
        "department_scope": query_dept_scope,
        "department_ids": query_dept_ids,
        "department_names": query_dept_names,
        "rule_versions": {
            "comparable_cost_opportunity": SCORE_RULE_VERSION,
            "high_complexity_pressure": STAGE_B_RULE_VERSION,
            "data_quality_blocker": STAGE_C_RULE_VERSION,
            "insufficient_evaluation_sample": COST_VARIANCE_RULE_VERSION,
        },
        "opportunities": {
            "comparable_cost_opportunity": {
                "status": "success" if (ranked_a_ser or partial_a_ser) else "empty",
                "items": ranked_a_ser,
                "partial_items": partial_a_ser,
                "count": len(ranked_a_ser),
                "partial_count": len(partial_a_ser),
                "rule_version": SCORE_RULE_VERSION,
            },
            "high_complexity_pressure": {
                "status": "success" if b_items else "empty",
                "items": b_items,
                "count": len(b_items),
                "rule_version": STAGE_B_RULE_VERSION,
            },
            "data_quality_blocker": {
                "status": "success" if c1_items else "empty",
                "items": c1_items,
                "count": len(c1_items),
                "summary": stage_c_res["summary"],
                "rule_version": STAGE_C_RULE_VERSION,
            },
            "insufficient_evaluation_sample": {
                "status": "success" if c2_items else "empty",
                "items": c2_items,
                "count": len(c2_items),
                "rule_version": COST_VARIANCE_RULE_VERSION,
            },
        },
    }
