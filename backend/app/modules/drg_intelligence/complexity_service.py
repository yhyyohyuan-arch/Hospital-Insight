from collections import Counter
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models.tables import Department
from app.modules.drg_intelligence.calculations import calc_completeness_pct
from app.modules.drg_intelligence.models import (
    DrgIntelCase,
    DrgIntelCaseGrouping,
    DrgIntelClinicalProfile,
    DrgIntelGroup,
)
from app.modules.drg_intelligence.seed_synthetic import DRG_VERSION

COMPLEXITY_RULE_VERSION = "demo_complexity_v1.1"
COMPLEXITY_BUSINESS_NAME = "病例复杂程度特征分层（演示规则）"

VALID_COMPLICATION_LEVELS = {"无", "一般并发症", "严重并发症"}
VALID_SURGERY_COMPLEXITIES = {"无手术", "常规手术", "复杂手术"}
VALID_COMPLEXITY_TIERS = ("high", "medium", "low", "undetermined")

TIER_LABELS = {
    "high": "高复杂度特征",
    "medium": "中复杂度特征",
    "low": "低复杂度特征",
    "undetermined": "无法判断",
}

DEMO_POLICY_META = {
    "is_demo": True,
    "grouping_scheme": DRG_VERSION,
    "policy_status": "DEMO_ONLY",
    "policy_disclaimer": "本模块为基于模拟数据的确定性特征归类，不构成临床风险评分，也不代表已经完成风险调整；不得将高复杂度特征直接解释为医疗质量差、医疗行为异常或不合理收费。",
}


def classify_case_complexity(
    complication_level: Optional[str],
    surgery_complexity: Optional[str],
    is_surgical_group: Optional[bool] = None,
) -> tuple[str, str, Optional[str]]:
    """
    纯函数确定性分层器（demo_complexity_v1.1）。
    仅使用 complication_level、surgery_complexity 及病组 is_surgical 属性；
    严禁使用年龄、性别、住院日、医保类型或其他诊断记录。
    返回: (complexity_tier, complexity_basis, data_anomaly_reason)
    """
    comp = str(complication_level).strip() if complication_level is not None else ""
    surg = str(surgery_complexity).strip() if surgery_complexity is not None else ""

    # 1. 任一关键字段缺失 -> undetermined
    missing_fields = []
    if not comp:
        missing_fields.append("complication_level")
    if not surg:
        missing_fields.append("surgery_complexity")
    if missing_fields:
        joined = ",".join(missing_fields)
        return (
            "undetermined",
            f"关键临床特征字段（{joined}）缺失，无法进行复杂程度特征分层。",
            f"missing_required_field:{joined}",
        )

    # 2. 任一字段不属于合法枚举 -> undetermined
    if comp not in VALID_COMPLICATION_LEVELS:
        return (
            "undetermined",
            f"并发症等级字段存在未知或非法枚举值（{comp}），禁止默认归入“无”。",
            f"invalid_enum_value:complication_level={comp}",
        )
    if surg not in VALID_SURGERY_COMPLEXITIES:
        return (
            "undetermined",
            f"手术复杂程度字段存在未知或非法枚举值（{surg}），禁止默认归入“无手术”。",
            f"invalid_enum_value:surgery_complexity={surg}",
        )

    # 3. 与 DRG 病组手术属性存在不支持的组合 -> undetermined
    if is_surgical_group is False and surg != "无手术":
        return (
            "undetermined",
            f"非手术 DRG 病组出现手术特征（{surg}），存在不支持的字段组合。",
            f"unsupported_combination:non_surgical_group_with_{surg}",
        )
    if is_surgical_group is True and surg == "无手术":
        return (
            "undetermined",
            "手术 DRG 病组标注为“无手术”，存在不支持的字段组合。",
            "unsupported_combination:surgical_group_with_无手术",
        )

    # 4. 严重并发症或复杂手术 -> high
    if comp == "严重并发症" or surg == "复杂手术":
        reasons = []
        if comp == "严重并发症":
            reasons.append("存在严重并发症")
        if surg == "复杂手术":
            reasons.append("存在复杂手术")
        return (
            "high",
            f"命中高复杂度特征：{'且'.join(reasons)}。",
            None,
        )

    # 5. 一般并发症或常规手术 -> medium
    if comp == "一般并发症" or surg == "常规手术":
        reasons = []
        if comp == "一般并发症":
            reasons.append("存在一般并发症")
        if surg == "常规手术":
            reasons.append("存在常规手术")
        return (
            "medium",
            f"命中中复杂度特征：{'且'.join(reasons)}（无严重并发症及复杂手术）。",
            None,
        )

    # 6. 无并发症且无手术 -> low
    if comp == "无" and surg == "无手术":
        return (
            "low",
            "命中低复杂度特征：无并发症且无手术。",
            None,
        )

    # 兜底：无法匹配任何规则时必须返回 undetermined，禁止默认归入 low
    return (
        "undetermined",
        "未命中任何已定义特征分层规则，按兜底原则判为无法判断。",
        f"unsupported_combination:{comp}|{surg}",
    )


