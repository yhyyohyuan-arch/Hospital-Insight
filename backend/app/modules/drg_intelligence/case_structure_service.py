import json
from collections import Counter, defaultdict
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

DEMO_POLICY_META = {
    "is_demo": True,
    "grouping_scheme": DRG_VERSION,
    "policy_status": "DEMO_ONLY",
    "policy_disclaimer": "该分组版本仅为模拟数据标签，不代表当前地区实际医保政策或有效支付标准；本页面仅展示病例结构客观分布，不构成临床诊断或医疗质量评价。",
}

EXPLICIT_CONFIRMED_NONE_MARKERS = {"无", "明确无", "无其他诊断", "NONE_CONFIRMED"}
VALID_COMPLICATION_LEVELS = ("无", "一般并发症", "严重并发症")
VALID_SURGERY_COMPLEXITIES = ("无手术", "常规手术", "复杂手术")


def classify_other_diags(raw_val: Optional[str]) -> tuple[str, str]:
    """
    严格基于 other_diags 真实内容进行三态分类，严禁将 NULL/空字符串/空数组视为无合并症。
    返回: (status, detail_reason)
      - has_other_diags: 非空且包含至少一项有效诊断
      - confirmed_none: 源数据明确标记无其他诊断
      - unrecorded_unconfirmed: NULL、空字符串、空数组或格式异常/无法解析
    """
    if raw_val is None:
        return "unrecorded_unconfirmed", "null_value"
    s = str(raw_val).strip()
    if not s:
        return "unrecorded_unconfirmed", "empty_string"
    if s in EXPLICIT_CONFIRMED_NONE_MARKERS:
        return "confirmed_none", "explicit_none_marker"
    if s in ("[]", "{}"):
        return "unrecorded_unconfirmed", "empty_collection"
    if s.startswith("[") or s.startswith("{"):
        try:
            parsed = json.loads(s)
        except Exception:
            return "unrecorded_unconfirmed", "invalid_json_format"
        if isinstance(parsed, list):
            valid_items = [str(x).strip() for x in parsed if x is not None and str(x).strip() and str(x).strip() not in EXPLICIT_CONFIRMED_NONE_MARKERS]
            if not parsed:
                return "unrecorded_unconfirmed", "empty_array"
            if valid_items:
                return "has_other_diags", "valid_json_array"
            return "unrecorded_unconfirmed", "array_without_valid_diag"
        if isinstance(parsed, dict):
            if not parsed:
                return "unrecorded_unconfirmed", "empty_object"
            return "unrecorded_unconfirmed", "unsupported_object_format"
        return "unrecorded_unconfirmed", "unsupported_json_type"
    return "has_other_diags", "valid_text_record"


def bucket_age(age: Optional[int]) -> str:
    if age is None:
        return "缺失"
    if age < 18:
        return "<18岁"
    if age <= 44:
        return "18-44岁"
    if age <= 64:
        return "45-64岁"
    if age <= 74:
        return "65-74岁"
    return "≥75岁"


def bucket_los(los_days: Optional[int]) -> str:
    if los_days is None:
        return "缺失"
    if los_days <= 5:
        return "≤5天"
    if los_days <= 10:
        return "6-10天"
    if los_days <= 15:
        return "11-15天"
    return ">15天"


def _dist_list(counter: Counter, ordered_keys: list[str], total: int) -> list[dict[str, Any]]:
    res = []
    seen = set()
    for k in ordered_keys:
        seen.add(k)
        cnt = counter.get(k, 0)
        res.append({
            "label": k,
            "count": cnt,
            "ratio_pct": calc_completeness_pct(cnt, total) if total > 0 else None,
        })
    for k, cnt in counter.items():
        if k not in seen and cnt > 0:
            res.append({
                "label": k,
                "count": cnt,
                "ratio_pct": calc_completeness_pct(cnt, total) if total > 0 else None,
            })
    return res


