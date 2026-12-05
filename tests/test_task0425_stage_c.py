import copy
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional

import pytest

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import SessionLocal  # noqa: E402
from app.modules.drg_intelligence.complexity_service import COMPLEXITY_RULE_VERSION  # noqa: E402
from app.modules.drg_intelligence.opportunity_service import (  # noqa: E402
    STAGE_C_REASON_CODES,
    STAGE_C_RULE_VERSION,
    identify_data_quality_blockers,
    identify_data_quality_blockers_from_records,
)


def _crec(
    cid: int,
    drg_version: str = "CHS-DRG 2.0",
    drg_code: str = "BR13",
    drg_name: str = "测试病组",
    is_surgical_group: bool = False,
    complication_level: Optional[str] = "无",
    surgery_complexity: Optional[str] = "无手术",
    settlement_status: Optional[str] = "settled",
    drg_payable: Optional[Decimal] = Decimal("10000.00"),
    actual_total_cost: Optional[Decimal] = Decimal("9000.00"),
    department_id: Optional[int] = 1,
    department_name: Optional[str] = "内一科",
    expense_items: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    return {
        "case_id": cid,
        "drg_version": drg_version,
        "drg_code": drg_code,
        "drg_name": drg_name,
        "is_surgical_group": is_surgical_group,
        "complication_level": complication_level,
        "surgery_complexity": surgery_complexity,
        "settlement_status": settlement_status,
        "drg_payable": drg_payable,
        "actual_total_cost": actual_total_cost,
        "department_id": department_id,
        "department_name": department_name,
        "expense_items": expense_items if expense_items is not None else [],
    }


def test_stage_c_01_all_six_reasons_and_overlap_deduplication():
    # C-01: Six reasons individually triggered across 6 cases
    recs = [
        _crec(1, complication_level=None),  # missing_required_field
        _crec(2, complication_level="未知等级"),  # invalid_enum_value
        _crec(3, is_surgical_group=False, surgery_complexity="常规手术"),  # unsupported_combination
        _crec(4, settlement_status="settled", drg_payable=None),  # missing_payable
        _crec(5, settlement_status="settled", drg_payable=Decimal("0.00")),  # zero_payable
        _crec(6, expense_items=[{"id": 101, "category_id": None, "is_unclassified": True}]),  # unmapped_expense
    ]
    res = identify_data_quality_blockers_from_records(recs)
    assert res["rule_version"] == STAGE_C_RULE_VERSION
    assert res["complexity_rule_version"] == COMPLEXITY_RULE_VERSION
    assert res["policy"]["policy_status"] == "DEMO_ONLY"
    assert res["summary"]["c1_count"] == 1
    assert res["summary"]["c1_case_count"] == 6
    g = res["groups"][0]
    assert g["is_blocked"] is True
    assert g["blocker_type"] == "data_quality_blocker"
    assert "priority_score" not in g and "rank" not in g
    for code in STAGE_C_REASON_CODES:
        assert g["reason_counts"][code] == 1
    assert g["unmapped_expense_count"] == 1
    assert g["unmapped_expense_case_count"] == 1
    assert g["affected_case_count"] == 6

    # C-02 & C-08 & C-09: Single case hitting multiple reasons + 3 unmapped expense rows -> case deduplicated to 1
    rec_multi = _crec(
        10,
        complication_level=None,  # missing_required_field
        settlement_status="settled",
        drg_payable=Decimal("0.00"),  # zero_payable
        expense_items=[
            {"id": 201, "category_id": None, "is_unclassified": True},
            {"id": 202, "category_id": None, "is_unclassified": True},
            {"id": 203, "category_id": None, "is_unclassified": False},
        ],
    )
    res_m = identify_data_quality_blockers_from_records([rec_multi])
    assert res_m["summary"]["c1_count"] == 1
    assert res_m["summary"]["c1_case_count"] == 1
    gm = res_m["groups"][0]
    assert gm["reason_counts"]["missing_required_field"] == 1
    assert gm["reason_counts"]["zero_payable"] == 1
    assert gm["reason_counts"]["missing_payable"] == 0
    assert gm["reason_counts"]["unmapped_expense"] == 3
    assert gm["unmapped_expense_count"] == 3
    assert gm["unmapped_expense_case_count"] == 1
    assert gm["affected_case_count"] == 1


def test_stage_c_02_cat_other_not_unmapped_and_settlement_eligibility():
    # C-07: All 8 official categories (id 1..8, including CAT_OTHER with is_unclassified=True/False) -> NOT unmapped
    items_8 = [
        {"id": i, "category_id": i, "is_unclassified": (i == 8)}
        for i in range(1, 9)
    ] + [{"id": 9, "category_id": 8, "is_unclassified": False}]
    res_8 = identify_data_quality_blockers_from_records([_crec(1, expense_items=items_8)])
    assert res_8["summary"]["c1_count"] == 0
    assert res_8["summary"]["c1_case_count"] == 0
    assert res_8["blocked_groups"] == []
    assert res_8["groups"][0]["is_blocked"] is False
    assert res_8["groups"][0]["reason_counts"]["unmapped_expense"] == 0

    # C-04, C-05, C-06: Unsettled / None / unknown settlement status excluded from missing_payable & zero_payable
    recs_s = [
        _crec(1, settlement_status="unsettled", drg_payable=None),
        _crec(2, settlement_status="unsettled", drg_payable=Decimal("0.00")),
        _crec(3, settlement_status=None, drg_payable=None),
        _crec(4, settlement_status="pending", drg_payable=Decimal("0.00")),
    ]
    res_s = identify_data_quality_blockers_from_records(recs_s)
    assert res_s["summary"]["c1_count"] == 0
    assert res_s["groups"][0]["reason_counts"]["missing_payable"] == 0
    assert res_s["groups"][0]["reason_counts"]["zero_payable"] == 0

    # Strict Decimal validation still applies even on unsettled records
    with pytest.raises(ValueError, match="must be Decimal or None"):
        identify_data_quality_blockers_from_records([_crec(1, settlement_status="unsettled", drg_payable=0.0)])  # type: ignore[arg-type]


def test_stage_c_03_grouping_version_isolation_dept_attribution_and_coexistence():
    # C-10, C-11, C-14, C-19: Multi-dept same DRG -> 1 group; different versions -> separate; <5 cases still emits C1
    recs = [
        _crec(1, drg_version="CHS-DRG 2.0", drg_code="BR13", department_id=1, department_name="内一科", drg_payable=None),
        _crec(2, drg_version="CHS-DRG 2.0", drg_code="BR13", department_id=2, department_name="内二科"),
        _crec(3, drg_version="CHS-DRG 1.1", drg_code="BR13", department_id=1, department_name="内一科"),
        _crec(4, drg_version="CHS-DRG 2.0", drg_code="FR23", department_id=1, department_name="内一科", drg_payable=Decimal("0.00")),
        _crec(5, drg_version="CHS-DRG 2.0", drg_code="FR23", department_id=None, department_name="内一科"),
    ]
    res = identify_data_quality_blockers_from_records(recs)
    assert res["summary"]["total_groups"] == 3
    assert res["summary"]["c1_count"] == 2  # CHS-DRG 2.0|BR13 and CHS-DRG 2.0|FR23
    assert res["summary"]["c1_case_count"] == 2
    by_key = {(g["drg_version"], g["drg_code"]): g for g in res["groups"]}
    # Multi-department single DRG group (also <5 cases, compatible with C2 coexistence)
    g_br20 = by_key[("CHS-DRG 2.0", "BR13")]
    assert g_br20["total_case_count"] == 2
    assert g_br20["department_scope"] == "multi_department"
    assert g_br20["department_ids"] == [1, 2]
    assert g_br20["is_blocked"] is True
    # Different version stays separate & unblocked
    assert by_key[("CHS-DRG 1.1", "BR13")]["is_blocked"] is False
    # Incomplete department attribution -> unknown + cleared lists
    g_fr20 = by_key[("CHS-DRG 2.0", "FR23")]
    assert g_fr20["department_scope"] == "unknown"
    assert g_fr20["department_ids"] == []
    assert g_fr20["department_names"] == []
    assert g_fr20["department_id"] is None
    assert g_fr20["incomplete_department_case_count"] == 1


def test_stage_c_04_duplicates_immutability_and_empty_input():
    # C-03: Duplicate case_id & duplicate expense_item.id rejected
    with pytest.raises(ValueError, match="duplicate case_id"):
        identify_data_quality_blockers_from_records([_crec(1), _crec(1)])

    with pytest.raises(ValueError, match="duplicate expense_item id"):
        identify_data_quality_blockers_from_records([
            _crec(1, expense_items=[{"id": 999, "category_id": None}]),
            _crec(2, expense_items=[{"id": 999, "category_id": None}]),
        ])

    # C-15: Input immutability
    recs = [_crec(1, drg_payable=None, expense_items=[{"id": 1, "category_id": None}])]
    snap = copy.deepcopy(recs)
    identify_data_quality_blockers_from_records(recs)
    assert recs == snap

    # C-17: Empty input
    empty = identify_data_quality_blockers_from_records([])
    assert empty["summary"]["c1_count"] == 0
    assert empty["summary"]["c1_case_count"] == 0
    assert empty["summary"]["total_groups"] == 0
    assert empty["groups"] == [] and empty["blocked_groups"] == []


def test_stage_c_05_db_readonly_filters_conservation_and_dup_grouping_guard():
    from types import SimpleNamespace
    from app.models.tables import Department
    from app.modules.drg_intelligence.models import (
        DrgIntelCase,
        DrgIntelCaseGrouping,
        DrgIntelGroup,
    )

    # C-13, C-16: Real DB read-only, 600 cases conserved, CAT_OTHER (50 is_unclassified=True) NOT counted as unmapped_expense
    db = SessionLocal()
    try:
        res = identify_data_quality_blockers(db)
        assert res["total_scoped_cases"] == 600
        assert res["matched_case_count"] == 600
        assert res["excluded_by_drg_filter_case_count"] == 0
        assert res["unmatched_case_count"] == 0
        assert res["summary"]["total_aggregated_cases"] == 600
        assert res["summary"]["total_groups"] == 24
        assert len(db.new) == 0 and len(db.dirty) == 0 and len(db.deleted) == 0
        for g in res["groups"]:
            assert g["reason_counts"]["unmapped_expense"] == 0
            assert g["unmapped_expense_count"] == 0
            assert g["unmapped_expense_case_count"] == 0
            assert g["affected_case_count"] <= g["total_case_count"]
            for k in ("missing_required_field", "invalid_enum_value", "unsupported_combination", "missing_payable", "zero_payable"):
                assert g["reason_counts"][k] <= g["total_case_count"]

        res_br13 = identify_data_quality_blockers(db, drg_code="BR13")
        assert res_br13["total_scoped_cases"] == 600
        assert res_br13["unmatched_case_count"] == 0
        assert res_br13["matched_case_count"] + res_br13["excluded_by_drg_filter_case_count"] == 600
    finally:
        db.close()

    # C-12: Duplicate current grouping rejected BEFORE DRG filtering
    class _FakeQuery:
        def __init__(self, rows: list[Any]):
            self._rows = rows

        def filter(self, *args: Any, **kwargs: Any) -> "_FakeQuery":
            return self

        def all(self) -> list[Any]:
            return self._rows

    class _FakeDB:
        def query(self, model: Any) -> _FakeQuery:
            if model is Department:
                return _FakeQuery([SimpleNamespace(id=1, name="内一科")])
            if model is DrgIntelGroup:
                return _FakeQuery([SimpleNamespace(id=1, drg_version="CHS-DRG 2.0", drg_code="BR13", drg_name="脑卒中", is_surgical=False)])
            if model is DrgIntelCase:
                return _FakeQuery([SimpleNamespace(id=101, department_id=1, month_key="2026-06")])
            if model is DrgIntelCaseGrouping:
                return _FakeQuery([
                    SimpleNamespace(case_id=101, drg_group_id=1, is_current=True),
                    SimpleNamespace(case_id=101, drg_group_id=2, is_current=True),
                ])
            return _FakeQuery([])

    with pytest.raises(ValueError, match="duplicate current grouping detected for case_id=101"):
        identify_data_quality_blockers(_FakeDB(), drg_code="BR13")  # type: ignore[arg-type]