def build_complexity_overview(
    db: Session,
    month: Optional[str] = None,
    department_id: Optional[int] = None,
    drg_version: Optional[str] = None,
    drg_code: Optional[str] = None,
    complexity_tier: Optional[str] = None,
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

    tier_counter: Counter = Counter()
    anomaly_counter: Counter = Counter()
    grp_rollups: dict[int, dict[str, Any]] = {}
    dept_rollups: dict[int, dict[str, Any]] = {}
    case_records: list[dict[str, Any]] = []

    for c in active_cases:
        gp = grouping_by_case[c.id]
        g = group_by_id[gp.drg_group_id]
        p = profiles.get(c.id)
        dept = dept_map.get(c.department_id)

        tier, basis, anomaly = classify_case_complexity(
            complication_level=p.complication_level if p else None,
            surgery_complexity=p.surgery_complexity if p else None,
            is_surgical_group=g.is_surgical,
        )

        if complexity_tier and tier != complexity_tier:
            continue

        tier_counter[tier] += 1
        if anomaly:
            anomaly_counter[anomaly] += 1

        if g.id not in grp_rollups:
            grp_rollups[g.id] = {
                "drg_group_id": g.id,
                "drg_code": g.drg_code,
                "drg_name": g.drg_name,
                "drg_version": g.drg_version,
                "department_id": g.department_id,
                "department_name": dept.name if dept else "",
                "total": 0,
                "high": 0,
                "medium": 0,
                "low": 0,
                "undetermined": 0,
            }
        grp_rollups[g.id]["total"] += 1
        grp_rollups[g.id][tier] += 1

        if c.department_id not in dept_rollups:
            dept_rollups[c.department_id] = {
                "department_id": c.department_id,
                "department_name": dept.name if dept else "",
                "total": 0,
                "high": 0,
                "medium": 0,
                "low": 0,
                "undetermined": 0,
            }
        dept_rollups[c.department_id]["total"] += 1
        dept_rollups[c.department_id][tier] += 1

        case_records.append({
            "case_id": c.id,
            "case_uid": c.case_uid,
            "month_key": c.month_key,
            "department_id": c.department_id,
            "department_name": dept.name if dept else "",
            "drg_version": g.drg_version,
            "drg_code": g.drg_code,
            "drg_name": g.drg_name,
            "complication_level": p.complication_level if p else None,
            "surgery_complexity": p.surgery_complexity if p else None,
            "complexity_rule_version": COMPLEXITY_RULE_VERSION,
            "complexity_tier": tier,
            "complexity_tier_label": TIER_LABELS[tier],
            "complexity_basis": basis,
            "data_anomaly_reason": anomaly,
        })

    total = len(case_records)
    tier_summary = {
        "high": tier_counter.get("high", 0),
        "medium": tier_counter.get("medium", 0),
        "low": tier_counter.get("low", 0),
        "undetermined": tier_counter.get("undetermined", 0),
        "total": total,
        "distribution": [
            {
                "tier": t,
                "label": TIER_LABELS[t],
                "count": tier_counter.get(t, 0),
                "ratio_pct": calc_completeness_pct(tier_counter.get(t, 0), total) if total > 0 else None,
            }
            for t in VALID_COMPLEXITY_TIERS
        ],
    }

    anomaly_distribution = [
        {"reason": reason, "count": cnt, "ratio_pct": calc_completeness_pct(cnt, total) if total > 0 else None}
        for reason, cnt in anomaly_counter.most_common()
    ]

    return {
        **DEMO_POLICY_META,
        "stage": "Task 04.2.2",
        "business_name": COMPLEXITY_BUSINESS_NAME,
        "complexity_rule_version": COMPLEXITY_RULE_VERSION,
        "filters": {
            "month": month,
            "department_id": department_id,
            "drg_version": drg_version or DRG_VERSION,
            "drg_code": drg_code,
            "complexity_tier": complexity_tier,
        },
        "versions_available": all_versions,
        "months_available": months_available,
        "total_cases": total,
        "tier_summary": tier_summary,
        "group_distribution": sorted(grp_rollups.values(), key=lambda x: x["drg_code"]),
        "department_distribution": sorted(dept_rollups.values(), key=lambda x: -x["total"]),
        "anomaly_distribution": anomaly_distribution,
        "cases": case_records,
        "rule_specification": {
            "name": COMPLEXITY_BUSINESS_NAME,
            "version": COMPLEXITY_RULE_VERSION,
            "priority_order": [
                "1. 关键字段缺失（complication_level 或 surgery_complexity 为空）→ undetermined",
                "2. 任一字段不属于合法枚举 → undetermined",
                "3. 与 DRG 病组手术属性存在不支持的组合 → undetermined",
                "4. 严重并发症或复杂手术 → high",
                "5. 一般并发症或常规手术 → medium",
                "6. 无并发症且无手术 → low",
            ],
            "limitations": "本模块为基于模拟数据的确定性特征归类，不构成临床风险评分，也不代表已经完成风险调整；年龄、性别、住院日、医保类型及其他诊断记录不参与本规则判定。",
        },
    }
