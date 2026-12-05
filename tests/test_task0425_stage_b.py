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
    STAGE_B_RULE_VERSION,
    _build_unique_current_grouping_map,
    identify_high_complexity_pressure,
    identify_high_complexity_pressure_from_records,
)


def _rec(
    cid: int,
    drg_version: str = "CHS-DRG 2.0",
    drg_code: str = "BR13",
    drg_name: str = "测试病组",
    is_surgical_group: bool = False,
    complication_level: Optional[str] = "无",
    surgery_complexity: Optional[str] = "无手术",
    settlement_status: Optional[str] = "settled",
    drg_payable: Optional[Decimal] = Decimal("10000.00"),
    actual_total_cost: Optional[Decimal] = Decimal("11000.00"),
    department_id: Optional[int] = 1,
    department_name: Optional[str] = "内一科",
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
    }


def test_stage_b_01_ratio_thresholds_1499_vs_1500_and_balance_signs():
    # 1. 14.99% (1499 / 10000) with negative balance -> NOT identified
    recs_1499 = [
        _rec(i, complication_level=("严重并发症" if i < 1499 else "无"))
        for i in range(10000)
    ]
    res_1499 = identify_high_complexity_pressure_from_records(recs_1499)
    assert res_1499["identified_opportunity_count"] == 0
    g1499 = res_1499["group_evaluations"][0]
    assert g1499["high_complexity_ratio_pct"] == 14.99
    assert g1499["opportunity_type"] is None
    assert g1499["identification_basis"]["ratio_condition_met"] is False
    assert g1499["identification_basis"]["balance_condition_met"] is True

    # 2 & 3. 15.00% (3 / 20) + negative balance -> IDENTIFIED
    recs_1500_neg = [
        _rec(i, complication_level=("严重并发症" if i < 3 else "无"), drg_payable=Decimal("10000"), actual_total_cost=Decimal("10500"))
        for i in range(20)
    ]
    res_neg = identify_high_complexity_pressure_from_records(recs_1500_neg)
    assert res_neg["identified_opportunity_count"] == 1
    opp = res_neg["opportunities"][0]
    assert opp["opportunity_type"] == "high_complexity_pressure"
    assert opp["high_complexity_ratio_pct"] == 15.0
    assert opp["settled_balance"] == -10000.0
    assert opp["rule_version"] == STAGE_B_RULE_VERSION
    assert opp["complexity_rule_version"] == COMPLEXITY_RULE_VERSION
    assert opp["policy"]["policy_status"] == "DEMO_ONLY"
    assert opp["policy"]["threshold_is_demo_only"] is True

    # 4. 15.00% + zero balance -> NOT identified
    recs_1500_zero = [
        _rec(i, complication_level=("严重并发症" if i < 3 else "无"), drg_payable=Decimal("10000"), actual_total_cost=Decimal("10000"))
        for i in range(20)
    ]
    res_zero = identify_high_complexity_pressure_from_records(recs_1500_zero)
    assert res_zero["identified_opportunity_count"] == 0
    assert res_zero["group_evaluations"][0]["settled_balance"] == 0.0

    # 5. 15.00% + positive balance -> NOT identified
    recs_1500_pos = [
        _rec(i, complication_level=("严重并发症" if i < 3 else "无"), drg_payable=Decimal("10000"), actual_total_cost=Decimal("9500"))
        for i in range(20)
    ]
    res_pos = identify_high_complexity_pressure_from_records(recs_1500_pos)
    assert res_pos["identified_opportunity_count"] == 0
    assert res_pos["group_evaluations"][0]["settled_balance"] == 10000.0

    # 6. 10.00% (2 / 20) + negative balance -> NOT identified
    recs_1000_neg = [
        _rec(i, complication_level=("严重并发症" if i < 2 else "无"), drg_payable=Decimal("10000"), actual_total_cost=Decimal("12000"))
        for i in range(20)
    ]
    res_low_ratio = identify_high_complexity_pressure_from_records(recs_1000_neg)
    assert res_low_ratio["identified_opportunity_count"] == 0


