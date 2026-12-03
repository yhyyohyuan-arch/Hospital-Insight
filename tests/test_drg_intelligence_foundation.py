import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.modules.drg_intelligence.calculations import calc_drg_balance, calc_surplus_ratio_pct  # noqa: E402
from app.modules.drg_intelligence.models import (  # noqa: E402
    DrgIntelCase,
    DrgIntelCaseGrouping,
    DrgIntelClinicalProfile,
    DrgIntelExpenseItem,
    DrgIntelSettlement,
)


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _login(client: TestClient, u: str, p: str) -> dict:
    r = client.post("/api/v1/auth/login", json={"username": u, "password": p})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_01_entity_relations_and_unique_current_grouping(client: TestClient):
    """1. 科室、病组、病例关联正确，且同一病例仅有唯一一条当前有效分组"""
    h = _login(client, "admin", "Admin@2026")
    summary = client.get("/api/v1/drg-intel/foundation/summary", headers=h).json()
    assert summary["is_demo"] is True
    assert summary["counts"]["departments"] == 14
    assert 20 <= summary["counts"]["drg_groups"] <= 30
    assert 500 <= summary["counts"]["cases"] <= 1000
    assert summary["counts"]["expense_categories"] == 8
    assert summary["counts"]["indicator_definitions"] == 12

    db = SessionLocal()
    try:
        cases = db.query(DrgIntelCase).all()
        for c in cases:
            cur_groupings = db.query(DrgIntelCaseGrouping).filter(
                DrgIntelCaseGrouping.case_id == c.id,
                DrgIntelCaseGrouping.is_current == True,  # noqa: E712
            ).count()
            assert cur_groupings == 1
    finally:
        db.close()


def test_02_case_expense_items_reconcile_exact_total_cost(client: TestClient):
    """2. 全部 600 例病例费用明细之和可精确回算病例总费用（0 误差）"""
    db = SessionLocal()
    try:
        settlements = {s.case_id: s for s in db.query(DrgIntelSettlement).all()}
        cases = db.query(DrgIntelCase).all()
        assert len(cases) == 600
        for c in cases:
            items = db.query(DrgIntelExpenseItem).filter(DrgIntelExpenseItem.case_id == c.id).all()
            assert 10 <= len(items) <= 30
            item_sum = round(sum(i.raw_amount for i in items), 2)
            assert abs(item_sum - settlements[c.id].actual_total_cost) < 0.01
    finally:
        db.close()


def test_03_group_summary_reconciles_from_cases(client: TestClient):
    """3. 病组汇总可由病例数据精确回算"""
    h = _login(client, "dean", "Dean@2026")
    groups = client.get("/api/v1/drg-intel/foundation/groups", headers=h).json()
    assert len(groups) == 24
    assert sum(g["case_count"] for g in groups) == 600

    # Verify first group against raw DB
    g0 = groups[0]
    db = SessionLocal()
    try:
        cids = [
            gp.case_id
            for gp in db.query(DrgIntelCaseGrouping).filter(
                DrgIntelCaseGrouping.drg_group_id == g0["drg_group_id"],
                DrgIntelCaseGrouping.is_current == True,  # noqa: E712
            ).all()
        ]
        setts = db.query(DrgIntelSettlement).filter(DrgIntelSettlement.case_id.in_(cids)).all()
        settled = [s for s in setts if s.settlement_status == "settled"]
        from decimal import Decimal
        pay_sum = sum((s.drg_payable for s in settled), Decimal("0.00"))
        cost_settled = sum((s.actual_total_cost for s in settled), Decimal("0.00"))
        assert g0["case_count"] == len(cids)
        assert Decimal(str(g0["drg_payable_total"])) == pay_sum
        assert Decimal(str(g0["drg_balance"])) == pay_sum - cost_settled
    finally:
        db.close()