def build_case_structure_overview(
    db: Session,
    month: Optional[str] = None,
    department_id: Optional[int] = None,
    drg_version: Optional[str] = None,
    drg_code: Optional[str] = None,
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
    scoped_case_ids = [c.id for c in scoped_cases_all_months]

    groupings = (
        db.query(DrgIntelCaseGrouping)
        .filter(
            DrgIntelCaseGrouping.is_current == True,  # noqa: E712
            DrgIntelCaseGrouping.case_id.in_(scoped_case_ids),
            DrgIntelCaseGrouping.drg_group_id.in_(list(group_by_id.keys())) if group_by_id else False,
        )
        .all()
        if scoped_case_ids and group_by_id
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

    total = len(active_cases)

    # Counters
    age_counter: Counter = Counter()
    gender_counter: Counter = Counter()
    insurance_counter: Counter = Counter()
    los_counter: Counter = Counter()
    comp_counter: Counter = Counter()
    surg_comp_counter: Counter = Counter()
    other_diags_counter: Counter = Counter()
    other_diags_reason_counter: Counter = Counter()
    main_diag_counter: dict[tuple[str, str, str, str], int] = defaultdict(int)

    surgical_group_cases = 0
    non_surgical_group_cases = 0
    surgical_code_present = 0
    surgical_code_missing_applicable = 0
    non_surgical_code_na = 0
    non_surgical_code_unexpected = 0

    # Completeness counters
    non_null_age = 0
    non_null_gender = 0
    non_null_los = 0
    non_null_main_diag = 0
    non_null_comp = 0
    non_null_surg_comp = 0
    quality_complete_cnt = 0

    # Per-group & per-dept rollups
    grp_stats: dict[int, dict[str, Any]] = {}
    dept_stats: dict[int, dict[str, Any]] = {}

    for c in active_cases:
        gp = grouping_by_case[c.id]
        g = group_by_id[gp.drg_group_id]
        p = profiles.get(c.id)

        # Demographics & LOS
        age_b = bucket_age(c.age)
        age_counter[age_b] += 1
        if c.age is not None:
            non_null_age += 1

        if c.gender is not None and str(c.gender).strip():
            gender_counter[str(c.gender).strip()] += 1
            non_null_gender += 1
        else:
            gender_counter["缺失"] += 1

        ins = str(c.insurance_type).strip() if c.insurance_type else "缺失"
        insurance_counter[ins] += 1

        los_b = bucket_los(c.los_days)
        los_counter[los_b] += 1
        if c.los_days is not None:
            non_null_los += 1

        # Main diagnosis
        if p and p.main_diag_code and p.main_diag_name:
            non_null_main_diag += 1
            main_diag_counter[(p.main_diag_code, p.main_diag_name, g.drg_code, g.drg_version)] += 1

        # Surgery structure (bound to group.is_surgical)
        if g.is_surgical:
            surgical_group_cases += 1
            if p and p.surgery_code and str(p.surgery_code).strip():
                surgical_code_present += 1
            else:
                surgical_code_missing_applicable += 1
        else:
            non_surgical_group_cases += 1
            if p and p.surgery_code and str(p.surgery_code).strip():
                non_surgical_code_unexpected += 1
            else:
                non_surgical_code_na += 1

        if p and p.surgery_complexity and str(p.surgery_complexity).strip():
            non_null_surg_comp += 1
            surg_comp_counter[str(p.surgery_complexity).strip()] += 1
        else:
            surg_comp_counter["缺失"] += 1

        # Complication level
        if p and p.complication_level and str(p.complication_level).strip():
            non_null_comp += 1
            comp_val = str(p.complication_level).strip()
            comp_counter[comp_val] += 1
        else:
            comp_val = "缺失"
            comp_counter["缺失"] += 1

        # Other diags (3-state)
        od_status, od_reason = classify_other_diags(p.other_diags if p else None)
        other_diags_counter[od_status] += 1
        other_diags_reason_counter[od_reason] += 1

        if p and p.quality_data_complete:
            quality_complete_cnt += 1

        # Group summary rollup
        if g.id not in grp_stats:
            dept = dept_map.get(g.department_id)
            grp_stats[g.id] = {
                "drg_group_id": g.id,
                "drg_code": g.drg_code,
                "drg_name": g.drg_name,
                "drg_version": g.drg_version,
                "department_id": g.department_id,
                "department_name": dept.name if dept else "",
                "is_surgical": g.is_surgical,
                "case_count": 0,
                "comp_none": 0,
                "comp_general": 0,
                "comp_severe": 0,
                "comp_missing": 0,
                "other_diags_has": 0,
                "other_diags_unconfirmed": 0,
                "age_missing": 0,
                "gender_missing": 0,
            }
        gs = grp_stats[g.id]
        gs["case_count"] += 1
        if comp_val == "无":
            gs["comp_none"] += 1
        elif comp_val == "一般并发症":
            gs["comp_general"] += 1
        elif comp_val == "严重并发症":
            gs["comp_severe"] += 1
        else:
            gs["comp_missing"] += 1
        if od_status == "has_other_diags":
            gs["other_diags_has"] += 1
        elif od_status == "unrecorded_unconfirmed":
            gs["other_diags_unconfirmed"] += 1
        if c.age is None:
            gs["age_missing"] += 1
        if c.gender is None or not str(c.gender).strip():
            gs["gender_missing"] += 1

        # Dept summary rollup
        if c.department_id not in dept_stats:
            dept = dept_map.get(c.department_id)
            dept_stats[c.department_id] = {
                "department_id": c.department_id,
                "department_name": dept.name if dept else "",
                "case_count": 0,
                "surgical_group_cases": 0,
                "non_surgical_group_cases": 0,
                "comp_missing": 0,
                "other_diags_has": 0,
                "other_diags_unconfirmed": 0,
            }
        ds = dept_stats[c.department_id]
        ds["case_count"] += 1
        if g.is_surgical:
            ds["surgical_group_cases"] += 1
        else:
            ds["non_surgical_group_cases"] += 1
        if comp_val == "缺失":
            ds["comp_missing"] += 1
        if od_status == "has_other_diags":
            ds["other_diags_has"] += 1
        elif od_status == "unrecorded_unconfirmed":
            ds["other_diags_unconfirmed"] += 1

    main_diag_items = [
        {
            "main_diag_code": code,
            "main_diag_name": name,
            "drg_code": dcode,
            "drg_version": dver,
            "case_count": cnt,
            "ratio_pct": calc_completeness_pct(cnt, total) if total > 0 else None,
        }
        for (code, name, dcode, dver), cnt in sorted(main_diag_counter.items(), key=lambda x: (-x[1], x[0][2]))
    ]

    field_completeness = [
        {"field": "age", "label": "年龄", "non_null": non_null_age, "missing": total - non_null_age, "completeness_pct": calc_completeness_pct(non_null_age, total), "note": "人口学基础字段，不用于临床风险判断"},
        {"field": "gender", "label": "性别", "non_null": non_null_gender, "missing": total - non_null_gender, "completeness_pct": calc_completeness_pct(non_null_gender, total), "note": "人口学基础字段"},
        {"field": "los_days", "label": "住院日", "non_null": non_null_los, "missing": total - non_null_los, "completeness_pct": calc_completeness_pct(non_null_los, total), "note": "过程结果指标，不用于复杂程度判断"},
        {"field": "main_diag_code", "label": "主要诊断", "non_null": non_null_main_diag, "missing": total - non_null_main_diag, "completeness_pct": calc_completeness_pct(non_null_main_diag, total), "note": "当前模拟数据与 DRG 病组 1:1 绑定"},
        {"field": "complication_level", "label": "并发症等级", "non_null": non_null_comp, "missing": total - non_null_comp, "completeness_pct": calc_completeness_pct(non_null_comp, total), "note": "缺失项独立展示，严禁并入“无”"},
        {"field": "surgery_complexity", "label": "手术复杂程度", "non_null": non_null_surg_comp, "missing": total - non_null_surg_comp, "completeness_pct": calc_completeness_pct(non_null_surg_comp, total), "note": "覆盖手术与非手术病例"},
        {"field": "surgery_code", "label": "手术编码（仅手术病组适用）", "non_null": surgical_code_present, "missing": surgical_code_missing_applicable, "completeness_pct": calc_completeness_pct(surgical_code_present, surgical_group_cases) if surgical_group_cases > 0 else None, "note": f"非手术病组 {non_surgical_code_na} 例标记为“不适用”，不计为缺失"},
        {"field": "other_diags", "label": "其他诊断记录（有记录占比）", "non_null": other_diags_counter.get("has_other_diags", 0), "missing": other_diags_counter.get("unrecorded_unconfirmed", 0), "completeness_pct": calc_completeness_pct(other_diags_counter.get("has_other_diags", 0), total), "note": "记录率不等同于合并症发生率；空值按“无记录/无法确认”处理"},
        {"field": "quality_data_complete", "label": "质量留档完整标志", "non_null": quality_complete_cnt, "missing": total - quality_complete_cnt, "completeness_pct": calc_completeness_pct(quality_complete_cnt, total), "note": "预留字段，本阶段不自动评价医疗质量"},
    ]

    return {
        **DEMO_POLICY_META,
        "stage": "Task 04.2.1",
        "filters": {
            "month": month,
            "department_id": department_id,
            "drg_version": drg_version or DRG_VERSION,
            "drg_code": drg_code,
        },
        "versions_available": all_versions,
        "months_available": months_available,
        "total_cases": total,
        "demographics": {
            "notice": "年龄与性别仅用于人口学结构客观展示，不得将年龄直接等同于疾病严重程度或临床风险。",
            "age_distribution": _dist_list(age_counter, ["<18岁", "18-44岁", "45-64岁", "65-74岁", "≥75岁", "缺失"], total),
            "gender_distribution": _dist_list(gender_counter, ["男", "女", "缺失"], total),
            "insurance_distribution": _dist_list(insurance_counter, ["城镇职工医保", "城乡居民医保", "异地医保", "缺失"], total),
        },
        "main_diagnosis_structure": {
            "binding_notice": "限制声明：当前模拟数据中 24 种主要诊断与 24 个 DRG 病组存在严格 1:1 绑定关系，仅用于结构展示，不得作为独立临床发现或病例差异的因果解释。",
            "items": main_diag_items,
        },
        "surgery_structure": {
            "surgical_group_cases": surgical_group_cases,
            "non_surgical_group_cases": non_surgical_group_cases,
            "group_type_distribution": [
                {"label": "手术病组病例", "count": surgical_group_cases, "ratio_pct": calc_completeness_pct(surgical_group_cases, total) if total > 0 else None},
                {"label": "非手术病组病例", "count": non_surgical_group_cases, "ratio_pct": calc_completeness_pct(non_surgical_group_cases, total) if total > 0 else None},
            ],
            "surgery_complexity_distribution": _dist_list(surg_comp_counter, ["无手术", "常规手术", "复杂手术", "缺失"], total),
            "surgery_code_applicability": {
                "applicable_surgical_cases": surgical_group_cases,
                "surgical_code_present": surgical_code_present,
                "surgical_code_missing": surgical_code_missing_applicable,
                "surgical_code_completeness_pct": calc_completeness_pct(surgical_code_present, surgical_group_cases) if surgical_group_cases > 0 else None,
                "non_surgical_not_applicable": non_surgical_code_na,
                "non_surgical_unexpected_code": non_surgical_code_unexpected,
            },
        },
        "complication_structure": {
            "notice": "并发症等级缺失病例独立展示，严禁默认归入“无”。",
            "distribution": _dist_list(comp_counter, ["无", "一般并发症", "严重并发症", "缺失"], total),
        },
        "other_diags_structure": {
            "notice": "严格按三态统计：仅源数据明确标记“无”时计入 confirmed_none；空值/空字符串/空数组/异常格式计入 unrecorded_unconfirmed。严禁将有记录占比称为“合并症发生率”。",
            "has_other_diags": other_diags_counter.get("has_other_diags", 0),
            "confirmed_none": other_diags_counter.get("confirmed_none", 0),
            "unrecorded_unconfirmed": other_diags_counter.get("unrecorded_unconfirmed", 0),
            "distribution": [
                {"key": "has_other_diags", "label": "有其他诊断记录", "count": other_diags_counter.get("has_other_diags", 0), "ratio_pct": calc_completeness_pct(other_diags_counter.get("has_other_diags", 0), total) if total > 0 else None},
                {"key": "confirmed_none", "label": "明确确认无其他诊断", "count": other_diags_counter.get("confirmed_none", 0), "ratio_pct": calc_completeness_pct(other_diags_counter.get("confirmed_none", 0), total) if total > 0 else None},
                {"key": "unrecorded_unconfirmed", "label": "无记录/无法确认", "count": other_diags_counter.get("unrecorded_unconfirmed", 0), "ratio_pct": calc_completeness_pct(other_diags_counter.get("unrecorded_unconfirmed", 0), total) if total > 0 else None},
            ],
            "parse_reasons": dict(other_diags_reason_counter),
        },
        "los_distribution": {
            "notice": "住院日为过程与结果指标，仅用于客观分布统计，不得仅凭住院日长短判断病例复杂程度。",
            "distribution": _dist_list(los_counter, ["≤5天", "6-10天", "11-15天", ">15天", "缺失"], total),
        },
        "field_completeness": field_completeness,
        "group_structure_summary": sorted(grp_stats.values(), key=lambda x: x["drg_code"]),
        "department_structure_summary": sorted(dept_stats.values(), key=lambda x: -x["case_count"]),
    }
