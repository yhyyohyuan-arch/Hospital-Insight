import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.modules.drg_intelligence.cost_variance_service import (  # noqa: E402
    analyze_stratum_variance,
    build_cost_variance_overview,
)
from app.modules.drg_intelligence.opportunity_service import (  # noqa: E402
    OFFICIAL_EXPENSE_CATEGORY_CODES,
    SCORE_RULE_VERSION,
    calc_positive_concentration,
    calc_quality_completeness,
    rank_class_a_opportunities,
    score_comparable_cost_opportunity,
    score_stratum_from_variance_result,
)

OFFICIAL_NAMES = {
    "CAT_DRUG": "药品",
    "CAT_EXAM": "检查检验",
    "CAT_SURG": "手术麻醉",
    "CAT_CONS": "医用耗材",
    "CAT_THERAPY": "治疗康复",
    "CAT_TCM": "中医服务",
    "CAT_BED": "床位护理",
    "CAT_OTHER": "其他及未分类",
}


def _make_8cats(overrides: dict[str, Any], use_raw: bool = True) -> list[dict[str, Any]]:
    rows = []
    for code in sorted(OFFICIAL_EXPENSE_CATEGORY_CODES):
        raw_v = overrides.get(code, Decimal("0.00"))
        if raw_v is not None and not isinstance(raw_v, Decimal):
            raw_v = Decimal(str(raw_v))
        if use_raw:
            rows.append({"category_code": code, "category_name": OFFICIAL_NAMES[code], "avg_diff_raw": raw_v})
        else:
            rows.append({"category_code": code, "category_name": OFFICIAL_NAMES[code], "avg_diff": float(raw_v) if raw_v is not None else None})
    return rows


def test_stage_a_01_positive_concentration_and_negative_offset():
    cats = _make_8cats({"CAT_DRUG": 600.0, "CAT_CONS": 400.0, "CAT_EXAM": -500.0})
    res = calc_positive_concentration(cats)
    assert res["concentration_status"] == "computable"
    assert res["positive_concentration_pct"] == 60.0
    assert res["primary_driver_category"]["category_code"] == "CAT_DRUG"

    cats_zero = _make_8cats({"CAT_DRUG": 0.0, "CAT_EXAM": -200.0})
    res_z = calc_positive_concentration(cats_zero)
    assert res_z["concentration_status"] == "not_computable"
    assert res_z["positive_concentration_pct"] is None
    assert res_z["primary_driver_category"] is None


def test_stage_a_02_quality_completeness_four_states():
    q_full = calc_quality_completeness([True, True, True])
    assert q_full["quality_completeness_status"] == "complete" and q_full["quality_completeness_rate"] == 100.0

    q_part = calc_quality_completeness([True, False, True, None])
    assert q_part["quality_completeness_status"] == "partial" and q_part["quality_complete_count"] == 2 and q_part["quality_incomplete_count"] == 2

    q_empty = calc_quality_completeness([False, False])
    assert q_empty["quality_completeness_status"] == "empty" and q_empty["quality_completeness_rate"] == 0.0

    q_nc = calc_quality_completeness([])
    assert q_nc["quality_completeness_status"] == "not_computable" and q_nc["quality_completeness_rate"] is None


