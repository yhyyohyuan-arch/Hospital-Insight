from collections import Counter
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models.tables import Department
from app.modules.drg_intelligence.calculations import ZERO, calc_completeness_pct, to_decimal
from app.modules.drg_intelligence.complexity_service import (
    COMPLEXITY_RULE_VERSION,
    VALID_COMPLICATION_LEVELS,
    VALID_SURGERY_COMPLEXITIES,
    classify_case_complexity,
)
from app.modules.drg_intelligence.models import (
    DrgIntelCase,
    DrgIntelCaseGrouping,
    DrgIntelClinicalProfile,
    DrgIntelGroup,
    DrgIntelSettlement,
)
from app.modules.drg_intelligence.seed_synthetic import DRG_VERSION

COMPARABILITY_RULE_VERSION = "demo_comparability_v1.0"
MIN_HETEROGENEITY_SAMPLE = 5

VALID_COMPARABILITY_STATUSES = (
    "directly_comparable",
    "preliminary_comparable",
    "requires_risk_adjustment",
    "undetermined",
)

COMPARABILITY_LABELS = {
    "directly_comparable": "可直接比较（低复杂度同组）",
    "preliminary_comparable": "初步直接比较（中复杂度同结构）",
    "requires_risk_adjustment": "需要风险调整（高复杂度）",
    "undetermined": "暂时无法判断",
}

VALID_HETEROGENEITY_LEVELS = ("high", "medium", "low", "insufficient_sample")

HETEROGENEITY_LABELS = {
    "high": "高异质性",
    "medium": "中异质性",
    "low": "低异质性",
    "insufficient_sample": "有效样本不足",
}

DEMO_POLICY_META = {
    "is_demo": True,
    "grouping_scheme": DRG_VERSION,
    "policy_status": "DEMO_ONLY",
    "policy_disclaimer": "本模块基于模拟数据（DEMO_ONLY）与演示规则生成病例可比性与病组异质性标记，不构成临床风险评分；当前尚未接入经验证的风险调整模型，高复杂度病例仅标记需要风险调整，绝不代表已完成风险调整。",
}


def build_comparison_stratum_key(
    drg_version: Optional[str],
    drg_code: Optional[str],
    complication_level: Optional[str],
    surgery_complexity: Optional[str],
) -> tuple[Optional[str], Optional[str]]:
    """
    构建比较分层键: drg_version|drg_code|complication_level|surgery_complexity
    空值或非法枚举值不得静默替换，返回 (None, anomaly_reason)。
    """
    ver = str(drg_version).strip() if drg_version is not None else ""
    code = str(drg_code).strip() if drg_code is not None else ""
    comp = str(complication_level).strip() if complication_level is not None else ""
    surg = str(surgery_complexity).strip() if surgery_complexity is not None else ""

    missing = []
    if not ver:
        missing.append("drg_version")
    if not code:
        missing.append("drg_code")
    if not comp:
        missing.append("complication_level")
    if not surg:
        missing.append("surgery_complexity")
    if missing:
        return None, f"missing_stratum_field:{','.join(missing)}"

    if comp not in VALID_COMPLICATION_LEVELS:
        return None, f"invalid_enum_value:complication_level={comp}"
    if surg not in VALID_SURGERY_COMPLEXITIES:
        return None, f"invalid_enum_value:surgery_complexity={surg}"

    return f"{ver}|{code}|{comp}|{surg}", None


