import sys
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.main import app  # noqa: E402
from app.modules.drg_intelligence.comparability_service import (  # noqa: E402
    can_cases_compare_directly,
    classify_case_comparability,
    classify_group_heterogeneity,
)


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _login(client: TestClient, u: str, p: str) -> dict:
    r = client.post("/api/v1/auth/login", json={"username": u, "password": p})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_t0423_01_case_comparability_all_rules_and_pairs():
    # Unsettled
    r = classify_case_comparability("missing_payable", Decimal("8000.00"), "CHS-DRG 2.0", "BR13", "low", "无", "无手术")
    assert r["comparability_status"] == "undetermined" and r["comparison_stratum_key"] is None

    # Payable is None or 0
    r = classify_case_comparability("settled", None, "CHS-DRG 2.0", "BR13", "low", "无", "无手术")
    assert r["comparability_status"] == "undetermined" and r["data_anomaly_reason"] == "missing_drg_payable"

    r = classify_case_comparability("settled", Decimal("0.00"), "CHS-DRG 2.0", "BR13", "low", "无", "无手术")
    assert r["comparability_status"] == "undetermined" and r["data_anomaly_reason"] == "zero_or_non_positive_drg_payable"

    # Complexity undetermined
    r = classify_case_comparability("settled", Decimal("8000.00"), "CHS-DRG 2.0", "BR13", "undetermined", None, "无手术")
    assert r["comparability_status"] == "undetermined" and r["comparison_stratum_key"] is None

    # High complexity -> requires_risk_adjustment (descriptive key allowed, never directly comparable)
    r_high = classify_case_comparability("settled", Decimal("15000.00"), "CHS-DRG 2.0", "BY11", "high", "严重并发症", "复杂手术")
    assert r_high["comparability_status"] == "requires_risk_adjustment"
    assert r_high["comparison_stratum_key"] == "CHS-DRG 2.0|BY11|严重并发症|复杂手术"
    assert "未完成风险调整" in r_high["comparability_reason"]

    # Low complexity same DRG vs different DRG / different version
    r_low1 = classify_case_comparability("settled", Decimal("8000.00"), "CHS-DRG 2.0", "BR13", "low", "无", "无手术")
    r_low2 = classify_case_comparability("settled", Decimal("8100.00"), "CHS-DRG 2.0", "BR13", "low", "无", "无手术")
    r_low_diff_drg = classify_case_comparability("settled", Decimal("8100.00"), "CHS-DRG 2.0", "BR23", "low", "无", "无手术")
    r_low_diff_ver = classify_case_comparability("settled", Decimal("8100.00"), "CHS-DRG 1.1", "BR13", "low", "无", "无手术")
    assert r_low1["comparability_status"] == "directly_comparable"
    assert can_cases_compare_directly(r_low1, r_low2)[0] is True
    assert can_cases_compare_directly(r_low1, r_low_diff_drg)[0] is False
    assert can_cases_compare_directly(r_low1, r_low_diff_ver)[0] is False

    # Medium complexity same structure vs different complication / surgery
    r_m1 = classify_case_comparability("settled", Decimal("9000.00"), "CHS-DRG 2.0", "BY11", "medium", "一般并发症", "常规手术")
    r_m2 = classify_case_comparability("settled", Decimal("9200.00"), "CHS-DRG 2.0", "BY11", "medium", "一般并发症", "常规手术")
    r_m_diff_comp = classify_case_comparability("settled", Decimal("9200.00"), "CHS-DRG 2.0", "BY11", "medium", "无", "常规手术")
    r_m_diff_surg = classify_case_comparability("settled", Decimal("9200.00"), "CHS-DRG 2.0", "BY11", "medium", "一般并发症", "无手术")
    assert r_m1["comparability_status"] == "preliminary_comparable"
    assert can_cases_compare_directly(r_m1, r_m2)[0] is True
    assert can_cases_compare_directly(r_m1, r_m_diff_comp)[0] is False
    assert can_cases_compare_directly(r_m1, r_m_diff_surg)[0] is False
    assert can_cases_compare_directly(r_high, r_low1)[0] is False

    # Missing stratum key field & invalid enum
    r_miss = classify_case_comparability("settled", Decimal("8000.00"), "", "BR13", "low", "无", "无手术")
    assert r_miss["comparability_status"] == "undetermined" and r_miss["comparison_stratum_key"] is None

    r_inv = classify_case_comparability("settled", Decimal("8000.00"), "CHS-DRG 2.0", "BR13", "low", "非法枚举", "无手术")
    assert r_inv["comparability_status"] == "undetermined" and r_inv["comparison_stratum_key"] is None


