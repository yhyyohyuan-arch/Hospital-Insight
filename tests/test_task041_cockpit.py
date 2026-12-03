import sys
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _login(client: TestClient, u: str, p: str) -> dict:
    r = client.post("/api/v1/auth/login", json={"username": u, "password": p})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_c01_cockpit_overview_kpis_and_policy_meta(client: TestClient):
    h = _login(client, "dean", "Dean@2026")
    res = client.get("/api/v1/drg-intel/cockpit/overview", headers=h)
    assert res.status_code == 200
    body = res.json()

    assert body["is_demo"] is True
    assert body["grouping_scheme"] == "CHS-DRG 2.0"
    assert body["policy_status"] == "DEMO_ONLY"
    assert "模拟数据标签" in body["policy_disclaimer"]

    assert body["kpis"]["case_count"] == 600
    assert body["kpis"]["missing_payable_count"] == 15
    assert body["kpis"]["zero_payable_count"] == 7
    assert len(body["group_ranking"]) == 24
    assert len(body["department_cross"]) == 9
    assert len(body["monthly_trend"]) == 6
    assert sum(x["count"] for x in body["outcome_distribution"]) == 24


def test_c02_multidimensional_sorting_and_month_filter(client: TestClient):
    h = _login(client, "ops", "Ops@2026")
    for sort_key in ("priority_score", "drg_balance", "loss_case_ratio", "case_count", "cost_cv_pct", "trend_delta"):
        r = client.get(f"/api/v1/drg-intel/cockpit/overview?sort_by={sort_key}", headers=h)
        assert r.status_code == 200
        assert len(r.json()["group_ranking"]) == 24

    nov = client.get("/api/v1/drg-intel/cockpit/overview?month=2026-11", headers=h).json()
    assert nov["kpis"]["case_count"] == 100
    # Verify single-month low-sample groups (<5 cases) are demoted to 样本或数据不足
    low_sample = [g for g in nov["group_ranking"] if g["case_count"] < 5]
    assert len(low_sample) > 0
    for g in low_sample:
        assert g["priority_tier"] in ("样本或数据不足", "数据不足/无法判断")


def test_c03_cockpit_group_detail_and_expense_reconciliation(client: TestClient):
    h = _login(client, "dean", "Dean@2026")
    res = client.get("/api/v1/drg-intel/cockpit/groups/MC19", headers=h)
    assert res.status_code == 200
    body = res.json()

    assert body["is_demo"] is True
    assert body["policy_status"] == "DEMO_ONLY"
    assert body["group"]["drg_code"] == "MC19"
    assert body["summary"]["case_count"] == len(body["cases"]) == 25
    assert len(body["expense_breakdown"]) == 8

    cat_sum = sum((Decimal(str(c["total_amount"])) for c in body["expense_breakdown"]), Decimal("0.00"))
    assert cat_sum == Decimal(str(body["summary"]["actual_total_cost_all"]))
    assert body["next_stage_reserved"]["stage"] == "Task 04.2"


def test_c04_cockpit_rbac_isolation(client: TestClient):
    assert client.get("/api/v1/drg-intel/cockpit/overview").status_code == 401
    assert client.get("/api/v1/drg-intel/cockpit/groups/MC19").status_code == 401

    h_w2 = _login(client, "director_w2", "Dept@2026")
    own = client.get("/api/v1/drg-intel/cockpit/overview", headers=h_w2)
    assert own.status_code == 200
    obody = own.json()
    assert obody["kpis"]["case_count"] == 75
    assert len(obody["group_ranking"]) == 3
    assert all(g["department_name"] == "外二科" for g in obody["group_ranking"])

    # Cross-department filter -> 403
    assert client.get("/api/v1/drg-intel/cockpit/overview?department_id=1", headers=h_w2).status_code == 403
    # Own group detail -> 200; Cross-department group detail (BR13 belongs to 内一科) -> 404
    assert client.get("/api/v1/drg-intel/cockpit/groups/MC19", headers=h_w2).status_code == 200
    assert client.get("/api/v1/drg-intel/cockpit/groups/BR13", headers=h_w2).status_code == 404
