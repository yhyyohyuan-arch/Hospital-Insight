import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.modules.drg_intelligence.cost_variance_service import COST_VARIANCE_RULE_VERSION  # noqa: E402
from app.modules.drg_intelligence.opportunity_service import (  # noqa: E402
    SCORE_RULE_VERSION,
    STAGE_B_RULE_VERSION,
    STAGE_C_REASON_CODES,
    STAGE_C_RULE_VERSION,
    build_opportunities_overview,
)


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _login(client: TestClient, u: str, p: str) -> dict:
    r = client.post("/api/v1/auth/login", json={"username": u, "password": p})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_stage_d_01_auth_rbac_and_param_validation(client: TestClient):
    # D-20: Route registered in main.py
    assert "/api/v1/drg-intel/opportunities/overview" in app.openapi()["paths"]

    # D-01: Unauthenticated -> 401
    assert client.get("/api/v1/drg-intel/opportunities/overview").status_code == 401

    # D-02: All-hospital role (dean) without department_id
    h_dean = _login(client, "dean", "Dean@2026")
    r_all = client.get("/api/v1/drg-intel/opportunities/overview", headers=h_dean)
    assert r_all.status_code == 200
    body = r_all.json()
    assert body["policy"] == "DEMO_ONLY"
    assert body["department_scope"] == "all_hospital"
    assert body["department_ids"] == []
    assert body["department_names"] == []

    # D-03: All-hospital role with specific department_id
    r_d1 = client.get("/api/v1/drg-intel/opportunities/overview?department_id=1", headers=h_dean)
    assert r_d1.status_code == 200
    b1 = r_d1.json()
    assert b1["department_scope"] == "single_department"
    assert b1["department_ids"] == [1]
    assert len(b1["department_names"]) == 1

    # D-04 & D-16: dept_director locked to own department across ALL 4 modules
    h_w2 = _login(client, "director_w2", "Dept@2026")
    r_own = client.get("/api/v1/drg-intel/opportunities/overview", headers=h_w2)
    assert r_own.status_code == 200
    b_own = r_own.json()
    assert b_own["department_scope"] == "single_department"
    assert b_own["department_names"] == ["外二科"]
    for mod_name in ("comparable_cost_opportunity", "high_complexity_pressure", "data_quality_blocker", "insufficient_evaluation_sample"):
        for item in b_own["opportunities"][mod_name]["items"]:
            assert item["department_name"] == "外二科"

    # D-05: dept_director cross-department -> 403
    assert client.get("/api/v1/drg-intel/opportunities/overview?department_id=1", headers=h_w2).status_code == 403

    # D-06: Invalid month format & illegal calendar month boundaries -> 422
    for bad_month in ("202606", "2026-00", "2026-13", "abcd-ef"):
        assert client.get(f"/api/v1/drg-intel/opportunities/overview?month={bad_month}", headers=h_dean).status_code == 422


def test_stage_d_02_four_modules_serialization_and_filters(client: TestClient):
    h_dean = _login(client, "dean", "Dean@2026")
    body = client.get("/api/v1/drg-intel/opportunities/overview", headers=h_dean).json()

    # D-07: All 4 modules present with real rule versions
    opps = body["opportunities"]
    assert set(opps.keys()) == {
        "comparable_cost_opportunity",
        "high_complexity_pressure",
        "data_quality_blocker",
        "insufficient_evaluation_sample",
    }
    assert opps["comparable_cost_opportunity"]["rule_version"] == SCORE_RULE_VERSION
    assert opps["high_complexity_pressure"]["rule_version"] == STAGE_B_RULE_VERSION
    assert opps["data_quality_blocker"]["rule_version"] == STAGE_C_RULE_VERSION
    assert opps["insufficient_evaluation_sample"]["rule_version"] == COST_VARIANCE_RULE_VERSION

    # D-08: Stage A complete vs partial separated, string decimal formatting, no _raw leaked
    a_mod = opps["comparable_cost_opportunity"]
    assert a_mod["status"] == "success"
    assert a_mod["count"] > 0
    assert isinstance(a_mod["partial_items"], list)
    for item in a_mod["items"]:
        assert item["score_status"] == "complete"
        assert item["ranking_eligibility"] is True
        assert isinstance(item["priority_score"], str)
        assert isinstance(item["reference_gap_amount"], str)
        assert all(not k.startswith("_raw_") for k in item.keys())

    # D-10, D-13, D-14, D-17: Stage B preserves 8 full-hospital groups, decimal strings, no *_raw leaked
    b_mod = opps["high_complexity_pressure"]
    assert b_mod["status"] == "success"
    assert b_mod["count"] == 8
    for item in b_mod["items"]:
        assert isinstance(item["settled_balance"], str)
        assert isinstance(item["high_complexity_ratio_pct"], str)
        assert all(not k.endswith("_raw") for k in item.keys())

    # D-11 & D-12: C1 non-empty & preserves all 6 reasons; C2 independent
    c1_mod = opps["data_quality_blocker"]
    assert c1_mod["status"] == "success"
    assert c1_mod["count"] > 0
    for item in c1_mod["items"]:
        assert set(item["reason_counts"].keys()) == set(STAGE_C_REASON_CODES)
        assert any(v > 0 for v in item["reason_counts"].values())
        assert "priority_score" not in item and "rank" not in item

    # D-09: Single month triggers C2 (insufficient_evaluation_sample) from sample_sufficient=False
    jun = client.get("/api/v1/drg-intel/opportunities/overview?month=2026-06", headers=h_dean).json()
    c2_jun = jun["opportunities"]["insufficient_evaluation_sample"]
    assert c2_jun["status"] == "success"
    assert c2_jun["count"] > 0
    assert all(it["valid_sample_size"] < 5 for it in c2_jun["items"])

    # D-19: drg_version & drg_code filter propagation
    br13 = client.get(
        "/api/v1/drg-intel/opportunities/overview?drg_version=CHS-DRG%202.0&drg_code=BR13",
        headers=h_dean,
    ).json()
    assert br13["filters"]["drg_version"] == "CHS-DRG 2.0"
    assert br13["filters"]["drg_code"] == "BR13"
    for mod_name in ("comparable_cost_opportunity", "high_complexity_pressure", "data_quality_blocker", "insufficient_evaluation_sample"):
        for it in br13["opportunities"][mod_name]["items"]:
            assert it["drg_code"] == "BR13"


