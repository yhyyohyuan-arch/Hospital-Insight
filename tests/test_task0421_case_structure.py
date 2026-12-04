import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.main import app  # noqa: E402
from app.modules.drg_intelligence.case_structure_service import (  # noqa: E402
    bucket_age,
    bucket_los,
    classify_other_diags,
)


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _login(client: TestClient, u: str, p: str) -> dict:
    r = client.post("/api/v1/auth/login", json={"username": u, "password": p})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_t0421_01_pure_functions_boundaries():
    # Age buckets & missing
    assert bucket_age(None) == "缺失"
    assert bucket_age(0) == "<18岁"
    assert bucket_age(17) == "<18岁"
    assert bucket_age(18) == "18-44岁"
    assert bucket_age(44) == "18-44岁"
    assert bucket_age(45) == "45-64岁"
    assert bucket_age(64) == "45-64岁"
    assert bucket_age(65) == "65-74岁"
    assert bucket_age(74) == "65-74岁"
    assert bucket_age(75) == "≥75岁"

    # LOS buckets & missing
    assert bucket_los(None) == "缺失"
    assert bucket_los(5) == "≤5天"
    assert bucket_los(6) == "6-10天"
    assert bucket_los(10) == "6-10天"
    assert bucket_los(11) == "11-15天"
    assert bucket_los(15) == "11-15天"
    assert bucket_los(16) == ">15天"

    # other_diags 3-state & edge formats
    assert classify_other_diags(None)[0] == "unrecorded_unconfirmed"
    assert classify_other_diags("")[0] == "unrecorded_unconfirmed"
    assert classify_other_diags("   ")[0] == "unrecorded_unconfirmed"
    assert classify_other_diags("[]")[0] == "unrecorded_unconfirmed"
    assert classify_other_diags("{}")[0] == "unrecorded_unconfirmed"
    assert classify_other_diags("[invalid_json")[0] == "unrecorded_unconfirmed"
    assert classify_other_diags("无")[0] == "confirmed_none"
    assert classify_other_diags("NONE_CONFIRMED")[0] == "confirmed_none"
    assert classify_other_diags("I10.x00 原发性高血压")[0] == "has_other_diags"
    assert classify_other_diags('["I10.x00 原发性高血压"]')[0] == "has_other_diags"


def test_t0421_02_overview_full_hospital_and_demo_policy(client: TestClient):
    h = _login(client, "dean", "Dean@2026")
    res = client.get("/api/v1/drg-intel/case-structure/overview", headers=h)
    assert res.status_code == 200
    body = res.json()

    assert body["is_demo"] is True
    assert body["policy_status"] == "DEMO_ONLY"
    assert body["stage"] == "Task 04.2.1"
    assert body["total_cases"] == 600
    assert "CHS-DRG 2.0" in body["versions_available"]

    # Demographics missing explicitly preserved
    age_map = {x["label"]: x["count"] for x in body["demographics"]["age_distribution"]}
    assert sum(age_map.values()) == 600
    assert age_map["缺失"] == 11

    gender_map = {x["label"]: x["count"] for x in body["demographics"]["gender_distribution"]}
    assert sum(gender_map.values()) == 600
    assert gender_map["缺失"] == 12

    # Surgery applicability
    surg = body["surgery_structure"]
    assert surg["surgical_group_cases"] == 225
    assert surg["non_surgical_group_cases"] == 375
    app_info = surg["surgery_code_applicability"]
    assert app_info["surgical_code_present"] == 225
    assert app_info["surgical_code_missing"] == 0
    assert app_info["non_surgical_not_applicable"] == 375

    # Complication missing preserved
    comp_map = {x["label"]: x["count"] for x in body["complication_structure"]["distribution"]}
    assert sum(comp_map.values()) == 600
    assert comp_map["缺失"] == 16

    # Other diags 3-state
    od = body["other_diags_structure"]
    assert od["has_other_diags"] == 379
    assert od["confirmed_none"] == 0
    assert od["unrecorded_unconfirmed"] == 221
    assert "合并症发生率" in od["notice"]

    # Main diagnosis 1:1 binding notice
    assert "1:1 绑定" in body["main_diagnosis_structure"]["binding_notice"]
    assert len(body["main_diagnosis_structure"]["items"]) == 24

    # LOS distribution
    los_map = {x["label"]: x["count"] for x in body["los_distribution"]["distribution"]}
    assert sum(los_map.values()) == 600


def test_t0421_03_filters_and_rbac_isolation(client: TestClient):
    # Unauthenticated -> 401
    assert client.get("/api/v1/drg-intel/case-structure/overview").status_code == 401

    h_dean = _login(client, "dean", "Dean@2026")
    # Month filter
    jun = client.get("/api/v1/drg-intel/case-structure/overview?month=2026-06", headers=h_dean).json()
    assert jun["total_cases"] == 100
    # Department filter
    d1 = client.get("/api/v1/drg-intel/case-structure/overview?department_id=1", headers=h_dean).json()
    assert d1["total_cases"] == 100
    # DRG code filter
    by11 = client.get("/api/v1/drg-intel/case-structure/overview?drg_code=BY11", headers=h_dean).json()
    assert by11["total_cases"] == 25
    # Non-existent DRG version filter -> empty
    bad_ver = client.get("/api/v1/drg-intel/case-structure/overview?drg_version=UNKNOWN_V9", headers=h_dean).json()
    assert bad_ver["total_cases"] == 0

    # Dept director (外二科, dept_id=4, 75 cases)
    h_w2 = _login(client, "director_w2", "Dept@2026")
    own = client.get("/api/v1/drg-intel/case-structure/overview", headers=h_w2)
    assert own.status_code == 200
    assert own.json()["total_cases"] == 75
    assert len(own.json()["department_structure_summary"]) == 1
    assert own.json()["department_structure_summary"][0]["department_name"] == "外二科"

    # Cross-department access -> 403
    assert client.get("/api/v1/drg-intel/case-structure/overview?department_id=1", headers=h_w2).status_code == 403
