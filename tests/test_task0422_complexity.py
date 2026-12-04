import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.main import app  # noqa: E402
from app.modules.drg_intelligence.complexity_service import (  # noqa: E402
    COMPLEXITY_RULE_VERSION,
    classify_case_complexity,
)


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _login(client: TestClient, u: str, p: str) -> dict:
    r = client.post("/api/v1/auth/login", json={"username": u, "password": p})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_t0422_01_pure_classifier_all_rules_and_edges():
    # 1. Four normal tiers
    t, b, a = classify_case_complexity("严重并发症", "复杂手术", is_surgical_group=True)
    assert t == "high" and a is None and "严重并发症" in b

    t, b, a = classify_case_complexity("一般并发症", "常规手术", is_surgical_group=True)
    assert t == "medium" and a is None

    t, b, a = classify_case_complexity("无", "无手术", is_surgical_group=False)
    assert t == "low" and a is None

    # 2. 严重并发症 + 无手术 -> high
    t, _, a = classify_case_complexity("严重并发症", "无手术", is_surgical_group=False)
    assert t == "high" and a is None

    # 3. 无并发症 + 复杂手术 -> high
    t, _, a = classify_case_complexity("无", "复杂手术", is_surgical_group=True)
    assert t == "high" and a is None

    # 4. 一般并发症 + 常规手术 -> medium
    t, _, a = classify_case_complexity("一般并发症", "常规手术", is_surgical_group=True)
    assert t == "medium" and a is None

    # 5. Missing required fields -> undetermined
    t, _, a = classify_case_complexity(None, "无手术", is_surgical_group=False)
    assert t == "undetermined" and a == "missing_required_field:complication_level"

    t, _, a = classify_case_complexity("无", None, is_surgical_group=False)
    assert t == "undetermined" and a == "missing_required_field:surgery_complexity"

    t, _, a = classify_case_complexity("", "", is_surgical_group=False)
    assert t == "undetermined" and a == "missing_required_field:complication_level,surgery_complexity"

    # 6. Invalid enum values -> undetermined (never default to 无/low)
    t, _, a = classify_case_complexity("未知等级", "无手术", is_surgical_group=False)
    assert t == "undetermined" and a == "invalid_enum_value:complication_level=未知等级"

    t, _, a = classify_case_complexity("无", "特级手术", is_surgical_group=True)
    assert t == "undetermined" and a == "invalid_enum_value:surgery_complexity=特级手术"

    # 7. Surgical attribute conflicts -> undetermined
    t, _, a = classify_case_complexity("无", "常规手术", is_surgical_group=False)
    assert t == "undetermined" and a == "unsupported_combination:non_surgical_group_with_常规手术"

    t, _, a = classify_case_complexity("无", "无手术", is_surgical_group=True)
    assert t == "undetermined" and a == "unsupported_combination:surgical_group_with_无手术"

    # 8. Pure function signature strictly excludes age / los_days -> changing age/los cannot affect tier
    import inspect
    params = set(inspect.signature(classify_case_complexity).parameters.keys())
    assert "age" not in params and "los_days" not in params and "gender" not in params


def test_t0422_02_overview_conservation_and_policy_meta(client: TestClient):
    h = _login(client, "dean", "Dean@2026")
    res = client.get("/api/v1/drg-intel/complexity/overview", headers=h)
    assert res.status_code == 200
    body = res.json()

    assert body["is_demo"] is True
    assert body["policy_status"] == "DEMO_ONLY"
    assert body["complexity_rule_version"] == COMPLEXITY_RULE_VERSION
    assert body["stage"] == "Task 04.2.2"
    assert body["total_cases"] == 600

    ts = body["tier_summary"]
    assert ts["high"] + ts["medium"] + ts["low"] + ts["undetermined"] == ts["total"] == 600
    assert ts["undetermined"] == 16  # 16 cases missing complication_level
    assert len(body["cases"]) == 600

    # Group & department rollups conserve total 600
    assert sum(g["total"] for g in body["group_distribution"]) == 600
    assert sum(d["total"] for d in body["department_distribution"]) == 600

    # No Task 04.2.3/04.2.4 fields leaked prematurely
    sample_case = body["cases"][0]
    assert "comparison_stratum_key" not in sample_case
    assert "comparability_status" not in sample_case
    assert "drg_balance" not in sample_case

    # Tier filter works
    und = client.get("/api/v1/drg-intel/complexity/overview?complexity_tier=undetermined", headers=h).json()
    assert und["total_cases"] == 16
    assert all(c["complexity_tier"] == "undetermined" for c in und["cases"])


def test_t0422_03_rbac_all_roles_and_dept_isolation(client: TestClient):
    assert client.get("/api/v1/drg-intel/complexity/overview").status_code == 401

    for u, p in [("dean", "Dean@2026"), ("ops", "Ops@2026"), ("auditor", "Audit@2026")]:
        h = _login(client, u, p)
        r = client.get("/api/v1/drg-intel/complexity/overview", headers=h)
        assert r.status_code == 200 and r.json()["total_cases"] == 600

    h_w2 = _login(client, "director_w2", "Dept@2026")
    own = client.get("/api/v1/drg-intel/complexity/overview", headers=h_w2)
    assert own.status_code == 200
    ob = own.json()
    assert ob["total_cases"] == 75
    assert len(ob["department_distribution"]) == 1
    assert ob["department_distribution"][0]["department_name"] == "外二科"
    assert all(c["department_name"] == "外二科" for c in ob["cases"])

    # Cross-department filter -> 403
    assert client.get("/api/v1/drg-intel/complexity/overview?department_id=1", headers=h_w2).status_code == 403