def classify_case_comparability(
    settlement_status: Optional[str],
    drg_payable: Optional[Decimal],
    drg_version: Optional[str],
    drg_code: Optional[str],
    complexity_tier: Optional[str],
    complication_level: Optional[str],
    surgery_complexity: Optional[str],
    complexity_rule_version: str = COMPLEXITY_RULE_VERSION,
    complexity_anomaly_reason: Optional[str] = None,
) -> dict[str, Any]:
    """
    确定性病例级可比性判定（不依赖病组异质性，不修改原始病例）。
    严格优先级：
      1. 未结算 -> undetermined
      2. 医保支付金额缺失或为 0 -> undetermined
      3. 复杂程度为 undetermined -> undetermined
      4. 高复杂程度 -> requires_risk_adjustment（可生成描述性分层键，但无直接可比资格）
      5. 低复杂程度 -> directly_comparable（同 DRG 版本与编码 + 低复杂度分层键）
      6. 中复杂程度 -> preliminary_comparable（同 DRG 版本、编码、并发症等级、手术复杂程度）
      7. 其他 -> undetermined
    """
    stratum_key, stratum_anomaly = build_comparison_stratum_key(
        drg_version=drg_version,
        drg_code=drg_code,
        complication_level=complication_level,
        surgery_complexity=surgery_complexity,
    )
    payable_d = to_decimal(drg_payable)

    def _result(status: str, reason: str, anomaly: Optional[str], key: Optional[str]) -> dict[str, Any]:
        return {
            "comparability_status": status,
            "comparability_label": COMPARABILITY_LABELS[status],
            "comparability_reason": reason,
            "comparison_stratum_key": key,
            "complexity_rule_version": complexity_rule_version,
            "data_anomaly_reason": anomaly,
        }

    # 1. 未结算病例
    if settlement_status != "settled":
        return _result(
            "undetermined",
            f"病例结算状态为 {settlement_status or 'missing'}（未结算），暂不可直接比较。",
            f"unsettled_case:{settlement_status or 'missing'}",
            None,
        )

    # 2. 医保支付金额缺失或为零
    if payable_d is None or payable_d <= ZERO:
        anom = "missing_drg_payable" if payable_d is None else "zero_or_non_positive_drg_payable"
        return _result(
            "undetermined",
            "医保 DRG 拨付金额缺失或等于 0，暂不可直接比较。",
            anom,
            None,
        )

    # 3. 复杂程度为 undetermined
    if complexity_tier == "undetermined" or not complexity_tier:
        return _result(
            "undetermined",
            "病例复杂程度特征分层为无法判断，暂不可直接比较。",
            complexity_anomaly_reason or "complexity_undetermined",
            None,
        )

    # 分层键字段缺失或非法枚举
    if stratum_key is None:
        return _result(
            "undetermined",
            f"比较分层键构造失败（{stratum_anomaly}），暂不可直接比较。",
            stratum_anomaly,
            None,
        )

    # 4. 高复杂程度 -> requires_risk_adjustment（可保留描述性分层键，不得获得直接可比资格）
    if complexity_tier == "high":
        return _result(
            "requires_risk_adjustment",
            "高复杂度特征病例不可与中低复杂度病例直接混比；当前尚未接入经验证的风险调整模型，仅标记需要风险调整，未完成风险调整。",
            None,
            stratum_key,
        )

    # 5. 低复杂程度 -> directly_comparable
    if complexity_tier == "low":
        return _result(
            "directly_comparable",
            f"结算完整且命中低复杂度特征，仅允许在相同 DRG 版本与编码（{stratum_key}）内进行初步直接比较（不代表完成临床风险调整）。",
            None,
            stratum_key,
        )

    # 6. 中复杂程度 -> preliminary_comparable
    if complexity_tier == "medium":
        return _result(
            "preliminary_comparable",
            f"结算完整且命中中复杂度特征，仅允许在 DRG 版本、编码、并发症等级及手术复杂程度完全一致的分层（{stratum_key}）内进行初步直接比较（不代表完成临床风险调整）。",
            None,
            stratum_key,
        )

    # 7. 其他兜底
    return _result(
        "undetermined",
        f"未识别的复杂程度分层值（{complexity_tier}），按兜底规则判为暂时无法判断。",
        f"unsupported_complexity_tier:{complexity_tier}",
        None,
    )


def can_cases_compare_directly(case_a: dict[str, Any], case_b: dict[str, Any]) -> tuple[bool, str]:
    """判断两例已判定的病例之间是否允许直接/初步比较（基于状态与 comparison_stratum_key）。"""
    st_a = case_a.get("comparability_status")
    st_b = case_b.get("comparability_status")
    k_a = case_a.get("comparison_stratum_key")
    k_b = case_b.get("comparison_stratum_key")

    if st_a not in ("directly_comparable", "preliminary_comparable") or st_b not in ("directly_comparable", "preliminary_comparable"):
        return False, "存在未判定或需要风险调整的病例，禁止直接比较。"
    if st_a != st_b:
        return False, "不同复杂程度分层（低/中）禁止直接混合比较。"
    if not k_a or not k_b or k_a != k_b:
        return False, "DRG 版本、编码或临床特征分层键不一致，禁止直接比较。"
    return True, f"同分层键（{k_a}）匹配，允许当前演示口径下的初步直接比较。"