def test_stage_b_02_undetermined_excluded_from_denominator_and_all_undetermined_null():
    # 7. 3 high + 17 low + 10 undetermined (missing complication_level) -> classified=20, ratio=3/20=15.00% (NOT 3/30=10%)
    recs = []
    for i in range(3):
        recs.append(_rec(i, complication_level="严重并发症"))
    for i in range(3, 20):
        recs.append(_rec(i, complication_level="无"))
    for i in range(20, 30):
        recs.append(_rec(i, complication_level=None))

    res = identify_high_complexity_pressure_from_records(recs)
    assert res["identified_opportunity_count"] == 1
    g = res["group_evaluations"][0]
    assert g["total_case_count"] == 30
    assert g["classified_case_count"] == 20
    assert g["high_complexity_case_count"] == 3
    assert g["low_complexity_case_count"] == 17
    assert g["undetermined_case_count"] == 10
    assert g["high_complexity_ratio_pct"] == 15.0

    # 8. All undetermined -> ratio MUST be None (NOT 0.0) and NOT identified
    recs_all_undet = [_rec(i, complication_level=None) for i in range(10)]
    res_u = identify_high_complexity_pressure_from_records(recs_all_undet)
    assert res_u["identified_opportunity_count"] == 0
    gu = res_u["group_evaluations"][0]
    assert gu["classified_case_count"] == 0
    assert gu["undetermined_case_count"] == 10
    assert gu["high_complexity_ratio_pct"] is None
    assert gu["high_complexity_ratio_pct_raw"] is None


def test_stage_b_03_unsettled_and_missing_vs_zero_payable():
    # 9 & 10. Unsettled excluded; missing payable excluded (NOT treated as 0); zero payable included (-cost)
    recs = [
        # 1 settled positive (+500)
        _rec(1, complication_level="严重并发症", settlement_status="settled", drg_payable=Decimal("1000"), actual_total_cost=Decimal("500")),
        # 1 unsettled with huge loss (-9000) -> MUST be excluded from settled_balance
        _rec(2, complication_level="无", settlement_status="unsettled", drg_payable=Decimal("1000"), actual_total_cost=Decimal("10000")),
        # 1 settled with missing payable (None) -> MUST be excluded (NOT treated as 0)
        _rec(3, complication_level="无", settlement_status="settled", drg_payable=None, actual_total_cost=Decimal("8000")),
    ]
    res1 = identify_high_complexity_pressure_from_records(recs)
    g1 = res1["group_evaluations"][0]
    assert g1["settled_case_count"] == 2  # rec 1 + rec 3 (both status == settled)
    assert g1["balance_calculation_case_count"] == 1  # only rec 1 has valid payable & cost
    assert g1["unsettled_case_count"] == 1
    assert g1["missing_payable_case_count"] == 1
    assert g1["zero_payable_case_count"] == 0
    assert g1["settled_balance_raw"] == Decimal("500.00")
    assert g1["is_identified"] is False

    # Now add 1 settled case with zero payable (0 - 600 = -600) -> total settled_balance = 500 - 600 = -100 < 0 -> IDENTIFIED
    recs.append(_rec(4, complication_level="无", settlement_status="settled", drg_payable=Decimal("0.00"), actual_total_cost=Decimal("600.00")))
    res2 = identify_high_complexity_pressure_from_records(recs)
    g2 = res2["group_evaluations"][0]
    assert g2["settled_case_count"] == 3
    assert g2["balance_calculation_case_count"] == 2
    assert g2["zero_payable_case_count"] == 1
    assert g2["missing_payable_case_count"] == 1
    assert g2["settled_balance_raw"] == Decimal("-100.00")
    assert g2["is_identified"] is True
    assert g2["opportunity_type"] == "high_complexity_pressure"