def test_stage_a_03_full_score_partial_exclusion_and_negative_diff():
    cats = _make_8cats({"CAT_CONS": 2000.0, "CAT_DRUG": 1000.0})
    opp = score_comparable_cost_opportunity(
        comparison_stratum_key="CHS-DRG 2.0|BY11|一般并发症|常规手术",
        drg_version="CHS-DRG 2.0",
        drg_code="BY11",
        drg_name="测试病组",
        valid_sample_size=12,
        upper_group_count=5,
        reference_group_count=7,
        upper_vs_ref_cost_diff=Decimal("3000.00"),
        sample_cv_pct=Decimal("20.00"),
        category_contributions=cats,
        quality_complete_flags=[True] * 10 + [False] * 2,
        department_ids=[5],
        department_names=["外三科"],
    )
    assert opp is not None
    assert opp["score_rule_version"] == SCORE_RULE_VERSION
    assert opp["score_status"] == "complete"
    assert opp["ranking_eligibility"] is True
    assert opp["priority_score"] == 83.33
    assert opp["reference_gap_amount"] == 15000.0
    assert opp["is_savings_target"] is False
    assert opp["department_scope"] == "single_department" and opp["department_id"] == 5

    opp_partial = score_comparable_cost_opportunity(
        comparison_stratum_key="CHS-DRG 2.0|BR13|无|无手术",
        drg_version="CHS-DRG 2.0",
        drg_code="BR13",
        drg_name="测试病组2",
        valid_sample_size=10,
        upper_group_count=3,
        reference_group_count=7,
        upper_vs_ref_cost_diff=Decimal("1500.00"),
        sample_cv_pct=None,
        category_contributions=cats,
        quality_complete_flags=[True] * 10,
        department_ids=[1, 2],
        department_names=["内一科", "内二科"],
    )
    assert opp_partial is not None
    assert opp_partial["score_status"] == "partial_not_computable"
    assert opp_partial["ranking_eligibility"] is False
    assert opp_partial["priority_score"] is None
    assert opp_partial["score_breakdown"]["dispersion_score"]["capped_score"] is None
    assert opp_partial["department_scope"] == "multi_department" and opp_partial["department_id"] is None

    assert score_comparable_cost_opportunity(
        "CHS-DRG 2.0|BR13|无|无手术", "CHS-DRG 2.0", "BR13", "测试", 10, 3, 7,
        Decimal("-100.00"), Decimal("15.0"), cats, [True] * 10, [1], ["内一科"]
    ) is None
    assert score_comparable_cost_opportunity(
        "CHS-DRG 2.0|BR13|无|无手术", "CHS-DRG 2.0", "BR13", "测试", 4, 1, 3,
        Decimal("1000.00"), Decimal("15.0"), cats, [True] * 4, [1], ["内一科"]
    ) is None


def test_stage_a_04_unrounded_decimal_ranking_and_tiebreakers():
    cats_100 = _make_8cats({"CAT_CONS": 1000.0})
    o_low = score_comparable_cost_opportunity(
        "CHS-DRG 2.0|A1|无|无手术", "CHS-DRG 2.0", "A1", "组A1", 10, 2, 8,
        Decimal("1000.10"), Decimal("20.00"), cats_100, [True] * 10, [1], ["内一科"]
    )
    o_high = score_comparable_cost_opportunity(
        "CHS-DRG 2.0|B1|无|无手术", "CHS-DRG 2.0", "B1", "组B1", 10, 2, 8,
        Decimal("1000.30"), Decimal("20.00"), cats_100, [True] * 10, [1], ["内一科"]
    )
    o_part = score_comparable_cost_opportunity(
        "CHS-DRG 2.0|C1|无|无手术", "CHS-DRG 2.0", "C1", "组C1", 10, 2, 8,
        Decimal("2000.00"), None, cats_100, [True] * 10, [1], ["内一科"]
    )
    ranked, partial = rank_class_a_opportunities([o_low, o_part, o_high])
    assert len(ranked) == 2 and len(partial) == 1
    assert ranked[0]["comparison_stratum_key"] == "CHS-DRG 2.0|B1|无|无手术"
    assert ranked[0]["rank"] == 1
    assert ranked[1]["comparison_stratum_key"] == "CHS-DRG 2.0|A1|无|无手术"
    assert ranked[0]["priority_score"] == ranked[1]["priority_score"]
    assert "_raw_priority_score" not in ranked[0]


def test_stage_a_05_cv_boundaries_and_invalid_cv_inputs():
    cats = _make_8cats({"CAT_CONS": 1000.0})
    for cv_val in (Decimal("10.00"), Decimal("4.50")):
        opp = score_comparable_cost_opportunity(
            "CHS-DRG 2.0|BR13|无|无手术", "CHS-DRG 2.0", "BR13", "测试",
            10, 3, 7, Decimal("1500.00"), cv_val, cats, [True] * 10, [1], ["内一科"]
        )
        assert opp["score_status"] == "complete"
        assert opp["score_breakdown"]["dispersion_score"]["capped_score"] == 0.0

    for bad_cv in (Decimal("-1.0"), Decimal("NaN"), Decimal("Infinity")):
        opp = score_comparable_cost_opportunity(
            "CHS-DRG 2.0|BR13|无|无手术", "CHS-DRG 2.0", "BR13", "测试",
            10, 3, 7, Decimal("1500.00"), bad_cv, cats, [True] * 10, [1], ["内一科"]
        )
        assert opp["score_status"] == "partial_not_computable"
        assert opp["ranking_eligibility"] is False
        assert opp["score_breakdown"]["dispersion_score"]["status"] == "not_computable"
        assert opp["score_breakdown"]["dispersion_score"]["anomaly_reason"].startswith("invalid_cv_input:")


