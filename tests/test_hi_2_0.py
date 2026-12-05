"""Automated tests for Hospital Insight 2.0 (Modules 03, 08/09 SQLite Persistence, 10, 11, 12)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.main import app
from app.modules.hi2_models import seed_hi2_foundation


@pytest.fixture()
def isolated_client(tmp_path: Path):
    """Provide a TestClient backed by an isolated SQLite copy so data/hospital_insight.db stays clean."""
    src_db = Path(__file__).resolve().parents[1] / "data" / "hospital_insight.db"
    temp_db = tmp_path / "hi2_test.db"
    shutil.copy2(src_db, temp_db)
    engine = create_engine(f"sqlite:///{temp_db}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    TempSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db_init = TempSession()
    try:
        seed_hi2_foundation(db_init)
    finally:
        db_init.close()

    def _override():
        db = TempSession()
        try:
            yield db
        finally:
            db.close()

    prev = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = _override
    try:
        with TestClient(app) as c:
            yield c
    finally:
        if prev is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = prev
        engine.dispose()


def _login(c: TestClient, u: str, p: str) -> dict:
    r = c.post("/api/v1/auth/login", json={"username": u, "password": p})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_hi2_module_03_targets_and_budget_execution(isolated_client: TestClient):
    h = _login(isolated_client, "dean", "Dean@2026")
    r = isolated_client.get("/api/v1/targets", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["demo_only"] is True
    assert body["count"] >= 4
    rev_t = next(i for i in body["items"] if i["target_code"] == "TGT-2026-11-REV")
    assert rev_t["actual_value"] == "12291555.76"
    assert rev_t["variance"] is not None

    c_resp = isolated_client.post(
        "/api/v1/targets",
        json={
            "period_type": "monthly",
            "period_label": "2026-10",
            "metric_id": "hosp_medical_revenue",
            "target_value": "12000000.00",
            "unit": "yuan",
        },
        headers=h,
    )
    assert c_resp.status_code == 200
    assert c_resp.json()["demo_only"] is True


def test_hi2_module_10_forecasts_and_scenario_simulation(isolated_client: TestClient):
    h = _login(isolated_client, "dean", "Dean@2026")
    r = isolated_client.get(
        "/api/v1/forecasts/simulate?metric_id=hosp_medical_revenue&horizon_months=3&growth_delta_pct=5",
        headers=h,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["demo_only"] is True
    assert body["status"] == "available"
    assert len(body["forecast"]) == 3
    assert float(body["forecast"][0]["simulated"]) > float(body["forecast"][0]["baseline"])


def test_hi2_module_11_knowledge_base_search(isolated_client: TestClient):
    h = _login(isolated_client, "dean", "Dean@2026")
    r = isolated_client.get("/api/v1/knowledge?category=drg", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["count"] >= 1
    assert all(i["category"] == "drg" for i in body["items"])


def test_hi2_module_12_reports_traceability_and_idor(isolated_client: TestClient):
    dean_h = _login(isolated_client, "dean", "Dean@2026")
    dir_h = _login(isolated_client, "director_w2", "Dept@2026")

    gen = isolated_client.post(
        "/api/v1/reports/generate",
        json={"report_type": "monthly", "month": "2026-11"},
        headers=dean_h,
    )
    assert gen.status_code == 200, gen.text
    rep = gen.json()
    assert rep["demo_only"] is True
    assert len(rep["source_analysis_ids"]) >= 1
    assert "2026-11" in rep["markdown"]

    # Department director CANNOT read all-hospital report (IDOR -> 403)
    idor = isolated_client.get(f"/api/v1/reports/{rep['id']}", headers=dir_h)
    assert idor.status_code == 403
