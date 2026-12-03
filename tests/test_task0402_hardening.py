import sqlite3
import sys
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import PROJECT_ROOT  # noqa: E402
from app.core.database import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.modules.drg_intelligence.calculations import (  # noqa: E402
    calc_drg_balance,
    calc_surplus_ratio_pct,
    sum_money,
    to_decimal,
)
from app.modules.drg_intelligence.models import (  # noqa: E402
    DrgIntelCase,
    DrgIntelCaseGrouping,
    DrgIntelExpenseItem,
    DrgIntelGroup,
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


def test_h01_and_h02_db_partial_unique_index_and_historical_groupings():
    """1 & 2. 数据库部分唯一索引强制同一病例仅允许 1 条当前有效分组，同时允许多条历史分组"""
    db = SessionLocal()
    try:
        case = db.query(DrgIntelCase).first()
        grp = db.query(DrgIntelGroup).first()
        assert case is not None and grp is not None

        # Inserting a 2nd is_current=True grouping for the same case MUST fail at DB level
        dup_current = DrgIntelCaseGrouping(
            case_id=case.id,
            drg_group_id=grp.id,
            drg_version="CHS-DRG 2.0",
            is_current=True,
            grouping_status="grouped",
            rule_version="test_dup",
        )
        db.add(dup_current)
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()

        # Inserting multiple historical (is_current=False) groupings MUST succeed
        hist1 = DrgIntelCaseGrouping(
            case_id=case.id,
            drg_group_id=grp.id,
            drg_version="CHS-DRG 1.1",
            is_current=False,
            grouping_status="grouped",
            rule_version="test_hist_1",
        )
        hist2 = DrgIntelCaseGrouping(
            case_id=case.id,
            drg_group_id=grp.id,
            drg_version="CHS-DRG 1.0",
            is_current=False,
            grouping_status="grouped",
            rule_version="test_hist_2",
        )
        db.add_all([hist1, hist2])
        db.flush()
        assert hist1.id is not None and hist2.id is not None
        # Clean up test-only historical rows so 600 baseline rows stay untouched
        db.rollback()
    finally:
        db.close()


def test_h03_decimal_precision_calculations():
    """3. Decimal 精确金额计算测试（无 IEEE-754 浮点漂移）"""
    assert sum_money(["0.10", "0.20"]) == Decimal("0.30")
    assert sum_money([Decimal("1000.005"), Decimal("0.005")]) == Decimal("1000.02")
    assert to_decimal("12.345") == Decimal("12.35")
    assert calc_drg_balance(Decimal("8800.10"), Decimal("8800.20")) == Decimal("-0.10")
    assert calc_drg_balance(None, Decimal("100.00")) is None
    assert calc_surplus_ratio_pct(None, Decimal("100.00")) is None
    assert calc_surplus_ratio_pct(Decimal("0.00"), Decimal("100.00")) is None


def test_h04_and_h05_migration_schema_and_600_case_reconciliation():
    """4 & 5. 验证 NUMERIC(14,2) 列类型、部分唯一索引及 600 例零误差回算"""
    db_path = PROJECT_ROOT / "data" / "hospital_insight.db"
    conn = sqlite3.connect(str(db_path))
    try:
        sett_cols = {r[1]: r[2].upper() for r in conn.execute("PRAGMA table_info(drg_intel_settlements)").fetchall()}
        assert "NUMERIC" in sett_cols["drg_payable"]
        assert "NUMERIC" in sett_cols["actual_total_cost"]
        assert "NUMERIC" in sett_cols["drg_balance"]

        item_cols = {r[1]: r[2].upper() for r in conn.execute("PRAGMA table_info(drg_intel_expense_items)").fetchall()}
        assert "NUMERIC" in item_cols["raw_amount"]
        assert "NUMERIC" in item_cols["unit_price"]

        idx_sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' AND name='uq_drg_intel_case_current_group'"
        ).fetchone()
        assert idx_sql is not None and "UNIQUE" in idx_sql[0].upper() and "WHERE" in idx_sql[0].upper()
    finally:
        conn.close()

    db = SessionLocal()
    try:
        assert db.query(DrgIntelCase).count() == 600
        assert db.query(DrgIntelSettlement).count() == 600
        items_sum = sum_money(r[0] for r in db.query(DrgIntelExpenseItem.raw_amount).all())
        cost_sum = sum_money(r[0] for r in db.query(DrgIntelSettlement.actual_total_cost).all())
        assert items_sum == cost_sum
        assert items_sum > Decimal("0.00")
    finally:
        db.close()