def test_stage_b_04_version_isolation_cross_dept_aggregation_and_empty_input():
    # 11, 12, 13. Different DRG versions stay separate; same (version, code) across departments aggregates together
    recs = [
        # CHS-DRG 2.0 | BR13 across dept 1 & dept 2: 1 high + 3 low = 25% >= 15%, balance = -400 < 0 -> IDENTIFIED
        _rec(1, drg_version="CHS-DRG 2.0", drg_code="BR13", complication_level="严重并发症", department_id=1, department_name="内一科", drg_payable=Decimal("1000"), actual_total_cost=Decimal("1100")),
        _rec(2, drg_version="CHS-DRG 2.0", drg_code="BR13", complication_level="无", department_id=2, department_name="内二科", drg_payable=Decimal("1000"), actual_total_cost=Decimal("1100")),
        _rec(3, drg_version="CHS-DRG 2.0", drg_code="BR13", complication_level="无", department_id=1, department_name="内一科", drg_payable=Decimal("1000"), actual_total_cost=Decimal("1100")),
        _rec(4, drg_version="CHS-DRG 2.0", drg_code="BR13", complication_level="无", department_id=2, department_name="内二科", drg_payable=Decimal("1000"), actual_total_cost=Decimal("1100")),
        # CHS-DRG 1.1 | BR13 (same code, different version): 0 high -> NOT identified
        _rec(5, drg_version="CHS-DRG 1.1", drg_code="BR13", complication_level="无", department_id=1, department_name="内一科", drg_payable=Decimal("1000"), actual_total_cost=Decimal("2000")),
        # CHS-DRG 2.0 | FR23 (independent group): 1 high + 1 low = 50%, positive balance -> NOT identified
        _rec(6, drg_version="CHS-DRG 2.0", drg_code="FR23", complication_level="严重并发症", department_id=1, department_name="内一科", drg_payable=Decimal("2000"), actual_total_cost=Decimal("1000")),
        _rec(7, drg_version="CHS-DRG 2.0", drg_code="FR23", complication_level="无", department_id=1, department_name="内一科", drg_payable=Decimal("2000"), actual_total_cost=Decimal("1000")),
    ]
    res = identify_high_complexity_pressure_from_records(recs)
    assert res["group_count"] == 3
    assert res["identified_opportunity_count"] == 1
    assert res["total_input_cases"] == res["total_aggregated_cases"] == 7
    opp = res["opportunities"][0]
    assert opp["drg_version"] == "CHS-DRG 2.0" and opp["drg_code"] == "BR13"
    assert opp["department_scope"] == "multi_department"
    assert opp["department_ids"] == [1, 2]
    assert opp["department_id"] is None

    # 14. Empty input -> no false opportunities
    res_empty = identify_high_complexity_pressure_from_records([])
    assert res_empty["total_input_cases"] == 0
    assert res_empty["total_aggregated_cases"] == 0
    assert res_empty["group_count"] == 0
    assert res_empty["identified_opportunity_count"] == 0
    assert res_empty["opportunities"] == []


def test_stage_b_05_decimal_precision_immutability_and_duplicate_guard():
    # 15. Unrounded Decimal boundary: 299 / 1994 = 14.99498...% (raw < 15, display 14.99%);
    #     2999 / 20000 = 14.995% (display rounds to 15.00%, but raw Decimal 14.995 < 15 -> MUST NOT identify!)
    recs_boundary = [
        _rec(i, complication_level=("严重并发症" if i < 2999 else "无"), drg_payable=Decimal("100.000"), actual_total_cost=Decimal("100.001"))
        for i in range(20000)
    ]
    snapshot = copy.deepcopy(recs_boundary[:5])
    res_b = identify_high_complexity_pressure_from_records(recs_boundary)
    # 17. Input records not mutated
    assert recs_boundary[:5] == snapshot

    gb = res_b["group_evaluations"][0]
    assert gb["high_complexity_ratio_pct"] == 15.0  # 2-decimal display rounds 14.995 -> 15.00
    assert gb["high_complexity_ratio_pct_raw"] == Decimal("14.995")
    assert gb["is_identified"] is False  # Strict unrounded Decimal check: 14.995 < 15
    assert gb["settled_balance_raw"] == Decimal("-20.000")

    # 16. Duplicate case_id rejected
    with pytest.raises(ValueError, match="duplicate case_id"):
        identify_high_complexity_pressure_from_records([_rec(1), _rec(1)])


