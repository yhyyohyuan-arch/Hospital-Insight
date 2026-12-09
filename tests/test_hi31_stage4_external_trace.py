"""Automated tests for HI 3.1 Stage 4: Independent External Events, 3-Layer Correlation & Trace Ingest v1."""

from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import Base  # noqa: E402
from app.main import app  # noqa: E402
from app.models.tables import DailyOperationalRecord, DataBatch, Department  # noqa: E402
from app.modules.hi31.external_event_service import (  # noqa: E402
    ExternalEventService,
    PayloadConflictError,
    StaleEventVersionError,
)
from app.modules.hi31.migrate_hi31 import upgrade as upgrade_hi31  # noqa: E402


@pytest.fixture()
def ext_db():
    eng = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=eng)
    upgrade_hi31(eng)
    Sess = sessionmaker(bind=eng, autoflush=False, autocommit=False, future=True)
    db = Sess()
    try:
        yield db
    finally:
        db.close()
        eng.dispose()


def _sample_event(event_id="TRC-EV-001", version=1, status="ONGOING", obs_fc="observed", region="北京市朝阳区"):
    return {
        "event_id": event_id,
        "event_type": "extreme_weather",
        "event_name": "区域强降雨预警",
        "region": region,
        "start_time": "2026-01-15T00:00:00+08:00",
        "end_time": "2026-01-19T23:59:59+08:00",
        "published_at": "2026-01-14T18:00:00+08:00",
        "observed_at": "2026-01-15T06:00:00+08:00",
        "status": status,
        "observed_or_forecast": obs_fc,
        "source": "气象预警中心",
        "description": "连续强降雨",
        "confidence": "0.90",
        "version": version,
    }


def test_external_event_idempotency_version_history_and_409(ext_db):
    svc = ExternalEventService(ext_db)
    p1 = _sample_event(version=1, status="ONGOING")

    ev1, act1 = svc.ingest_event(p1, ingest_channel="trace_ingest_v1", idempotency_key="idem-001")
    assert act1 == "created" and ev1.version == 1

    # Replay same idempotency_key + same payload -> idempotent_replay
    ev1_rep, act_rep = svc.ingest_event(p1, ingest_channel="trace_ingest_v1", idempotency_key="idem-001")
    assert act_rep == "idempotent_replay" and ev1_rep.id == ev1.id

    # Same idempotency_key + different payload -> PayloadConflictError (409)
    p1_mod = dict(p1, event_name="篡改后的名称")
    with pytest.raises(PayloadConflictError):
        svc.ingest_event(p1_mod, ingest_channel="trace_ingest_v1", idempotency_key="idem-001")

    # Version 2 retraction -> preserves version 1 in version_history_json
    p2 = _sample_event(version=2, status="RETRACTED")
    ev2, act2 = svc.ingest_event(p2, ingest_channel="trace_ingest_v1", idempotency_key="idem-002")
    assert act2 == "updated" and ev2.status == "RETRACTED" and ev2.version == 2
    hist = json.loads(ev2.version_history_json)
    assert len(hist) == 1 and hist[0]["version"] == 1 and hist[0]["status"] == "ONGOING"

    # Older version v1 cannot overwrite v2
    with pytest.raises(StaleEventVersionError):
        svc.ingest_event(p1, ingest_channel="trace_ingest_v1", idempotency_key="idem-003")