def classify_group_heterogeneity(
    high_count: int,
    medium_count: int,
    low_count: int,
    undetermined_count: int,
) -> dict[str, Any]:
    """
    DRG 组级结构异质性判定（独立于病例级可比性）。
    分母严格为 valid_sample = high + medium + low（排除 undetermined）。
    """
    valid_n = high_count + medium_count + low_count
    total_n = valid_n + undetermined_count

    high_pct = calc_completeness_pct(high_count, valid_n) if valid_n > 0 else None
    medium_pct = calc_completeness_pct(medium_count, valid_n) if valid_n > 0 else None
    low_pct = calc_completeness_pct(low_count, valid_n) if valid_n > 0 else None
    undetermined_pct = calc_completeness_pct(undetermined_count, total_n) if total_n > 0 else None

    if valid_n < MIN_HETEROGENEITY_SAMPLE:
        level = "insufficient_sample"
        basis = f"有效分层样本量为 {valid_n} 例（< {MIN_HETEROGENEITY_SAMPLE} 例，已排除 {undetermined_count} 例未判定），不输出稳定异质性结论。"
    else:
        present_tiers = sum(1 for c in (high_count, medium_count, low_count) if c > 0)
        max_pct = max(high_pct or 0.0, medium_pct or 0.0, low_pct or 0.0)

        # 严格优先级：高异质性 -> 低异质性（单层或主层 >= 85%） -> 中异质性（>= 2 层且未达高/低）
        if (high_count > 0 and low_count > 0 and (high_pct or 0.0) >= 15.0) or (
            present_tiers == 3 and max_pct < 60.0
        ):
            level = "high"
            if high_count > 0 and low_count > 0 and (high_pct or 0.0) >= 15.0:
                basis = f"高与低复杂度均存在且高复杂度占比 {high_pct}% ≥ 15%（有效样本 {valid_n} 例），判为高异质性。"
            else:
                basis = f"高/中/低三种有效复杂度均存在且最大类别占比 {max_pct}% < 60%（有效样本 {valid_n} 例），判为高异质性。"
        elif present_tiers == 1 or max_pct >= 85.0:
            level = "low"
            if present_tiers == 1:
                basis = f"组内仅存在 1 种有效复杂程度（有效样本 {valid_n} 例），判为低异质性。"
            else:
                basis = f"最大有效复杂程度占比 {max_pct}% ≥ 85%（有效样本 {valid_n} 例），判为低异质性。"
        else:
            level = "medium"
            basis = f"组内存在 {present_tiers} 种有效复杂程度（最大占比 {max_pct}%，有效样本 {valid_n} 例），未达高异质性门槛，判为中异质性。"

    return {
        "valid_sample_size": valid_n,
        "total_cases": total_n,
        "high_count": high_count,
        "high_pct": high_pct,
        "medium_count": medium_count,
        "medium_pct": medium_pct,
        "low_count": low_count,
        "low_pct": low_pct,
        "undetermined_count": undetermined_count,
        "undetermined_pct": undetermined_pct,
        "heterogeneity_level": level,
        "heterogeneity_label": HETEROGENEITY_LABELS[level],
        "heterogeneity_basis": basis,
    }