def test_t0423_02_group_heterogeneity_boundaries():
    # valid_n < 5 (even with undetermined cases bringing total >= 5) -> insufficient_sample
    h = classify_group_heterogeneity(high_count=1, medium_count=2, low_count=1, undetermined_count=10)
    assert h["valid_sample_size"] == 4 and h["heterogeneity_level"] == "insufficient_sample"

    # Only 1 tier -> low
    h = classify_group_heterogeneity(high_count=0, medium_count=10, low_count=0, undetermined_count=2)
    assert h["valid_sample_size"] == 10 and h["heterogeneity_level"] == "low"

    # 2 tiers (medium + low, 60% / 40%) -> medium
    h = classify_group_heterogeneity(high_count=0, medium_count=6, low_count=4, undetermined_count=0)
    assert h["heterogeneity_level"] == "medium"

    # High & Low both exist, high_pct == 15.0% (3/20) -> high
    h = classify_group_heterogeneity(high_count=3, medium_count=15, low_count=2, undetermined_count=5)
    assert h["valid_sample_size"] == 20 and h["high_pct"] == 15.0 and h["heterogeneity_level"] == "high"

    # All 3 tiers exist, max_pct < 60% (e.g. 2/20=10%, 11/20=55%, 7/20=35%) -> high
    h = classify_group_heterogeneity(high_count=2, medium_count=11, low_count=7, undetermined_count=0)
    assert h["heterogeneity_level"] == "high"

    # All 3 tiers exist, high_pct < 15% (2/20=10%), max_pct == 60.0% (12/20) -> medium
    h = classify_group_heterogeneity(high_count=2, medium_count=12, low_count=6, undetermined_count=0)
    assert h["medium_pct"] == 60.0 and h["heterogeneity_level"] == "medium"

    # max_pct == 85.0% (17/20), high=0 -> low
    h = classify_group_heterogeneity(high_count=0, medium_count=17, low_count=3, undetermined_count=0)
    assert h["medium_pct"] == 85.0 and h["heterogeneity_level"] == "low"


def test_t0423_03_api_overview_filters_and_rbac(client: TestClient):
    assert client.get("/api/v1/drg-intel/comparability/overview").status_code == 401

    h_dean = _login(client, "dean", "Dean@2026")
    body = client.get("/api/v1/drg-intel/comparability/overview", headers=h_dean).json()
    assert body["is_demo"] is True
    assert body["policy_status"] == "DEMO_ONLY"
    assert body["stage"] == "Task 04.2.3"
    assert body["total_cases"] == 600
    cs = body["comparability_summary"]
    assert cs["directly_comparable"] + cs["preliminary_comparable"] + cs["requires_risk_adjustment"] + cs["undetermined"] == 600
    assert body["heterogeneity_summary"]["total_groups"] == 24

    # Filter by comparability_status
    r_adj = client.get("/api/v1/drg-intel/comparability/overview?comparability_status=requires_risk_adjustment", headers=h_dean).json()
    assert r_adj["total_cases"] == cs["requires_risk_adjustment"]
    assert all(c["comparability_status"] == "requires_risk_adjustment" for c in r_adj["cases"])

    # RBAC: dept_director (外二科, 75 cases, 3 groups)
    h_w2 = _login(client, "director_w2", "Dept@2026")
    w2 = client.get("/api/v1/drg-intel/comparability/overview", headers=h_w2)
    assert w2.status_code == 200
    wb = w2.json()
    assert wb["total_cases"] == 75
    assert wb["heterogeneity_summary"]["total_groups"] == 3
    assert all(g["department_name"] == "外二科" for g in wb["group_heterogeneity"])
    assert all(c["department_name"] == "外二科" for c in wb["cases"])

    # Cross-department -> 403
    assert client.get("/api/v1/drg-intel/comparability/overview?department_id=1", headers=h_w2).status_code == 403