def test_h06_summary_dept_director_metadata_scope(client: TestClient):
    """6. summary 接口对科主任严格隔离科室与病组元数据计数，对院长保留全院统计"""
    h_dean = _login(client, "dean", "Dean@2026")
    dean_sum = client.get("/api/v1/drg-intel/foundation/summary", headers=h_dean).json()
    assert dean_sum["scope_label"] == "全院范围"
    assert dean_sum["counts"]["departments"] == 14
    assert dean_sum["counts"]["drg_groups"] == 24
    assert dean_sum["counts"]["cases"] == 600

    h_w2 = _login(client, "director_w2", "Dept@2026")
    w2_sum = client.get("/api/v1/drg-intel/foundation/summary", headers=h_w2).json()
    assert w2_sum["scope_label"] == "所属科室范围"
    assert w2_sum["counts"]["departments"] == 1
    assert w2_sum["counts"]["drg_groups"] == 3  # 外二科有 3 个 DRG 病组（MC19, LU19, LS13）
    assert w2_sum["counts"]["cases"] == 75


def test_h07_and_h08_data_center_quality_and_module_rbac(client: TestClient):
    """7 & 8. data-center/quality 及同模块所有只读/写入接口严格执行最小权限原则"""
    # Unauthenticated -> 401
    for ep in (
        "/api/v1/data-center/quality",
        "/api/v1/data-center/batches",
        "/api/v1/data-center/templates/ops",
        "/api/v1/data-center/mappings/departments",
        "/api/v1/data-center/mappings/fee-categories",
    ):
        assert client.get(ep).status_code == 401

    # Dept director (外二科主任) -> 403 across ALL data-center endpoints
    h_w2 = _login(client, "director_w2", "Dept@2026")
    for ep in (
        "/api/v1/data-center/quality",
        "/api/v1/data-center/quality?batch_id=1",
        "/api/v1/data-center/batches",
        "/api/v1/data-center/templates/ops",
        "/api/v1/data-center/mappings/departments",
        "/api/v1/data-center/mappings/fee-categories",
    ):
        assert client.get(ep, headers=h_w2).status_code == 403, f"Expected 403 for director_w2 on {ep}"
    assert client.post("/api/v1/data-center/demo/reset", headers=h_w2).status_code == 403

    # Dean & Compliance Auditor -> 200 on read endpoints, 403 on write endpoints
    for uname, pwd in (("dean", "Dean@2026"), ("auditor", "Audit@2026")):
        h = _login(client, uname, pwd)
        assert client.get("/api/v1/data-center/quality", headers=h).status_code == 200
        assert client.get("/api/v1/data-center/batches", headers=h).status_code == 200
        assert client.post("/api/v1/data-center/demo/reset", headers=h).status_code == 403


def test_h09_drg_demo_policy_disclaimer(client: TestClient):
    """9. DRG summary / groups / cases / expense-categories 均返回明确的演示政策边界声明"""
    h = _login(client, "dean", "Dean@2026")

    def _assert_policy_meta(obj: dict):
        assert obj["is_demo"] is True
        assert obj["grouping_scheme"] == "CHS-DRG 2.0"
        assert obj["policy_status"] == "DEMO_ONLY"
        assert "模拟数据标签" in obj["policy_disclaimer"]

    _assert_policy_meta(client.get("/api/v1/drg-intel/foundation/summary", headers=h).json())
    _assert_policy_meta(client.get("/api/v1/drg-intel/foundation/expense-categories", headers=h).json())

    groups = client.get("/api/v1/drg-intel/foundation/groups", headers=h).json()
    assert len(groups) == 24
    _assert_policy_meta(groups[0])

    case_res = client.get("/api/v1/drg-intel/foundation/cases/DI-202606-0001", headers=h).json()
    _assert_policy_meta(case_res)