def build_comparability_overview(
    db: Session,
    month: Optional[str] = None,
    department_id: Optional[int] = None,
    drg_version: Optional[str] = None,
    drg_code: Optional[str] = None,
    comparability_status: Optional[str] = None,
    heterogeneity_level: Optional[str] = None,
) -> dict[str, Any]:
    dept_map = {d.id: d for d in db.query(Department).all()}
    all_versions = sorted({r[0] for r in db.query(DrgIntelGroup.drg_version).distinct().all() if r[0]})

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
        {
            p.case_id: p
            for p in db.query(DrgIntelClinicalProfile)
            .filter(DrgIntelClinicalProfile.case_id.in_(active_cids))
            .all()
        }
        if active_cids
        else {}
    )
    settlements = (
        {
            s.case_id: s
            for s in db.query(DrgIntelSettlement)
            .filter(DrgIntelSettlement.case_id.in_(active_cids))
            .all()
        }
        if active_cids
        else {}
    )

    # First pass: evaluate complexity & comparability per case, and aggregate group complexity counts
    raw_case_records: list[dict[str, Any]] = []
    grp_tier_counts: dict[int, Counter] = {g.id: Counter() for g in groups}

    for c in active_cases:
        gp = grouping_by_case[c.id]
        g = group_by_id[gp.drg_group_id]
        p = profiles.get(c.id)
        s = settlements.get(c.id)
        dept = dept_map.get(c.department_id)

        comp_tier, comp_basis, comp_anom = classify_case_complexity(
            complication_level=p.complication_level if p else None,
            surgery_complexity=p.surgery_complexity if p else None,
            is_surgical_group=g.is_surgical,
        )
        grp_tier_counts[g.id][comp_tier] += 1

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

        raw_case_records.append({
            "case_id": c.id,
            "case_uid": c.case_uid,
            "month_key": c.month_key,
            "department_id": c.department_id,
            "department_name": dept.name if dept else "",
            "drg_group_id": g.id,
            "drg_version": g.drg_version,
            "drg_code": g.drg_code,
            "drg_name": g.drg_name,
            "settlement_status": s.settlement_status if s else "missing",
            "complication_level": p.complication_level if p else None,
            "surgery_complexity": p.surgery_complexity if p else None,
            "complexity_tier": comp_tier,
            "complexity_basis": comp_basis,
            **comp_res,
        })

    # Compute DRG group-level heterogeneity independently
    group_heterogeneity_list: list[dict[str, Any]] = []
    allowed_group_ids: set[int] = set()
    for g in groups:
        cnts = grp_tier_counts[g.id]
        if sum(cnts.values()) == 0:
            continue
        het = classify_group_heterogeneity(
            high_count=cnts.get("high", 0),
            medium_count=cnts.get("medium", 0),
            low_count=cnts.get("low", 0),
            undetermined_count=cnts.get("undetermined", 0),
        )
        if heterogeneity_level and het["heterogeneity_level"] != heterogeneity_level:
            continue
        allowed_group_ids.add(g.id)
        dept = dept_map.get(g.department_id)
        group_heterogeneity_list.append({
            "drg_group_id": g.id,
            "drg_version": g.drg_version,
            "drg_code": g.drg_code,
            "drg_name": g.drg_name,
            "department_id": g.department_id,
            "department_name": dept.name if dept else "",
            **het,
        })

    # Filter cases by heterogeneity_level (if requested) and comparability_status (if requested)
    filtered_cases = [
        r for r in raw_case_records
        if (not heterogeneity_level or r["drg_group_id"] in allowed_group_ids)
        and (not comparability_status or r["comparability_status"] == comparability_status)
    ]

    # Summaries
    comp_counter: Counter = Counter(r["comparability_status"] for r in filtered_cases)
    total_cases = len(filtered_cases)
    comparability_summary = {
        "directly_comparable": comp_counter.get("directly_comparable", 0),
        "preliminary_comparable": comp_counter.get("preliminary_comparable", 0),
        "requires_risk_adjustment": comp_counter.get("requires_risk_adjustment", 0),
        "undetermined": comp_counter.get("undetermined", 0),
        "total": total_cases,
        "distribution": [
            {
                "status": st,
                "label": COMPARABILITY_LABELS[st],
                "count": comp_counter.get(st, 0),
                "ratio_pct": calc_completeness_pct(comp_counter.get(st, 0), total_cases) if total_cases > 0 else None,
            }
            for st in VALID_COMPARABILITY_STATUSES
        ],
    }

    het_counter: Counter = Counter(g["heterogeneity_level"] for g in group_heterogeneity_list)
    total_groups = len(group_heterogeneity_list)
    heterogeneity_summary = {
        "high": het_counter.get("high", 0),
        "medium": het_counter.get("medium", 0),
        "low": het_counter.get("low", 0),
        "insufficient_sample": het_counter.get("insufficient_sample", 0),
        "total_groups": total_groups,
        "distribution": [
            {
                "level": lv,
                "label": HETEROGENEITY_LABELS[lv],
                "count": het_counter.get(lv, 0),
                "ratio_pct": calc_completeness_pct(het_counter.get(lv, 0), total_groups) if total_groups > 0 else None,
            }
            for lv in VALID_HETEROGENEITY_LEVELS
        ],
    }

    return {
        **DEMO_POLICY_META,
        "stage": "Task 04.2.3",
        "comparability_rule_version": COMPARABILITY_RULE_VERSION,
        "complexity_rule_version": COMPLEXITY_RULE_VERSION,
        "filters": {
            "month": month,
            "department_id": department_id,
            "drg_version": drg_version or DRG_VERSION,
            "drg_code": drg_code,
            "comparability_status": comparability_status,
            "heterogeneity_level": heterogeneity_level,
        },
        "versions_available": all_versions,
        "months_available": months_available,
        "total_cases": total_cases,
        "comparability_summary": comparability_summary,
        "heterogeneity_summary": heterogeneity_summary,
        "group_heterogeneity": group_heterogeneity_list,
        "cases": filtered_cases,
        "boundary_notice": "病例级可比性与 DRG 组级异质性相互独立：高异质性病组仅提示整组均次指标不宜直接横向对比，不自动否定该组内低复杂度或同结构中复杂度病例的同层初步比较资格；当前无经验证的风险调整模型。",
    }