def test_stage_b_06_db_readonly_conservation_and_no_persistence():
    # 18. Read-only DB run: 600 cases conserved, zero DB mutations
    db = SessionLocal()
    try:
        res = identify_high_complexity_pressure(db)
        assert res["total_scoped_cases"] == 600
        assert res["matched_case_count"] == 600
        assert res["unmatched_case_count"] == 0
        assert res["total_input_cases"] == 600
        assert res["total_aggregated_cases"] == 600
        assert res["group_count"] == 24
        assert len(db.new) == 0 and len(db.dirty) == 0 and len(db.deleted) == 0
        for g in res["group_evaluations"]:
            assert (
                g["high_complexity_case_count"]
                + g["medium_complexity_case_count"]
                + g["low_complexity_case_count"]
                + g["undetermined_case_count"]
                == g["total_case_count"]
            )
            assert (
                g["settled_case_count"]
                + g["unsettled_case_count"]
                + g["missing_settlement_case_count"]
                + g["unknown_settlement_status_case_count"]
                == g["total_case_count"]
            )

        # DRG filter accounting: other DRGs are excluded_by_drg_filter_case_count, NOT unmatched_case_count
        res_br13 = identify_high_complexity_pressure(db, drg_code="BR13")
        assert res_br13["total_scoped_cases"] == 600
        assert res_br13["matched_case_count"] > 0
        assert res_br13["unmatched_case_count"] == 0
        assert res_br13["excluded_by_drg_filter_case_count"] == 600 - res_br13["matched_case_count"]
        assert (
            res_br13["matched_case_count"]
            + res_br13["excluded_by_drg_filter_case_count"]
            + res_br13["unmatched_case_count"]
            == 600
        )
        assert res_br13["total_aggregated_cases"] == res_br13["matched_case_count"]
        assert "不属于当前 DRG 筛选范围" in res_br13["unmatched_case_notice"]
    finally:
        db.close()


def test_stage_b_07_strict_monetary_types_and_non_finite_rejected():
    # Non-Decimal types rejected for drg_payable and actual_total_cost
    for bad_val in (1000.0, "1000.00", 1000, True):
        with pytest.raises(ValueError, match="must be Decimal or None"):
            identify_high_complexity_pressure_from_records([_rec(1, drg_payable=bad_val)])  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="must be Decimal or None"):
            identify_high_complexity_pressure_from_records([_rec(1, actual_total_cost=bad_val)])  # type: ignore[arg-type]

    # Non-finite Decimal rejected
    for non_fin in (Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity")):
        with pytest.raises(ValueError, match="must be a finite Decimal"):
            identify_high_complexity_pressure_from_records([_rec(1, drg_payable=non_fin)])
        with pytest.raises(ValueError, match="must be a finite Decimal"):
            identify_high_complexity_pressure_from_records([_rec(1, actual_total_cost=non_fin)])

    # Unsettled records MUST also enforce strict Decimal | None contract (never hidden by status branch)
    with pytest.raises(ValueError, match="must be Decimal or None"):
        identify_high_complexity_pressure_from_records([_rec(1, settlement_status="unsettled", drg_payable=100.0)])  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="must be a finite Decimal"):
        identify_high_complexity_pressure_from_records([_rec(1, settlement_status="unsettled", actual_total_cost=Decimal("NaN"))])


