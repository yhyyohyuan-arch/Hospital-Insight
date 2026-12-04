import sqlite3
import sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
DB_PATH = ROOT / "data" / "hospital_insight.db"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.main import app  # noqa: E402

TWO = Decimal("0.01")
ZERO = Decimal("0.00")

REQUIRED_EVIDENCE_FIELDS = {
    "focus_type",
    "drg_code",
    "drg_name",
    "trigger_rule",
    "observed_metric",
    "observed_value",
    "comparison_baseline",
    "data_source",
    "sample_size",
    "evidence_limitation",
    "priority_level",
}


def _D(v):
    return Decimal(str(v)).quantize(TWO, rounding=ROUND_HALF_UP)


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _login(client: TestClient, u: str, p: str) -> dict:
    r = client.post("/api/v1/auth/login", json={"username": u, "password": p})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_t0412_01_data_quality_focus_and_evidence_schema(client: TestClient):
    h = _login(client, "dean", "Dean@2026")
    body = client.get("/api/v1/drg-intel/cockpit/overview", headers=h).json()
    fh = body["focus_highlights"]

    assert set(fh.keys()) == {
        "highest_pressure",
        "deteriorating",
        "high_volume_pressure",
        "high_dispersion",
        "data_quality",
    }
    assert len(fh["data_quality"]) > 0

    for ftype, items in fh.items():
        for item in items:
            assert REQUIRED_EVIDENCE_FIELDS.issubset(item.keys()), f"Missing fields in {ftype}"
            assert item["focus_type"] == ftype
            assert item["sample_size"] == item["case_count"]
            assert item["evidence_limitation"]

    # Data quality boundary rules: missing != loss, zero_payable != violation, unevaluable != clinical abnormality
    for dq in fh["data_quality"]:
        lim = dq["evidence_limitation"]
        assert "不认定为经营亏损" in lim
        assert "不直接认定为医保违规" in lim
        assert "不认定为医疗质量异常" in lim
        assert "不生成虚假经营风险分" in lim


def test_t0412_02_cost_calibers_match_sql_decimal(client: TestClient):
    h = _login(client, "dean", "Dean@2026")
    body = client.get("/api/v1/drg-intel/cockpit/overview", headers=h).json()

    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    # Verify KPI totals
    kpis = body["kpis"]
    assert _D(kpis["actual_total_cost_all"]) == Decimal("5115960.28")
    assert _D(kpis["actual_total_cost_settled"]) == Decimal("4922835.64")
    assert _D(kpis["actual_total_cost_unsettled"]) == Decimal("193124.64")
    assert _D(kpis["actual_total_cost_all"]) == _D(kpis["actual_total_cost_settled"]) + _D(kpis["actual_total_cost_unsettled"])
    assert kpis["settled_case_count"] == 578
    assert kpis["unsettled_case_count"] == 22

    # Verify group_ranking & department_cross no longer use ambiguous actual_total_cost
    grp_sum_all = ZERO
    grp_sum_settled = ZERO
    grp_sum_unsettled = ZERO
    for g in body["group_ranking"]:
        assert "actual_total_cost" not in g
        assert "actual_total_cost_all" in g
        assert "actual_total_cost_settled" in g
        assert "actual_total_cost_unsettled" in g
        assert "drg_payable_settled" in g
        assert "drg_balance_settled" in g
        assert g["settled_case_count"] + g["unsettled_case_count"] == g["case_count"]
        assert _D(g["actual_total_cost_all"]) == _D(g["actual_total_cost_settled"]) + _D(g["actual_total_cost_unsettled"])
        assert _D(g["drg_balance_settled"]) == _D(g["drg_payable_settled"]) - _D(g["actual_total_cost_settled"])
        grp_sum_all += _D(g["actual_total_cost_all"])
        grp_sum_settled += _D(g["actual_total_cost_settled"])
        grp_sum_unsettled += _D(g["actual_total_cost_unsettled"])

    assert grp_sum_all == Decimal("5115960.28")
    assert grp_sum_settled == Decimal("4922835.64")
    assert grp_sum_unsettled == Decimal("193124.64")

    dept_sum_all = ZERO
    dept_sum_settled = ZERO
    dept_sum_unsettled = ZERO
    for d in body["department_cross"]:
        assert "actual_total_cost" not in d
        assert d["settled_case_count"] + d["unsettled_case_count"] == d["case_count"]
        assert _D(d["actual_total_cost_all"]) == _D(d["actual_total_cost_settled"]) + _D(d["actual_total_cost_unsettled"])
        assert _D(d["drg_balance_settled"]) == _D(d["drg_payable_settled"]) - _D(d["actual_total_cost_settled"])
        dept_sum_all += _D(d["actual_total_cost_all"])
        dept_sum_settled += _D(d["actual_total_cost_settled"])
        dept_sum_unsettled += _D(d["actual_total_cost_unsettled"])

    assert dept_sum_all == Decimal("5115960.28")
    assert dept_sum_settled == Decimal("4922835.64")
    assert dept_sum_unsettled == Decimal("193124.64")
    conn.close()


def test_t0412_03_case_outcome_distribution_and_filters(client: TestClient):
    h = _login(client, "dean", "Dean@2026")
    body = client.get("/api/v1/drg-intel/cockpit/overview", headers=h).json()
    cd = body["case_outcome_distribution"]

    assert cd["profitable"] == 272
    assert cd["loss"] == 306
    assert cd["break_even"] == 0
    assert cd["undetermined"] == 22
    assert cd["total"] == 600
    assert cd["profitable"] + cd["loss"] + cd["break_even"] + cd["undetermined"] == cd["total"]

    # Month filter check
    jun = client.get("/api/v1/drg-intel/cockpit/overview?month=2026-06", headers=h).json()
    jun_cd = jun["case_outcome_distribution"]
    assert jun_cd["total"] == 100
    assert jun_cd["undetermined"] == 3
    assert jun_cd["profitable"] + jun_cd["loss"] + jun_cd["break_even"] + jun_cd["undetermined"] == 100


def test_t0412_04_dept_director_isolation_and_ranking_stability(client: TestClient):
    h_dean = _login(client, "dean", "Dean@2026")
    dean_body = client.get("/api/v1/drg-intel/cockpit/overview", headers=h_dean).json()
    # Priority score ranking top-3 unchanged from Task 04.1
    assert [g["drg_code"] for g in dean_body["group_ranking"][:3]] == ["NB13", "BY11", "DF29"]
    assert dean_body["group_ranking"][0]["priority_score"] == 84.08

    # Dept director (外二科, dept_id=4, 75 cases)
    h_w2 = _login(client, "director_w2", "Dept@2026")
    w2_body = client.get("/api/v1/drg-intel/cockpit/overview", headers=h_w2).json()
    w2_cd = w2_body["case_outcome_distribution"]
    assert w2_cd["total"] == 75
    assert w2_cd["profitable"] + w2_cd["loss"] + w2_cd["break_even"] + w2_cd["undetermined"] == 75
    assert w2_cd["undetermined"] == 1
    assert all(g["department_name"] == "外二科" for g in w2_body["focus_highlights"]["data_quality"])
