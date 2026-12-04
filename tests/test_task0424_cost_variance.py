import sys
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.main import app  # noqa: E402
from app.modules.drg_intelligence.cost_variance_service import (  # noqa: E402
    analyze_stratum_variance,
    calc_linear_quantile_decimal,
    calc_sample_stdev_and_cv,
)


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _login(client: TestClient, u: str, p: str) -> dict:
    r = client.post("/api/v1/auth/login", json={"username": u, "password": p})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_t0424_01_linear_quantile_sample_stdev_and_empty_upper_group():
    # Linear interpolation quartiles in Decimal
    vals = [Decimal("100.00"), Decimal("200.00"), Decimal("300.00"), Decimal("400.00")]
    assert calc_linear_quantile_decimal(vals, Decimal("0.25")) == Decimal("175.00")
    assert calc_linear_quantile_decimal(vals, Decimal("0.50")) == Decimal("250.00")
    assert calc_linear_quantile_decimal(vals, Decimal("0.75")) == Decimal("325.00")

    # Sample stdev (n-1) & CV
    sd, cv = calc_sample_stdev_and_cv([Decimal("10.00")])
    assert sd is None and cv is None
    sd0, cv0 = calc_sample_stdev_and_cv([Decimal("0.00"), Decimal("0.00")])
    assert sd0 is None and cv0 is None

    sd2, cv2 = calc_sample_stdev_and_cv([Decimal("100.00"), Decimal("200.00")])
    assert sd2 is not None and cv2 is not None

    # Empty upper group (all identical costs -> cost > P75 is empty)
    fake_grp = SimpleNamespace(id=1, drg_version="CHS-DRG 2.0", drg_code="BR13", drg_name="测试", department_id=1)
    fake_cat = SimpleNamespace(id=1, code="DRUG", level1_name="药品费", is_unclassified_bucket=False)
    entries = [
        {
            "case_id": i, "case_uid": f"C-{i}", "month_key": "2026-06", "los_days": 5,
            "actual_total_cost": Decimal("5000.00"), "drg_payable": Decimal("5500.00"),
            "drg_balance": Decimal("500.00"), "cat_costs": {1: Decimal("5000.00")},
        }
        for i in range(5)
    ]
    res = analyze_stratum_variance("CHS-DRG 2.0|BR13|无|无手术", fake_grp, "内一科", entries, [fake_cat])
    assert res["sample_sufficient"] is True
    assert res["upper_group_count"] == 0
    assert res["reference_group_count"] == 5
    assert res["group_comparison_status"] == "empty_upper_group"
    assert res["cost_stats"]["upper_vs_ref_cost_diff"] is None


def test_t0424_02_overview_dynamic_scope_and_reconciliation(client: TestClient):
    h = _login(client, "dean", "Dean@2026")
    body = client.get("/api/v1/drg-intel/cost-variance/overview", headers=h).json()

    assert body["is_demo"] is True
    assert body["policy_status"] == "DEMO_ONLY"
    assert body["stage"] == "Task 04.2.4"

    sc = body["scope_summary"]
    assert sc["total_scoped_cases"] == 600
    assert sc["included_comparable_cases"] + sc["excluded_high_complexity_cases"] + sc["excluded_undetermined_cases"] == 600
    assert sc["included_comparable_cases"] == 445
    assert sc["excluded_high_complexity_cases"] == 117
    assert sc["excluded_undetermined_cases"] == 38
    assert sc["total_strata"] == 48
    assert sc["sufficient_strata"] == 48

    # Verify exact 0.00 reconciliation & structured hypotheses on all ready strata
    for s in body["strata_diagnostics"]:
        if s["conclusion_status"] == "ready":
            assert s["cost_stats"]["reconciliation_diff_yuan"] == 0.0
            assert len(s["objective_facts"]) >= 2
            assert len(s["hypotheses_to_verify"]) >= 1
            h0 = s["hypotheses_to_verify"][0]
            assert {"hypothesis", "evidence_basis", "limitations", "manual_review_requirement"}.issubset(h0.keys())
            for obs in s["high_cost_observation_cases"]:
                assert obs["label"] == "偏高费用统计观察病例"
                assert len(obs["trigger_reasons"]) >= 1

    # Single-month filter -> dynamic excluded counts & insufficient sample strata triggered
    jun = client.get("/api/v1/drg-intel/cost-variance/overview?month=2026-06", headers=h).json()
    jsc = jun["scope_summary"]
    assert jsc["total_scoped_cases"] == 100
    assert jsc["included_comparable_cases"] + jsc["excluded_high_complexity_cases"] + jsc["excluded_undetermined_cases"] == 100
    assert jsc["excluded_high_complexity_cases"] != 117  # dynamically computed
    assert jsc["insufficient_strata"] > 0


def test_t0424_03_rbac_isolation(client: TestClient):
    assert client.get("/api/v1/drg-intel/cost-variance/overview").status_code == 401

    h_w2 = _login(client, "director_w2", "Dept@2026")
    own = client.get("/api/v1/drg-intel/cost-variance/overview", headers=h_w2)
    assert own.status_code == 200
    ob = own.json()
    assert ob["scope_summary"]["total_scoped_cases"] == 75
    assert all(s["department_name"] == "外二科" for s in ob["strata_diagnostics"])

    # Cross-department -> 403
    assert client.get("/api/v1/drg-intel/cost-variance/overview?department_id=1", headers=h_w2).status_code == 403