def test_stage_b_08_incomplete_department_attribution_and_settlement_semantics():
    # Partial valid + partial incomplete department -> MUST be unknown (NOT single_department)
    for bad_dept_kwargs in (
        {"department_id": None, "department_name": "内一科"},
        {"department_id": 1, "department_name": None},
        {"department_id": 1, "department_name": "   "},
    ):
        recs = [_rec(1, department_id=1, department_name="内一科"), _rec(2, **bad_dept_kwargs)]
        res = identify_high_complexity_pressure_from_records(recs)
        g = res["group_evaluations"][0]
        assert g["department_scope"] == "unknown"
        assert g["department_id"] is None
        assert g["department_name"] is None
        assert g["department_ids"] == []
        assert g["department_names"] == []
        assert g["incomplete_department_case_count"] == 1

    # Settlement status separation & conservation:
    # 1 settled valid, 1 settled missing payable, 1 settled missing cost, 1 settled zero payable + missing cost,
    # 1 unsettled, 1 missing settlement, 1 unknown status
    recs_s = [
        _rec(1, settlement_status="settled", drg_payable=Decimal("1000"), actual_total_cost=Decimal("1200")),
        _rec(2, settlement_status="settled", drg_payable=None, actual_total_cost=Decimal("1200")),
        _rec(3, settlement_status="settled", drg_payable=Decimal("1000"), actual_total_cost=None),
        _rec(4, settlement_status="settled", drg_payable=Decimal("0.00"), actual_total_cost=None),
        _rec(5, settlement_status="unsettled", drg_payable=Decimal("1000"), actual_total_cost=Decimal("9000")),
        _rec(6, settlement_status=None, drg_payable=None, actual_total_cost=None),
        _rec(7, settlement_status="pending_review", drg_payable=Decimal("1000"), actual_total_cost=Decimal("9000")),
    ]
    res_s = identify_high_complexity_pressure_from_records(recs_s)
    gs = res_s["group_evaluations"][0]
    assert gs["total_case_count"] == 7
    assert gs["settled_case_count"] == 4
    assert gs["balance_calculation_case_count"] == 1
    assert gs["missing_payable_case_count"] == 1
    assert gs["missing_cost_case_count"] == 2
    assert gs["zero_payable_case_count"] == 1  # rec 4 counted even though cost is missing
    assert gs["unsettled_case_count"] == 1
    assert gs["missing_settlement_case_count"] == 1
    assert gs["unknown_settlement_status_case_count"] == 1
    assert gs["settled_balance_raw"] == Decimal("-200.00")


def test_stage_b_09_duplicate_current_grouping_rejected():
    from types import SimpleNamespace
    from app.models.tables import Department
    from app.modules.drg_intelligence.models import (
        DrgIntelCase,
        DrgIntelCaseGrouping,
        DrgIntelGroup,
    )

    dup_groupings = [
        SimpleNamespace(case_id=101, drg_group_id=1),
        SimpleNamespace(case_id=101, drg_group_id=2),
    ]
    with pytest.raises(ValueError, match="duplicate current grouping detected for case_id=101"):
        _build_unique_current_grouping_map(dup_groupings)

    # DB-entry integration test: even when filtering drg_code="BR13", a case with 2 is_current=True groupings
    # (one in BR13, one in FR23) MUST raise ValueError before DRG filtering!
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
                # Filtered to BR13 only (group id=1)
                return _FakeQuery([SimpleNamespace(id=1, drg_version="CHS-DRG 2.0", drg_code="BR13", drg_name="脑卒中", is_surgical=False)])
            if model is DrgIntelCase:
                return _FakeQuery([SimpleNamespace(id=101, department_id=1, month_key="2026-06")])
            if model is DrgIntelCaseGrouping:
                # Case 101 has TWO is_current=True rows: group 1 (BR13) and group 2 (FR23)
                return _FakeQuery([
                    SimpleNamespace(case_id=101, drg_group_id=1, is_current=True),
                    SimpleNamespace(case_id=101, drg_group_id=2, is_current=True),
                ])
            return _FakeQuery([])

    with pytest.raises(ValueError, match="duplicate current grouping detected for case_id=101"):
        identify_high_complexity_pressure(_FakeDB(), drg_code="BR13")  # type: ignore[arg-type]