def test_stage_d_03_empty_vs_error_and_db_readonly(client: TestClient):
    h_dean = _login(client, "dean", "Dean@2026")

    # D-15a: Empty result returns HTTP 200 with status="empty" and count=0
    r_empty = client.get("/api/v1/drg-intel/opportunities/overview?drg_code=NONEXISTENT_999", headers=h_dean)
    assert r_empty.status_code == 200
    eb = r_empty.json()
    for mod_name in ("comparable_cost_opportunity", "high_complexity_pressure", "data_quality_blocker", "insufficient_evaluation_sample"):
        assert eb["opportunities"][mod_name]["status"] == "empty"
        assert eb["opportunities"][mod_name]["count"] == 0

    # D-15b: Module exception fails fast (NEVER disguised as HTTP 200 empty)
    with TestClient(app, raise_server_exceptions=False) as err_client:
        with patch(
            "app.modules.drg_intelligence.opportunity_service.identify_high_complexity_pressure",
            side_effect=RuntimeError("simulated stage B failure"),
        ):
            r_err = err_client.get("/api/v1/drg-intel/opportunities/overview", headers=h_dean)
            assert r_err.status_code == 500

    # D-18: Read-only DB verification
    db = SessionLocal()
    try:
        res = build_opportunities_overview(db)
        assert res["policy"] == "DEMO_ONLY"
        assert len(db.new) == 0 and len(db.dirty) == 0 and len(db.deleted) == 0
    finally:
        db.close()


def test_stage_d_04_partial_isolation_c2_multi_dept_and_round_half_up(client: TestClient):
    from decimal import Decimal
    from app.modules.drg_intelligence.opportunity_service import _dec_str, _serialize_stage_a_item

    # Unified ROUND_HALF_UP serialization & no _raw leakage
    assert _dec_str(Decimal("12.345")) == "12.35"
    assert _dec_str(Decimal("-12.345")) == "-12.35"
    assert _dec_str(None) is None
    ser_a = _serialize_stage_a_item({
        "priority_score": 50.005,
        "reference_gap_amount": 100.005,
        "positive_concentration_pct": None,
        "_raw_priority_score": Decimal("50.005"),
        "extra_raw": Decimal("1.0"),
    })
    assert ser_a["priority_score"] == "50.01"
    assert ser_a["reference_gap_amount"] == "100.01"
    assert ser_a["positive_concentration_pct"] is None
    assert "_raw_priority_score" not in ser_a and "extra_raw" not in ser_a

    # C2 multi-department attribution & incomplete department -> unknown + cleared lists
    h_dean = _login(client, "dean", "Dean@2026")
    fake_variance = {
        "strata_diagnostics": [
            {
                "comparison_stratum_key": "CHS-DRG 2.0|BR13|无|无手术",
                "drg_version": "CHS-DRG 2.0",
                "drg_code": "BR13",
                "drg_name": "脑卒中",
                "department_id": 1,
                "department_name": "内一科",
                "valid_sample_size": 3,
                "sample_sufficient": False,
                "conclusion_status": "insufficient_sample",
            },
            {
                "comparison_stratum_key": "CHS-DRG 2.0|FR23|无|无手术",
                "drg_version": "CHS-DRG 2.0",
                "drg_code": "FR23",
                "drg_name": "心衰",
                "department_id": 1,
                "department_name": "内一科",
                "valid_sample_size": 2,
                "sample_sufficient": False,
                "conclusion_status": "insufficient_sample",
            },
        ]
    }
    fake_meta = {
        "CHS-DRG 2.0|BR13|无|无手术": {
            "quality_complete_flags": [True, True, True],
            "department_ids": [1, 2, 1],
            "department_names": ["内一科", "内二科", "内一科"],
            "incomplete_department_case_count": 0,
        },
        "CHS-DRG 2.0|FR23|无|无手术": {
            "quality_complete_flags": [True, True],
            "department_ids": [1],
            "department_names": ["内一科"],
            "incomplete_department_case_count": 1,
        },
    }
    with patch("app.modules.drg_intelligence.opportunity_service.build_cost_variance_overview", return_value=fake_variance), \
         patch("app.modules.drg_intelligence.opportunity_service._collect_stratum_case_metadata", return_value=fake_meta):
        r = client.get("/api/v1/drg-intel/opportunities/overview", headers=h_dean)
        assert r.status_code == 200
        c2 = r.json()["opportunities"]["insufficient_evaluation_sample"]["items"]
        assert len(c2) == 2
        assert c2[0]["department_scope"] == "multi_department"
        assert c2[0]["department_ids"] == [1, 2]
        assert c2[0]["department_id"] is None
        assert c2[1]["department_scope"] == "unknown"
        assert c2[1]["department_ids"] == []
        assert c2[1]["department_names"] == []