def test_stage_a_06_concentration_only_not_computable_and_four_level_tiebreakers():
    cats_zero = _make_8cats({})
    opp_c = score_comparable_cost_opportunity(
        "CHS-DRG 2.0|BR13|无|无手术", "CHS-DRG 2.0", "BR13", "测试",
        10, 3, 7, Decimal("1500.00"), Decimal("18.00"), cats_zero, [True] * 10, [1], ["内一科"]
    )
    assert opp_c["score_status"] == "partial_not_computable"
    assert opp_c["ranking_eligibility"] is False
    assert opp_c["score_cap_details"]["not_computable_dimensions"] == ["concentration_score"]

    cats_100 = _make_8cats({"CAT_CONS": 1000.0})
    t2_a = score_comparable_cost_opportunity("CHS-DRG 2.0|G1|无|无手术", "CHS-DRG 2.0", "G1", "G1", 10, 6, 4, Decimal("5000.00"), Decimal("35.00"), cats_100, [True] * 10, [1], ["内一科"])
    t2_b = score_comparable_cost_opportunity("CHS-DRG 2.0|G2|无|无手术", "CHS-DRG 2.0", "G2", "G2", 10, 6, 4, Decimal("6000.00"), Decimal("35.00"), cats_100, [True] * 10, [1], ["内一科"])
    ranked2, _ = rank_class_a_opportunities([t2_a, t2_b])
    assert ranked2[0]["drg_code"] == "G2"

    t3_a = score_comparable_cost_opportunity("CHS-DRG 2.0|G1|无|无手术", "CHS-DRG 2.0", "G1", "G1", 10, 6, 4, Decimal("5000.00"), Decimal("35.00"), cats_100, [True] * 10, [1], ["内一科"])
    t3_b = score_comparable_cost_opportunity("CHS-DRG 2.0|G2|无|无手术", "CHS-DRG 2.0", "G2", "G2", 15, 6, 9, Decimal("5000.00"), Decimal("35.00"), cats_100, [True] * 15, [1], ["内一科"])
    ranked3, _ = rank_class_a_opportunities([t3_a, t3_b])
    assert ranked3[0]["drg_code"] == "G2"

    t4_b = score_comparable_cost_opportunity("CHS-DRG 2.0|B1|无|无手术", "CHS-DRG 2.0", "B1", "B1", 10, 6, 4, Decimal("5000.00"), Decimal("35.00"), cats_100, [True] * 10, [1], ["内一科"])
    t4_a = score_comparable_cost_opportunity("CHS-DRG 2.0|A1|无|无手术", "CHS-DRG 2.0", "A1", "A1", 10, 6, 4, Decimal("5000.00"), Decimal("35.00"), cats_100, [True] * 10, [1], ["内一科"])
    ranked4, _ = rank_class_a_opportunities([t4_b, t4_a])
    assert ranked4[0]["drg_code"] == "A1"


