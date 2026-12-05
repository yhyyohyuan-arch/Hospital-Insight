"""Comprehensive API, RBAC/IDOR, and Closed-Loop tests for Next Release Stages B-G."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.modules.executive_brief.service import reset_brief_status_store

client = TestClient(app)


def _login(username: str, password: str) -> dict:
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def _clean_brief_store():
    reset_brief_status_store()
    yield
    reset_brief_status_store()


def test_stage_b_cockpit_and_metric_registry_api():
    headers = _login("dean", "Dean@2026")

    m_resp = client.get("/api/v1/analysis/metrics", headers=headers)
    assert m_resp.status_code == 200
    assert m_resp.json()["count"] >= 16

    c_resp = client.get("/api/v1/analysis/cockpit", headers=headers)
    assert c_resp.status_code == 200
    data = c_resp.json()
    assert data["demo_only"] is True
    assert data["department_scope"] == "all_hospital"
    assert len(data["kpis"]) == 4
    assert len(data["trends"]) > 0
    assert data["drg_summary"]["entry_route"] == "/drg-intelligence"


def test_stage_c_executive_brief_dual_state_and_multi_user_isolation():
    dean_headers = _login("dean", "Dean@2026")
    ops_headers = _login("admin", "Admin@2026")

    resp = client.get("/api/v1/executive-briefs", headers=dean_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["default_limit"] == 3
    assert 1 <= body["count"] <= 3
    first = body["items"][0]
    brief_id = first["brief_id"]
    assert first["business_status"] == "active"
    assert first["user_read_status"] == "unread"

    # Dean marks personal read_status -> acknowledged
    r_resp = client.post(
        f"/api/v1/executive-briefs/{brief_id}/read-status",
        json={"user_read_status": "acknowledged"},
        headers=dean_headers,
    )
    assert r_resp.status_code == 200
    assert r_resp.json()["item"]["user_read_status"] == "acknowledged"
    assert r_resp.json()["item"]["business_status"] == "active"

    # Another user (ops_manager) still sees user_read_status == unread (per-user isolation)
    ops_list = client.get("/api/v1/executive-briefs", headers=ops_headers).json()["items"]
    ops_match = next(b for b in ops_list if b["brief_id"] == brief_id)
    assert ops_match["user_read_status"] == "unread"

    # Business lifecycle: active -> dismissed, then dismissed -> active (forbidden 400)
    d_resp = client.post(
        f"/api/v1/executive-briefs/{brief_id}/business-status",
        json={"business_status": "dismissed"},
        headers=dean_headers,
    )
    assert d_resp.status_code == 200
    assert d_resp.json()["item"]["business_status"] == "dismissed"

    bad_resp = client.post(
        f"/api/v1/executive-briefs/{brief_id}/business-status",
        json={"business_status": "active"},
        headers=dean_headers,
    )
    assert bad_resp.status_code == 400


def test_stage_b_d_full_month_and_mtd_comparable_window():
    from datetime import date
    from app.models.tables import DailyOperationalRecord
    from app.modules.analysis_core.service import _aggregate_rows, _build_comparable_previous

    dean_headers = _login("dean", "Dean@2026")

    # Clean DEMO DB: 2026-11 is a full month -> full_month_mom against 2026-10
    cockpit_nov = client.get("/api/v1/analysis/cockpit?month=2026-11", headers=dean_headers).json()
    assert cockpit_nov["is_partial_month"] is False
    assert cockpit_nov["comparison_basis"] == "full_month_mom"
    assert cockpit_nov["comparison_period"] == "2026-10"

    # Synthetic partial month (2026-12-01..2026-12-05) -> must compare MTD against 2026-11-01..2026-11-05
    r_nov_1 = DailyOperationalRecord(record_date=date(2026, 11, 1), department_id=1, batch_id=1, medical_revenue=100000.0)
    r_nov_20 = DailyOperationalRecord(record_date=date(2026, 11, 20), department_id=1, batch_id=1, medical_revenue=900000.0)
    r_dec_1 = DailyOperationalRecord(record_date=date(2026, 12, 1), department_id=1, batch_id=1, medical_revenue=120000.0)
    cur_dec = _aggregate_rows([r_dec_1])
    cur_dec.update({"coverage_start": "2026-12-01", "coverage_end": "2026-12-01", "is_partial_month": True})
    prev_nov = _aggregate_rows([r_nov_1, r_nov_20])
    prev_nov.update({"coverage_start": "2026-11-01", "coverage_end": "2026-11-20", "is_partial_month": False})
    comp, label, basis = _build_comparable_previous(
        [r_nov_1, r_nov_20, r_dec_1], "2026-12", cur_dec, {"2026-11": prev_nov, "2026-12": cur_dec}
    )
    assert basis == "mtd_same_period"
    assert label == "2026-11-01..2026-11-01"
    assert str(comp["revenue"]) == "100000.0"


def test_stage_d_analysis_detail_and_idor_protection():
    dean_headers = _login("dean", "Dean@2026")
    dir_headers = _login("director_w2", "Dept@2026")

    res = client.get("/api/v1/analysis/results", headers=dean_headers)
    assert res.status_code == 200
    all_hosp_id = res.json()["items"][0]["analysis_id"]

    # Dean can view all-hospital analysis detail
    ok_detail = client.get(f"/api/v1/analysis/results/{all_hosp_id}", headers=dean_headers)
    assert ok_detail.status_code == 200
    assert len(ok_detail.json()["evidences"]) >= 1
    assert "disclaimer" in ok_detail.json()["ai_explanation"]

    # Department director CANNOT access all-hospital analysis_id (IDOR -> 403)
    idor_resp = client.get(f"/api/v1/analysis/results/{all_hosp_id}", headers=dir_headers)
    assert idor_resp.status_code == 403


def test_stage_e_external_events_and_correlation():
    headers = _login("dean", "Dean@2026")

    ev_resp = client.get("/api/v1/external-events", headers=headers)
    assert ev_resp.status_code == 200
    body = ev_resp.json()
    assert body["demo_only"] is True
    assert body["trace_connected"] is False
    assert body["count"] >= 4

    event_id = body["items"][0]["event_id"]
    corr_resp = client.get(f"/api/v1/external-events/{event_id}/correlation", headers=headers)
    assert corr_resp.status_code == 200
    corr = corr_resp.json()
    assert corr["demo_only"] is True
    assert len(corr["version_history"]) >= 2
    assert corr["analysis"]["dimensions"]["association_level"] == "temporal_association"


def test_stage_f_closed_loop_and_idor_protection():
    dean_headers = _login("dean", "Dean@2026")
    dir_headers = _login("director_w2", "Dept@2026")

    # 1. Start from an actual analysis finding
    analyses = client.get("/api/v1/analysis/results", headers=dean_headers).json()["items"]
    source_ana = analyses[0]

    # 2. Create improvement case with baseline
    create_resp = client.post(
        "/api/v1/improvements",
        json={
            "title": "闭环验证：降低费用波动",
            "source_analysis_id": source_ana["analysis_id"],
            "target_metric_id": "hosp_medical_revenue",
            "improvement_direction": "higher_is_better",
            "baseline_window": source_ana["analysis_period"],
            "baseline_value": "500000.00",
            "baseline_unit": "yuan",
            "baseline_sample_size": 30,
        },
        headers=dean_headers,
    )
    assert create_resp.status_code == 200, create_resp.text
    case_id = create_resp.json()["case"]["case_id"]

    # 3. Record follow-up observation -> evaluated as improved (non-causal)
    obs_resp = client.post(
        f"/api/v1/improvements/{case_id}/observations",
        json={
            "window_label": "2026-03",
            "observed_value": "560000.00",
            "observed_unit": "yuan",
            "sample_size": 30,
        },
        headers=dean_headers,
    )
    assert obs_resp.status_code == 200, obs_resp.text
    obs = obs_resp.json()["observation"]
    assert obs["effect_status"] == "improved"
    assert "correlational only" in obs["non_causal_note"]

    # 4. Department director CANNOT access all-hospital improvement case_id (IDOR -> 403)
    idor_resp = client.get(f"/api/v1/improvements/{case_id}", headers=dir_headers)
    assert idor_resp.status_code == 403