def test_external_event_3layer_correlation_and_forecast_exclusion(ext_db):
    db = ext_db
    dept = Department(code="E_D1", name="急诊科", open_beds=20)
    b = DataBatch(batch_code="B_EXT", source_type="demo", filename="e.xlsx")
    db.add_all([dept, b])
    db.commit()

    # Seed pre-window (Jan 8-14: 100 visits/day) & event-window (Jan 15-19: 140 visits/day -> +40%)
    for offset in range(7):
        db.add(DailyOperationalRecord(
            record_date=date(2026, 1, 8) + timedelta(days=offset), department_id=dept.id, batch_id=b.id,
            outpatient_visits=100, discharges=5, surgeries=1, open_bed_days=10.0, occupied_bed_days=8.0,
            medical_revenue=10000.0, medical_expense=7000.0, consumables_expense=500.0,
        ))
    for offset in range(5):
        db.add(DailyOperationalRecord(
            record_date=date(2026, 1, 15) + timedelta(days=offset), department_id=dept.id, batch_id=b.id,
            outpatient_visits=140, discharges=7, surgeries=1, open_bed_days=10.0, occupied_bed_days=9.0,
            medical_revenue=14000.0, medical_expense=9000.0, consumables_expense=600.0,
        ))
    db.commit()

    svc = ExternalEventService(db)
    # 1. Observed event -> computed + 3 layers + non-causality disclaimer
    svc.ingest_event(_sample_event("EV-OBS-1", status="ENDED", obs_fc="observed"), ingest_channel="manual")
    c_obs = svc.analyze_correlation("EV-OBS-1", "hosp_outpatient_visits", hospital_region="北京市朝阳区")
    assert c_obs.correlation_status == "computed"
    assert c_obs.delta_ratio_pct == "40.000000"
    assert "不构成因果证明" in c_obs.disclaimer
    layers = json.loads(c_obs.analysis_layers_json)
    assert "observed_facts" in layers and "correlation_evidence" in layers and "analytical_judgment" in layers

    # 2. Forecast event -> excluded_forecast
    svc.ingest_event(_sample_event("EV-FC-1", status="PREDICTED", obs_fc="forecast"), ingest_channel="manual")
    c_fc = svc.analyze_correlation("EV-FC-1", "hosp_outpatient_visits")
    assert c_fc.correlation_status == "excluded_forecast" and c_fc.delta_ratio_pct is None

    # 3. Unmatched region -> region_unmatched
    c_reg = svc.analyze_correlation("EV-OBS-1", "hosp_outpatient_visits", hospital_region="广东省深圳市")
    assert c_reg.correlation_status == "region_unmatched"


def test_trace_ingest_v1_api_auth_isolation_and_batch():
    with TestClient(app) as client:
        # 1. Missing/invalid Trace key -> 401
        r_no_key = client.post("/api/trace-ingest/v1/external-events", json=_sample_event("API-EV-1"))
        assert r_no_key.status_code == 401

        # 2. Normal user JWT CANNOT call Trace ingest endpoint (isolated credentials!)
        dean_tok = client.post("/api/v1/auth/login", json={"username": "dean", "password": "Dean@2026"}).json()["access_token"]
        r_jwt = client.post(
            "/api/trace-ingest/v1/external-events",
            headers={"Authorization": f"Bearer {dean_tok}"},
            json=_sample_event("API-EV-1"),
        )
        assert r_jwt.status_code == 401

        # 3. Trace key CANNOT call HI internal metric endpoint
        trace_h = {"X-Trace-Ingest-Key": "demo_trace_ingest_key_hi31"}
        assert client.get("/api/v1/hi31/metrics", headers=trace_h).status_code == 401

        # 4. Valid Trace key -> single ingest + batch + GET + 409 conflict
        r_ok = client.post(
            "/api/trace-ingest/v1/external-events",
            headers={**trace_h, "X-Idempotency-Key": "api-idem-1"},
            json=_sample_event("API-EV-1"),
        )
        assert r_ok.status_code == 200 and r_ok.json()["status"] == "ok"

        r_409 = client.post(
            "/api/trace-ingest/v1/external-events",
            headers={**trace_h, "X-Idempotency-Key": "api-idem-1"},
            json=dict(_sample_event("API-EV-1"), event_name="冲突载荷"),
        )
        assert r_409.status_code == 409

        r_batch = client.post(
            "/api/trace-ingest/v1/external-events/batch",
            headers=trace_h,
            json={"events": [dict(_sample_event("API-EV-B1-NUM"), confidence=0.92), _sample_event("API-EV-B2")]},
        )
        assert r_batch.status_code == 200 and r_batch.json()["succeeded"] == 2
        assert client.get("/api/trace-ingest/v1/external-events/API-EV-B1-NUM", headers=trace_h).status_code == 200


