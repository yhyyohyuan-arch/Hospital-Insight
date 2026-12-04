from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional, Sequence

from app.modules.drg_intelligence.calculations import TWO_PLACES, ZERO, calc_completeness_pct, to_decimal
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