def test_stage_a_07_validation_errors_and_ranking_state_guard():
    cats = _make_8cats({"CAT_CONS": 1000.0})

    with pytest.raises(ValueError, match="length"):
        score_comparable_cost_opportunity("CHS-DRG 2.0|A1|无|无手术", "CHS-DRG 2.0", "A1", "A1", 10, 3, 7, Decimal("1000"), Decimal("15"), cats, [True] * 10, [1, 2], ["内一科"])

    with pytest.raises(ValueError, match="conflicting"):
        score_comparable_cost_opportunity("CHS-DRG 2.0|A1|无|无手术", "CHS-DRG 2.0", "A1", "A1", 10, 3, 7, Decimal("1000"), Decimal("15"), cats, [True] * 10, [1, 1], ["内一科", "内二科"])

    opp_empty_d = score_comparable_cost_opportunity("CHS-DRG 2.0|A1|无|无手术", "CHS-DRG 2.0", "A1", "A1", 10, 3, 7, Decimal("1000"), Decimal("15"), cats, [True] * 10, [], [])
    assert opp_empty_d["department_scope"] == "unknown" and opp_empty_d["department_id"] is None

    with pytest.raises(ValueError, match="valid_sample_size"):
        score_comparable_cost_opportunity("CHS-DRG 2.0|A1|无|无手术", "CHS-DRG 2.0", "A1", "A1", 10, 3, 6, Decimal("1000"), Decimal("15"), cats, [True] * 10, [1], ["内一科"])

    with pytest.raises(ValueError, match="quality_complete_flags"):
        score_comparable_cost_opportunity("CHS-DRG 2.0|A1|无|无手术", "CHS-DRG 2.0", "A1", "A1", 10, 3, 7, Decimal("1000"), Decimal("15"), cats, [True] * 9, [1], ["内一科"])

    with pytest.raises(ValueError, match="inconsistent ranking state"):
        rank_class_a_opportunities([{"score_status": "unknown_state", "ranking_eligibility": False}])
    with pytest.raises(ValueError, match="inconsistent ranking state"):
        rank_class_a_opportunities([{"score_status": "partial_not_computable", "ranking_eligibility": True}])


def test_stage_a_08_department_strict_types_and_names():
    cats = _make_8cats({"CAT_CONS": 1000.0})

    for bad_id in ("1", 1.5, True, False, 0, -3):
        with pytest.raises(ValueError, match="department_id must be a positive int"):
            score_comparable_cost_opportunity(
                "CHS-DRG 2.0|A1|无|无手术", "CHS-DRG 2.0", "A1", "A1",
                10, 3, 7, Decimal("1000"), Decimal("15"), cats, [True] * 10, [bad_id], ["内一科"]  # type: ignore[list-item]
            )

    for bad_name in (None, "", "   "):
        with pytest.raises(ValueError, match="department_name must be a non-empty string"):
            score_comparable_cost_opportunity(
                "CHS-DRG 2.0|A1|无|无手术", "CHS-DRG 2.0", "A1", "A1",
                10, 3, 7, Decimal("1000"), Decimal("15"), cats, [True] * 10, [1], [bad_name]  # type: ignore[list-item]
            )


def test_stage_a_09_small_sample_still_validates_inconsistent_inputs():
    cats = _make_8cats({"CAT_CONS": 1000.0})

    with pytest.raises(ValueError, match="valid_sample_size"):
        score_comparable_cost_opportunity(
            "CHS-DRG 2.0|A1|无|无手术", "CHS-DRG 2.0", "A1", "A1",
            4, 1, 2, Decimal("1000"), Decimal("15"), cats, [True] * 4, [1], ["内一科"]
        )

    with pytest.raises(ValueError, match="quality_complete_flags"):
        score_comparable_cost_opportunity(
            "CHS-DRG 2.0|A1|无|无手术", "CHS-DRG 2.0", "A1", "A1",
            4, 1, 3, Decimal("1000"), Decimal("15"), cats, [True] * 3, [1], ["内一科"]
        )

    with pytest.raises(ValueError, match="department_id must be a positive int"):
        score_comparable_cost_opportunity(
            "CHS-DRG 2.0|A1|无|无手术", "CHS-DRG 2.0", "A1", "A1",
            4, 1, 3, Decimal("1000"), Decimal("15"), cats, [True] * 4, [0], ["内一科"]
        )


