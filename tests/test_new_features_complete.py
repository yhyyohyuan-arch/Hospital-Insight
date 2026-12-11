"""Automated API & service tests for newly added features (#2, #3, #5, #6, #7, #11, #15)."""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.main import app
from app.models.tables import DataBatch, Department, DrgCase, Hospital
from app.modules.data_processing.sync_service import sync_drg_intel_from_drg_batch
from app.modules.drg_intelligence.models import DrgIntelCase
from app.modules.hi31.external_event_service import ExternalEventService
from app.modules.smart_nav.service import resolve_smart_navigation


def _auth_headers(client: TestClient) -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"username": "admin", "password": "Admin@2026"})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_smart_nav_param_extraction_and_api():
    local = resolve_smart_navigation(
        "帮我看2026年11月骨科DRG盈亏情况",
        department_names=["骨科", "心内科", "康复科"],
    )
    assert local["route"] in ("/drg", "/drg-intelligence")
    assert local["params"].get("dept") == "骨科"
    assert local["params"].get("month") == "2026-11"

    with TestClient(app) as client:
        headers = _auth_headers(client)
        r = client.post(
            "/api/v1/system/smart-nav",
            json={"query": "2026-10 骨科五合理核查"},
            headers=headers,
        )
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["route"] == "/insurance-audit"
        assert data["params"].get("month") == "2026-10"


def test_configurable_five_reasonableness_thresholds_and_climate_profile():
    with TestClient(app) as client:
        headers = _auth_headers(client)
        r0 = client.get("/api/v1/system/settings", headers=headers)
        assert r0.status_code == 200, r0.text
        cur = r0.json()
        assert "audit_exam_ratio_pct" in cur
        assert "audit_drug_ratio_pct" in cur
        assert "audit_consumable_ratio_pct" in cur
        assert "region_climate_profile" in cur

        payload = {
            **cur,
            "audit_exam_ratio_pct": 22.5,
            "audit_drug_ratio_pct": 35.0,
            "audit_consumable_ratio_pct": 28.0,
            "region_climate_profile": "north",
        }
        r1 = client.put("/api/v1/system/settings", json=payload, headers=headers)
        assert r1.status_code == 200, r1.text
        updated = client.get("/api/v1/system/settings", headers=headers).json()
        assert updated["audit_exam_ratio_pct"] == 22.5
        assert updated["audit_drug_ratio_pct"] == 35.0
        assert updated["audit_consumable_ratio_pct"] == 28.0
        assert updated["region_climate_profile"] == "north"

        # Restore defaults
        r2 = client.put("/api/v1/system/settings", json=cur, headers=headers)
        assert r2.status_code == 200


def test_clinical_pathway_variance_endpoint():
    with TestClient(app) as client:
        headers = _auth_headers(client)
        r = client.get("/api/v1/drg/clinical-pathway/variance", headers=headers)
        assert r.status_code == 200, r.text
        body = r.json()
        assert "summary" in body
        assert "group_benchmarks" in body
        assert "variance_cases" in body


def test_sqlite_backup_list_and_create():
    with TestClient(app) as client:
        headers = _auth_headers(client)
        r_create = client.post("/api/v1/data-center/backups/create", headers=headers)
        assert r_create.status_code == 200, r_create.text
        fname = r_create.json()["filename"]
        assert fname.startswith("snapshot_") and fname.endswith(".db")

        r_list = client.get("/api/v1/data-center/backups", headers=headers)
        assert r_list.status_code == 200, r_list.text
        body = r_list.json()
        assert body["supported"] is True
        names = [item["filename"] for item in body["items"]]
        assert fname in names


def test_sync_drg_intel_and_batch_delete_cascade():
    with TestClient(app) as client:
        headers = _auth_headers(client)
        db = SessionLocal()
        try:
            from app.modules.drg_intelligence.models import DrgIntelGroup

            dept = db.query(Department).first()
            assert dept is not None
            existing_grp = db.query(DrgIntelGroup).first()
            drg_code_val = existing_grp.drg_code if existing_grp else "FM19"
            drg_name_val = existing_grp.drg_name if existing_grp else "测试病组"
            batch = DataBatch(
                batch_code="TEST_BATCH_CASCADE_001",
                source_type="drg",
                filename="test_cascade_drg.xlsx",
                record_count=1,
                quality_status="passed",
                uploaded_by="pytest",
                is_demo=False,
            )
            db.add(batch)
            db.flush()

            rec = DrgCase(
                batch_id=batch.id,
                case_no="PYTEST-CASE-9991",
                department_id=dept.id,
                physician_name="测试医生",
                insurance_type="职工医保",
                settlement_date=date(2026, 10, 15),
                admit_date=date(2026, 10, 9),
                discharge_date=date(2026, 10, 15),
                gender="男",
                age=55,
                main_diag_code="I25.101",
                main_diag_name="测试诊断",
                drg_code=drg_code_val,
                drg_name=drg_name_val,
                weight=1.2,
                rate=8500.0,
                los_days=6,
                total_cost=9500.0,
                drg_payable=10000.0,
                drg_standard=10000.0,
                profit_loss=500.0,
                surplus_ratio=5.0,
                exam_ratio=12.6,
                drug_ratio=21.0,
                consumable_ratio=15.8,
                admission_count_raw=1,
                admission_count_cleaned=1,
            )
            db.add(rec)
            db.flush()

            synced = sync_drg_intel_from_drg_batch(db, batch.id)
            db.commit()
            assert synced == 1

            intel_exists = (
                db.query(DrgIntelCase).filter(DrgIntelCase.case_no == "PYTEST-CASE-9991").first()
            )
            assert intel_exists is not None
            batch_id = batch.id
        finally:
            db.close()

        r_del = client.delete(f"/api/v1/data-center/batches/{batch_id}", headers=headers)
        assert r_del.status_code == 200, r_del.text
        assert r_del.json()["deleted_drg"] == 1

        db = SessionLocal()
        try:
            assert db.query(DataBatch).filter(DataBatch.id == batch_id).first() is None
            assert (
                db.query(DrgIntelCase).filter(DrgIntelCase.case_no == "PYTEST-CASE-9991").first()
                is None
            )
        finally:
            db.close()


def test_regional_seasonal_calendar_and_future_cny():
    db = SessionLocal()
    try:
        hosp = db.query(Hospital).first()
        assert hosp is not None
        orig_profile = hosp.region_climate_profile

        hosp.region_climate_profile = "south"
        db.commit()
        svc = ExternalEventService(db)
        brief_south = svc.get_recent_week_brief(ref_date=date(2026, 7, 15))
        titles_south = [item["title"] for item in brief_south["items"]]
        assert any("双抢" in t for t in titles_south)

        # Verify 2029 Spring Festival (Feb 13, 2029) is covered
        brief_2029 = svc.get_recent_week_brief(ref_date=date(2029, 2, 12))
        titles_2029 = [item["title"] for item in brief_2029["items"]]
        assert any("春节" in t for t in titles_2029)

        hosp.region_climate_profile = orig_profile
        db.commit()
    finally:
        db.close()