def test_04_balance_formula_and_05_surplus_missing_zero_handling():
    """4 & 5. 收支差额公式正确，拨付缺失或为 0 时结余比返回 None（不可计算）"""
    assert calc_drg_balance(10000.0, 8500.5) == 1499.5
    assert calc_drg_balance(None, 8500.5) is None
    assert calc_drg_balance(10000.0, None) is None

    assert calc_surplus_ratio_pct(10000.0, 8500.0) == 15.0
    assert calc_surplus_ratio_pct(None, 8500.0) is None
    assert calc_surplus_ratio_pct(0.0, 8500.0) is None

    db = SessionLocal()
    try:
        missing_rows = db.query(DrgIntelSettlement).filter(DrgIntelSettlement.settlement_status == "missing_payable").all()
        zero_rows = db.query(DrgIntelSettlement).filter(DrgIntelSettlement.settlement_status == "zero_payable").all()
        assert len(missing_rows) > 0
        assert len(zero_rows) > 0
        for s in missing_rows:
            assert s.drg_payable is None
            assert s.drg_balance is None
            assert s.surplus_ratio_pct is None
        for s in zero_rows:
            assert s.drg_payable == 0.0
            assert s.surplus_ratio_pct is None
    finally:
        db.close()


def test_06_expense_categories_sum_and_07_unclassified_preserved(client: TestClient):
    """6 & 7. 8 大费用分类合计正确，且未分类费用原样保留在“其他及未分类”"""
    h = _login(client, "ops", "Ops@2026")
    res = client.get("/api/v1/drg-intel/foundation/expense-categories", headers=h).json()
    cats = res["categories"]
    assert len(cats) == 8
    cat_sum = round(sum(c["total_amount"] for c in cats), 2)
    assert abs(cat_sum - res["grand_total_amount"]) < 0.05

    unclassified = next(c for c in cats if c["is_unclassified_bucket"])
    assert unclassified["level1_name"] == "其他及未分类"
    assert unclassified["item_count"] > 0
    assert unclassified["total_amount"] > 0


def test_08_synthetic_data_reproducible(client: TestClient):
    """8. 模拟数据重复生成结果完全一致"""
    h = _login(client, "admin", "Admin@2026")
    before = client.get("/api/v1/drg-intel/foundation/summary", headers=h).json()
    reseed = client.post("/api/v1/drg-intel/foundation/reseed", headers=h)
    assert reseed.status_code == 200
    after = client.get("/api/v1/drg-intel/foundation/summary", headers=h).json()
    assert before["counts"] == after["counts"]
    assert before["economic_summary_settled_only"] == after["economic_summary_settled_only"]


def test_09_month_isolation_and_quality_boundary(client: TestClient):
    """9. 不同月份数据隔离正确，缺失医疗质量数据时严格显示“无法评价”"""
    h = _login(client, "dean", "Dean@2026")
    s_nov = client.get("/api/v1/drg-intel/foundation/summary?month=2026-11", headers=h).json()
    s_oct = client.get("/api/v1/drg-intel/foundation/summary?month=2026-10", headers=h).json()
    assert s_nov["counts"]["cases"] == 100
    assert s_oct["counts"]["cases"] == 100
    assert s_nov["economic_summary_settled_only"]["actual_total_cost"] != s_oct["economic_summary_settled_only"]["actual_total_cost"]

    db = SessionLocal()
    try:
        incomplete = db.query(DrgIntelClinicalProfile).filter(
            DrgIntelClinicalProfile.quality_data_complete == False  # noqa: E712
        ).all()
        assert len(incomplete) > 0
        for p in incomplete:
            assert p.quality_eval_status == "无法评价"
            assert p.has_complication_event is None
            assert p.readmission_30d is None
            assert p.mortality_flag is None
    finally:
        db.close()


def test_10_rbac_isolation_on_drg_intelligence(client: TestClient):
    """10. 权限隔离（未登录 401、科主任跨科 403/404）"""
    assert client.get("/api/v1/drg-intel/foundation/summary").status_code == 401
    h_w2 = _login(client, "director_w2", "Dept@2026")
    own = client.get("/api/v1/drg-intel/foundation/groups", headers=h_w2)
    assert own.status_code == 200
    assert all(g["department_name"] == "外二科" for g in own.json())

    # Cross-department query must be blocked with 403
    cross = client.get("/api/v1/drg-intel/foundation/groups?department_id=1", headers=h_w2)
    assert cross.status_code == 403