def test_stage_a_10_non_finite_category_deltas_and_ranking_exclusion():
    for bad_delta in (Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity")):
        cats_bad = _make_8cats({"CAT_CONS": Decimal("1000.00"), "CAT_DRUG": bad_delta}, use_raw=True)
        c_res = calc_positive_concentration(cats_bad)
        assert c_res["concentration_status"] == "not_computable"
        assert c_res["positive_concentration_pct"] is None
        assert c_res["primary_driver_category"] is None
        assert c_res["concentration_anomaly_reason"].startswith("non_finite_category_delta:CAT_DRUG=")

        opp = score_comparable_cost_opportunity(
            "CHS-DRG 2.0|A1|无|无手术", "CHS-DRG 2.0", "A1", "A1",
            10, 3, 7, Decimal("1500.00"), Decimal("18.00"), cats_bad, [True] * 10, [1], ["内一科"]
        )
        assert opp is not None
        assert opp["score_status"] == "partial_not_computable"
        assert opp["ranking_eligibility"] is False
        assert opp["priority_score"] is None
        assert opp["primary_driver_category"] is None
        assert opp["score_breakdown"]["concentration_score"]["status"] == "not_computable"
        assert opp["score_breakdown"]["concentration_score"]["anomaly_reason"].startswith("non_finite_category_delta:")

        ranked, partial = rank_class_a_opportunities([opp])
        assert len(ranked) == 0 and len(partial) == 1


def test_stage_a_11_missing_category_delta_not_computable_and_ranking_exclusion():
    cats_missing = _make_8cats({"CAT_DRUG": 600.0, "CAT_CONS": 400.0, "CAT_EXAM": None})
    c_res = calc_positive_concentration(cats_missing)
    assert c_res["concentration_status"] == "not_computable"
    assert c_res["positive_contribution_total_raw"] is None
    assert c_res["positive_concentration_raw"] is None
    assert c_res["positive_concentration_pct"] is None
    assert c_res["primary_driver_category"] is None
    assert c_res["concentration_anomaly_reason"] == "missing_category_delta:CAT_EXAM"

    opp = score_comparable_cost_opportunity(
        "CHS-DRG 2.0|A1|无|无手术", "CHS-DRG 2.0", "A1", "A1",
        10, 3, 7, Decimal("1500.00"), Decimal("18.00"), cats_missing, [True] * 10, [1], ["内一科"]
    )
    assert opp is not None
    assert opp["score_status"] == "partial_not_computable"
    assert opp["ranking_eligibility"] is False
    assert opp["priority_score"] is None
    assert opp["score_breakdown"]["concentration_score"]["status"] == "not_computable"
    assert opp["score_breakdown"]["concentration_score"]["anomaly_reason"] == "missing_category_delta:CAT_EXAM"

    ranked, partial = rank_class_a_opportunities([opp])
    assert len(ranked) == 0 and len(partial) == 1

    cats_complete = _make_8cats({"CAT_DRUG": 600.0, "CAT_CONS": 400.0, "CAT_EXAM": -300.0})
    c_ok = calc_positive_concentration(cats_complete)
    assert c_ok["concentration_status"] == "computable"
    assert c_ok["positive_concentration_pct"] == 60.0
    assert c_ok["primary_driver_category"]["category_code"] == "CAT_DRUG"


def test_stage_a_12_category_set_integrity_and_raw_diff_precedence():
    # 1. Missing 1 category record
    cats_miss1 = [c for c in _make_8cats({"CAT_DRUG": 600.0}) if c["category_code"] != "CAT_OTHER"]
    r1 = calc_positive_concentration(cats_miss1)
    assert r1["concentration_status"] == "not_computable"
    assert r1["concentration_anomaly_reason"] == "missing_categories:CAT_OTHER"

    # 2. Missing multiple category records
    cats_miss2 = [c for c in _make_8cats({"CAT_DRUG": 600.0}) if c["category_code"] not in ("CAT_BED", "CAT_TCM")]
    r2 = calc_positive_concentration(cats_miss2)
    assert r2["concentration_status"] == "not_computable"
    assert r2["concentration_anomaly_reason"] == "missing_categories:CAT_BED,CAT_TCM"

    # 3. Duplicate category_code
    cats_dup = _make_8cats({"CAT_DRUG": 600.0}) + [{"category_code": "CAT_DRUG", "category_name": "药品", "avg_diff": 100.0}]
    r3 = calc_positive_concentration(cats_dup)
    assert r3["concentration_status"] == "not_computable"
    assert r3["concentration_anomaly_reason"] == "duplicate_category_code:CAT_DRUG"

    # 4. Undefined category_code
    cats_unk = _make_8cats({"CAT_DRUG": 600.0}) + [{"category_code": "CAT_UNKNOWN", "category_name": "未知", "avg_diff": 100.0}]
    r4 = calc_positive_concentration(cats_unk)
    assert r4["concentration_status"] == "not_computable"
    assert r4["concentration_anomaly_reason"] == "unknown_category_code:CAT_UNKNOWN"

    # 5. Empty category_code
    cats_emp = _make_8cats({"CAT_DRUG": 600.0})
    cats_emp[0]["category_code"] = "   "
    r5 = calc_positive_concentration(cats_emp)
    assert r5["concentration_status"] == "not_computable"
    assert r5["concentration_anomaly_reason"] == "empty_category_code"

    # 6. avg_diff_raw is explicitly None while avg_diff has value -> MUST NOT fall back
    cats_raw_none = _make_8cats({"CAT_DRUG": 600.0})
    cats_raw_none[0]["avg_diff_raw"] = None
    cats_raw_none[0]["avg_diff"] = 500.0
    r6 = calc_positive_concentration(cats_raw_none)
    assert r6["concentration_status"] == "not_computable"
    assert r6["concentration_anomaly_reason"].startswith("missing_category_delta:")

    # 7 & 8. Missing category enters scorer -> excluded from formal ranking
    opp_miss = score_comparable_cost_opportunity(
        "CHS-DRG 2.0|A1|无|无手术", "CHS-DRG 2.0", "A1", "A1",
        10, 3, 7, Decimal("1500.00"), Decimal("18.00"), cats_miss1, [True] * 10, [1], ["内一科"]
    )
    assert opp_miss["score_status"] == "partial_not_computable"
    assert opp_miss["ranking_eligibility"] is False
    ranked, partial = rank_class_a_opportunities([opp_miss])
    assert len(ranked) == 0 and len(partial) == 1


def test_stage_a_13_raw_decimal_channel_and_backward_compat():
    from types import SimpleNamespace
    from app.core.database import SessionLocal

    # A. Backward compatibility: include_raw_decimals=False omits all raw Decimal fields
    db = SessionLocal()
    ov_default = build_cost_variance_overview(db)
    ov_raw = build_cost_variance_overview(db, include_raw_decimals=True)
    db.close()

    s_def = ov_default["strata_diagnostics"][0]
    s_raw = ov_raw["strata_diagnostics"][0]
    assert "upper_vs_ref_cost_diff_raw" not in s_def["cost_stats"]
    assert "sample_cv_pct_raw" not in s_def["cost_stats"]
    assert all("avg_diff_raw" not in c for c in s_def["category_contributions"])

    assert isinstance(s_raw["cost_stats"]["upper_vs_ref_cost_diff_raw"], Decimal)
    assert isinstance(s_raw["cost_stats"]["sample_cv_pct_raw"], Decimal)
    assert all(isinstance(c["avg_diff_raw"], Decimal) for c in s_raw["category_contributions"])

    # B. Missing avg_diff_raw (only avg_diff present) -> MUST NOT fall back, returns not_computable
    cats_float_only = _make_8cats({"CAT_DRUG": 600.0}, use_raw=False)
    r_no_raw = calc_positive_concentration(cats_float_only)
    assert r_no_raw["concentration_status"] == "not_computable"
    assert r_no_raw["concentration_anomaly_reason"].startswith("missing_category_delta:")

    # C. Raw Decimal precision vs 2-decimal rounded float:
    # Construct 12 cases (3 upper, 9 ref) so upper avg has repeating decimals 1/3
    fake_grp = SimpleNamespace(id=1, drg_version="CHS-DRG 2.0", drg_code="BR13", drg_name="测试", department_id=1)
    cats = [
        SimpleNamespace(id=idx + 1, code=code, level1_name=OFFICIAL_NAMES[code], is_unclassified_bucket=(code == "CAT_OTHER"))
        for idx, code in enumerate(sorted(OFFICIAL_EXPENSE_CATEGORY_CODES))
    ]
    # Cat 1 (CAT_BED): upper total = 10.00 -> avg = 3.3333... (rounded 3.33); Cat 2 (CAT_CONS): upper total = 10.01 -> avg = 3.3366... (rounded 3.34)
    entries = []
    for i in range(9):
        entries.append({
            "case_id": i + 1, "case_uid": f"R-{i}", "month_key": "2026-06", "los_days": 5,
            "actual_total_cost": Decimal("1000.00"), "drg_payable": Decimal("1200.00"),
            "drg_balance": Decimal("200.00"), "cat_costs": {1: Decimal("500.00"), 2: Decimal("500.00")},
        })
    # 3 upper cases (> P75): total cat1 = 1510.00 (avg 503.3333..., diff = 3.3333...), total cat2 = 1510.01 (avg 503.3366..., diff = 3.3366...)
    for i, (c1, c2) in enumerate([(Decimal("503.33"), Decimal("503.34")), (Decimal("503.33"), Decimal("503.34")), (Decimal("503.34"), Decimal("503.33"))]):
        tot = c1 + c2
        entries.append({
            "case_id": 100 + i, "case_uid": f"U-{i}", "month_key": "2026-06", "los_days": 6,
            "actual_total_cost": tot, "drg_payable": Decimal("1200.00"),
            "drg_balance": Decimal("1200.00") - tot, "cat_costs": {1: c1, 2: c2},
        })
    diag_raw = analyze_stratum_variance("CHS-DRG 2.0|BR13|无|无手术", fake_grp, "内一科", entries, cats, include_raw_decimals=True)
    opp = score_stratum_from_variance_result(diag_raw, [True] * 12, [1] * 12, ["内一科"] * 12)
    assert opp is not None
    assert opp["score_status"] == "complete"
    assert opp["ranking_eligibility"] is True
    # Exact raw diff = 20.01 / 3 = 6.67 exactly, and cat2 (3.3366...) > cat1 (3.3333...) -> primary driver is CAT_CONS
    assert opp["primary_driver_category"]["category_code"] == "CAT_CONS"


def test_stage_a_14_raw_precision_ranking_and_concentration_tiebreak():
    # A. Ranking precision: two opportunities with identical 2-decimal priority_score (51.67)
    #    but different raw Decimal scores (51.666783... vs 51.667250...).
    #    A1 < B1 lexicographically, so only raw Decimal ranking puts B1 first.
    cats_100 = _make_8cats({"CAT_CONS": Decimal("1000.00")})
    o_a = score_comparable_cost_opportunity(
        "CHS-DRG 2.0|A1|无|无手术", "CHS-DRG 2.0", "A1", "组A1", 10, 2, 8,
        Decimal("1000.01"), Decimal("20.00"), cats_100, [True] * 10, [1], ["内一科"]
    )
    o_b = score_comparable_cost_opportunity(
        "CHS-DRG 2.0|B1|无|无手术", "CHS-DRG 2.0", "B1", "组B1", 10, 2, 8,
        Decimal("1000.05"), Decimal("20.00"), cats_100, [True] * 10, [1], ["内一科"]
    )
    assert o_a is not None and o_b is not None
    assert o_a["priority_score"] == o_b["priority_score"] == 51.67
    assert o_b["_raw_priority_score"] > o_a["_raw_priority_score"]
    ranked, partial = rank_class_a_opportunities([o_a, o_b])
    assert len(ranked) == 2 and len(partial) == 0
    assert ranked[0]["comparison_stratum_key"] == "CHS-DRG 2.0|B1|无|无手术"
    assert ranked[1]["comparison_stratum_key"] == "CHS-DRG 2.0|A1|无|无手术"

    # B. Concentration precision: CAT_CONS (100.001) vs CAT_DRUG (100.004).
    #    Both round to 100.00; alphabetical tie-break would pick CAT_CONS,
    #    but raw Decimal 100.004 > 100.001 MUST pick CAT_DRUG.
    cats_tie = _make_8cats({"CAT_CONS": Decimal("100.001"), "CAT_DRUG": Decimal("100.004")})
    c_res = calc_positive_concentration(cats_tie)
    assert c_res["concentration_status"] == "computable"
    assert c_res["primary_driver_category"]["category_code"] == "CAT_DRUG"
    assert c_res["positive_concentration_raw"] > Decimal("50")


def test_stage_a_15_raw_cost_diff_and_cv_strict_type_and_non_finite():
    cats = _make_8cats({"CAT_CONS": Decimal("1000.00")})

    # C1. Invalid/missing/non-finite upper_vs_ref_cost_diff -> partial_not_computable (NOT return None)
    bad_diffs: list[tuple[Any, str]] = [
        (None, "missing_cost_diff_raw"),
        (1500.0, "invalid_cost_diff_type:float="),
        ("1500.00", "invalid_cost_diff_type:str="),
        (Decimal("NaN"), "non_finite_cost_diff_raw:"),
        (Decimal("Infinity"), "non_finite_cost_diff_raw:"),
        (Decimal("-Infinity"), "non_finite_cost_diff_raw:"),
    ]
    for bad_val, expected_prefix in bad_diffs:
        opp = score_comparable_cost_opportunity(
            "CHS-DRG 2.0|A1|无|无手术", "CHS-DRG 2.0", "A1", "A1",
            10, 3, 7, bad_val, Decimal("18.00"), cats, [True] * 10, [1], ["内一科"]  # type: ignore[arg-type]
        )
        assert opp is not None
        assert opp["score_status"] == "partial_not_computable"
        assert opp["ranking_eligibility"] is False
        assert opp["priority_score"] is None
        assert opp["reference_gap_amount"] is None
        assert opp["score_breakdown"]["cost_gap_score"]["status"] == "not_computable"
        assert opp["score_breakdown"]["cost_gap_score"]["anomaly_reason"].startswith(expected_prefix)
        # Other dimensions still computed independently
        assert opp["score_breakdown"]["scale_score"]["status"] == "computable"
        assert opp["score_breakdown"]["dispersion_score"]["status"] == "computable"
        assert opp["score_breakdown"]["concentration_score"]["status"] == "computable"
        ranked, partial = rank_class_a_opportunities([opp])
        assert len(ranked) == 0 and len(partial) == 1

    # C2. Production entry score_stratum_from_variance_result MUST NOT fall back to display float upper_vs_ref_cost_diff
    fake_diag_no_raw = {
        "comparison_stratum_key": "CHS-DRG 2.0|A1|无|无手术",
        "drg_version": "CHS-DRG 2.0",
        "drg_code": "A1",
        "drg_name": "A1",
        "valid_sample_size": 10,
        "upper_group_count": 3,
        "reference_group_count": 7,
        "cost_stats": {"upper_vs_ref_cost_diff": 2500.0, "sample_cv_pct": 18.0},
        "category_contributions": cats,
    }
    opp_no_raw = score_stratum_from_variance_result(fake_diag_no_raw, [True] * 10, [1], ["内一科"])
    assert opp_no_raw is not None
    assert opp_no_raw["score_status"] == "partial_not_computable"
    assert opp_no_raw["ranking_eligibility"] is False
    assert opp_no_raw["score_breakdown"]["cost_gap_score"]["anomaly_reason"] == "missing_cost_diff_raw"

    # C3. Strict Decimal type check on sample_cv_pct (float/str rejected)
    for bad_cv in (20.0, "20.0"):
        opp_cv = score_comparable_cost_opportunity(
            "CHS-DRG 2.0|A1|无|无手术", "CHS-DRG 2.0", "A1", "A1",
            10, 3, 7, Decimal("1500.00"), bad_cv, cats, [True] * 10, [1], ["内一科"]  # type: ignore[arg-type]
        )
        assert opp_cv is not None
        assert opp_cv["score_status"] == "partial_not_computable"
        assert opp_cv["score_breakdown"]["dispersion_score"]["status"] == "not_computable"
        assert opp_cv["score_breakdown"]["dispersion_score"]["anomaly_reason"].startswith("invalid_cv_type:")


def test_stage_a_16_backward_compat_full_structure_and_values():
    from app.core.database import SessionLocal

    db = SessionLocal()
    ov = build_cost_variance_overview(db)  # include_raw_decimals defaults to False
    db.close()

    assert ov["stage"] == "Task 04.2.4"
    assert ov["policy_status"] == "DEMO_ONLY"
    scope = ov["scope_summary"]
    assert scope["total_scoped_cases"] == 600
    assert (
        scope["included_comparable_cases"]
        + scope["excluded_high_complexity_cases"]
        + scope["excluded_undetermined_cases"]
        == 600
    )
    assert len(ov["strata_diagnostics"]) > 0
    for s in ov["strata_diagnostics"]:
        assert all(not k.endswith("_raw") for k in s["cost_stats"].keys())
        for c in s["category_contributions"]:
            assert all(not k.endswith("_raw") for k in c.keys())