def test_stage4_audit_hardening_batch_isolation_replay_and_validation(ext_db):
    db = ext_db
    dept = Department(code="E_D2", name="批次隔离急诊", open_beds=20)
    b1 = DataBatch(batch_code="B_EXT_1", source_type="demo", filename="e1.xlsx")
    b2 = DataBatch(batch_code="B_EXT_2", source_type="demo", filename="e2.xlsx")
    db.add_all([dept, b1, b2])
    db.commit()

    # Seed pre/during/post for b1 (100 -> 150 -> 110) AND b2 (9999 pollution)
    for offset in range(7):
        db.add(DailyOperationalRecord(record_date=date(2026, 1, 8) + timedelta(days=offset), department_id=dept.id, batch_id=b1.id, outpatient_visits=100, discharges=5, surgeries=1, open_bed_days=10.0, occupied_bed_days=8.0, medical_revenue=1000.0, medical_expense=700.0, consumables_expense=50.0))
        db.add(DailyOperationalRecord(record_date=date(2026, 1, 8) + timedelta(days=offset), department_id=dept.id, batch_id=b2.id, outpatient_visits=9999, discharges=5, surgeries=1, open_bed_days=10.0, occupied_bed_days=8.0, medical_revenue=1000.0, medical_expense=700.0, consumables_expense=50.0))
    for offset in range(5):
        db.add(DailyOperationalRecord(record_date=date(2026, 1, 15) + timedelta(days=offset), department_id=dept.id, batch_id=b1.id, outpatient_visits=150, discharges=5, surgeries=1, open_bed_days=10.0, occupied_bed_days=8.0, medical_revenue=1000.0, medical_expense=700.0, consumables_expense=50.0))
        db.add(DailyOperationalRecord(record_date=date(2026, 1, 15) + timedelta(days=offset), department_id=dept.id, batch_id=b2.id, outpatient_visits=9999, discharges=5, surgeries=1, open_bed_days=10.0, occupied_bed_days=8.0, medical_revenue=1000.0, medical_expense=700.0, consumables_expense=50.0))
    for offset in range(7):
        db.add(DailyOperationalRecord(record_date=date(2026, 1, 20) + timedelta(days=offset), department_id=dept.id, batch_id=b1.id, outpatient_visits=110, discharges=5, surgeries=1, open_bed_days=10.0, occupied_bed_days=8.0, medical_revenue=1000.0, medical_expense=700.0, consumables_expense=50.0))
    db.commit()

    svc = ExternalEventService(db)
    # 1. Input validations (malformed confidence, end < start, PREDICTED + observed)
    with pytest.raises(ValueError, match="confidence"):
        svc.ingest_event(dict(_sample_event("EV-BAD-1"), confidence="not_a_num"), ingest_channel="trace_ingest_v1")
    with pytest.raises(ValueError, match="end_time"):
        svc.ingest_event(dict(_sample_event("EV-BAD-2"), end_time="2026-01-10T00:00:00+08:00"), ingest_channel="trace_ingest_v1")
    with pytest.raises(ValueError, match="PREDICTED"):
        svc.ingest_event(_sample_event("EV-BAD-3", status="PREDICTED", obs_fc="observed"), ingest_channel="trace_ingest_v1")

    # 2. Historical idempotency replay of v1 AFTER v2 upgrade succeeds cleanly
    p1 = _sample_event("EV-HIST-1", version=1, status="ONGOING")
    p2 = _sample_event("EV-HIST-1", version=2, status="ENDED")
    svc.ingest_event(p1, ingest_channel="trace_ingest_v1", idempotency_key="hist-idem-v1")
    svc.ingest_event(p2, ingest_channel="trace_ingest_v1", idempotency_key="hist-idem-v2")
    ev_rep, act_rep = svc.ingest_event(p1, ingest_channel="trace_ingest_v1", idempotency_key="hist-idem-v1")
    assert act_rep == "idempotent_replay" and ev_rep.version == 2

    # 3. Batch-isolated correlation (uses ONLY B_EXT_1 -> 100 -> 150 = +50%, post_recovery = 110)
    # Also verify RETRACTED overlapping event is excluded from overlapping_events
    svc.ingest_event(_sample_event("EV-RET-OVL", version=1, status="RETRACTED"), ingest_channel="trace_ingest_v1")
    corr = svc.analyze_correlation("EV-HIST-1", "hosp_outpatient_visits", data_batch_version="B_EXT_1")
    assert corr.delta_ratio_pct == "50.000000"
    layers = json.loads(corr.analysis_layers_json)
    assert layers["windows"]["post_recovery"]["avg"] == "110.00"
    assert "EV-RET-OVL" not in json.loads(corr.overlapping_events_json)

    # 4. Unsupported metric_id rejected (never silently falls back to outpatient_visits)
    with pytest.raises(ValueError, match="不支持的外部关联指标"):
        svc.analyze_correlation("EV-HIST-1", "cost_avg_per_case", data_batch_version="B_EXT_1")
