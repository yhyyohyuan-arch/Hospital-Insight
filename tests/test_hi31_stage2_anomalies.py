"""Automated tests for HI 3.1 Stage 2: Anomaly Center & Append-Only State Machine."""

from __future__ import annotations

import calendar
import json
import sys
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import Base  # noqa: E402
from app.main import app  # noqa: E402
from app.models.tables import DailyOperationalRecord, DataBatch, Department  # noqa: E402
from app.modules.hi31.anomaly_service import AnomalyService, AnomalyTransitionConflictError  # noqa: E402
from app.modules.hi31.migrate_hi31 import downgrade_stage2, upgrade as upgrade_hi31  # noqa: E402


@pytest.fixture()
def isolated_stage2_db():
    eng = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=eng)
    upgrade_hi31(eng)
    Sess = sessionmaker(bind=eng, autoflush=False, autocommit=False, future=True)
    db = Sess()
    try:
        yield db, eng
    finally:
        db.close()
        eng.dispose()


def _seed_month(db, dept_id: int, batch_id: int, year: int, month: int, rev_per_day: float):
    total_days = calendar.monthrange(year, month)[1]
    for d in range(1, total_days + 1):
        db.add(
            DailyOperationalRecord(
                record_date=date(year, month, d),
                department_id=dept_id,
                batch_id=batch_id,
                outpatient_visits=20,
                discharges=4,
                surgeries=1,
                open_bed_days=10.0,
                occupied_bed_days=8.0,
                medical_revenue=rev_per_day,
                medical_expense=rev_per_day * 0.7,
                consumables_expense=100.0,
            )
        )
    db.commit()


def test_anomaly_detection_dedup_and_consecutive_periods(isolated_stage2_db):
    db, _ = isolated_stage2_db
    dept = Department(code="D_ANOM", name="异常测试科", open_beds=20)
    batch = DataBatch(batch_code="B_ANOM", source_type="demo", filename="anom.xlsx")
    db.add_all([dept, batch])
    db.commit()

    # 2026-01: 1000/day, 2026-02: 700/day (-30% -> high), 2026-03: 550/day (-21.4% -> high, consecutive=2)
    _seed_month(db, dept.id, batch.id, 2026, 1, 1000.0)
    _seed_month(db, dept.id, batch.id, 2026, 2, 700.0)
    _seed_month(db, dept.id, batch.id, 2026, 3, 550.0)

    svc = AnomalyService(db)
    r1 = svc.detect_metric_anomalies("2026-02", "hospital", "ALL", data_batch_version="B_ANOM")
    assert len(r1) >= 1
    rev_anom = next(a for a, _ in r1 if a.rule_code == "MOM_REVENUE_DROP")
    assert rev_anom.severity == "high"
    assert rev_anom.consecutive_periods == 1

    # Re-run same period -> idempotent (created=False)
    r1_again = svc.detect_metric_anomalies("2026-02", "hospital", "ALL", data_batch_version="B_ANOM")
    rev_again, created_again = next((a, c) for a, c in r1_again if a.rule_code == "MOM_REVENUE_DROP")
    assert created_again is False and rev_again.id == rev_anom.id

    # Next consecutive period -> consecutive_periods == 2 and parent_anomaly_id linked
    r2 = svc.detect_metric_anomalies("2026-03", "hospital", "ALL", data_batch_version="B_ANOM")
    rev_m3 = next(a for a, _ in r2 if a.rule_code == "MOM_REVENUE_DROP")
    assert rev_m3.consecutive_periods == 2
    assert rev_m3.parent_anomaly_id == rev_anom.id


def test_anomaly_state_machine_append_only_and_conflict(isolated_stage2_db):
    db, _ = isolated_stage2_db
    dept = Department(code="D_SM", name="状态机测试科", open_beds=20)
    batch = DataBatch(batch_code="B_SM", source_type="demo", filename="sm.xlsx")
    db.add_all([dept, batch])
    db.commit()
    _seed_month(db, dept.id, batch.id, 2026, 1, 1000.0)
    _seed_month(db, dept.id, batch.id, 2026, 2, 750.0)

    svc = AnomalyService(db)
    detected = svc.detect_metric_anomalies("2026-02", "hospital", "ALL", data_batch_version="B_SM")
    anom = detected[0][0]
    assert anom.status == "open"

    # open -> acknowledged
    a1 = svc.transition(anom.id, "acknowledged", actor="ops", reason="已核实", expected_status="open")
    assert a1.status == "acknowledged"
    assert len(json.loads(a1.audit_trail_json)) == 1

    # Stale expected_status="open" -> conflict (HTTP 409)
    with pytest.raises(AnomalyTransitionConflictError):
        svc.transition(anom.id, "false_positive", actor="dean", reason="冲突", expected_status="open")

    # acknowledged -> resolved -> reopen requires reason
    a2 = svc.transition(anom.id, "resolved", actor="ops", reason="已恢复", expected_status="acknowledged")
    assert a2.status == "resolved" and a2.resolved_at is not None

    with pytest.raises(ValueError, match="reopen_reason"):
        svc.transition(anom.id, "open", actor="dean", reason="   ", expected_status="resolved")

    a3 = svc.transition(anom.id, "open", actor="dean", reason="复发重开", expected_status="resolved")
    assert a3.status == "open" and a3.resolved_at is None
    trail = json.loads(a3.audit_trail_json)
    assert len(trail) == 3  # Strictly Append-Only


def test_anomaly_api_rbac_and_stage2_migration(tmp_path):
    # 1. Isolated Stage 2 migration: 50 -> 51 -> 50 -> 51
    db_file = tmp_path / "hi31_stage2_mig.db"
    eng = create_engine(f"sqlite:///{db_file}", future=True)
    try:
        base50 = [
            t for name, t in Base.metadata.tables.items()
            if name not in {"hi31_anomaly_events", "hi31_attribution_runs", "hi31_external_events", "hi31_external_correlations"}
        ]
        Base.metadata.create_all(bind=eng, tables=base50)
        before = set(inspect(eng).get_table_names())
        assert len(before) == 50 and "hi31_anomaly_events" not in before

        upgrade_hi31(eng)
        after_up = set(inspect(eng).get_table_names())
        assert "hi31_anomaly_events" in after_up and len(after_up) == 54

        downgrade_stage2(eng)
        assert "hi31_anomaly_events" not in set(inspect(eng).get_table_names())

        upgrade_hi31(eng)
        assert set(inspect(eng).get_table_names()) == after_up
    finally:
        eng.dispose()

    # 2. API & RBAC test
    with TestClient(app) as client:
        assert client.get("/api/v1/hi31/anomalies").status_code == 401
        dean_tok = client.post("/api/v1/auth/login", json={"username": "dean", "password": "Dean@2026"}).json()["access_token"]
        dir_tok = client.post("/api/v1/auth/login", json={"username": "director_w2", "password": "Dept@2026"}).json()["access_token"]
        dean_h = {"Authorization": f"Bearer {dean_tok}"}
        dir_h = {"Authorization": f"Bearer {dir_tok}"}

        assert client.get("/api/v1/hi31/anomalies", headers=dean_h).status_code == 200
        # dept_director cannot trigger hospital-level detect
        assert client.post(
            "/api/v1/hi31/anomalies/detect",
            headers=dir_h,
            json={"period_label": "2026-02", "dimension_type": "hospital", "dimension_id": "ALL"},
        ).status_code == 403


def test_anomaly_concurrent_transition_conflict_two_sessions(tmp_path):
    """[REAL CONCURRENCY] Two independent sessions concurrently transition the same open anomaly."""
    import threading
    from concurrent.futures import ThreadPoolExecutor

    db_file = tmp_path / "anom_conc.db"
    eng = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True)
    Base.metadata.create_all(bind=eng)
    upgrade_hi31(eng)
    Sess = sessionmaker(bind=eng, autoflush=False, autocommit=False, future=True)

    setup = Sess()
    dept = Department(code="D_AC", name="并发异常科", open_beds=20)
    batch = DataBatch(batch_code="B_AC", source_type="demo", filename="ac.xlsx")
    setup.add_all([dept, batch])
    setup.commit()
    _seed_month(setup, dept.id, batch.id, 2026, 1, 1000.0)
    _seed_month(setup, dept.id, batch.id, 2026, 2, 700.0)
    anom = AnomalyService(setup).detect_metric_anomalies("2026-02", "hospital", "ALL", data_batch_version="B_AC")[0][0]
    anom_id = anom.id
    setup.close()

    barrier = threading.Barrier(2)

    def _worker(actor: str, target_status: str) -> str:
        s = Sess()
        try:
            barrier.wait(timeout=5)
            AnomalyService(s).transition(
                anom_id, target_status, actor=actor, reason="并发操作", expected_status="open"
            )
            return "ok"
        except AnomalyTransitionConflictError:
            return "conflict"
        finally:
            s.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_worker, "ops", "acknowledged")
        f2 = pool.submit(_worker, "dean", "false_positive")
        outcomes = sorted([f1.result(timeout=10), f2.result(timeout=10)])

    assert outcomes == ["conflict", "ok"]
    eng.dispose()


def test_multidomain_drg_and_compliance_anomaly_and_auditor_readonly(isolated_stage2_db):
    from datetime import datetime, timezone
    from decimal import Decimal
    from app.modules.drg_intelligence.models import DrgIntelCase, DrgIntelSettlement
    from app.modules.hi3.models import Hi3ComplianceAlert

    db, _ = isolated_stage2_db
    dept = Department(code="D_MULTI", name="多域异常科", open_beds=20)
    batch = DataBatch(batch_code="B_MULTI", source_type="demo", filename="multi.xlsx")
    db.add_all([dept, batch])
    db.commit()
    _seed_month(db, dept.id, batch.id, 2026, 1, 1000.0)
    _seed_month(db, dept.id, batch.id, 2026, 2, 1000.0)

    # DRG avg cost spikes from 5000 (Jan) to 7000 (Feb) -> +40% -> high severity drg anomaly
    c1 = DrgIntelCase(
        case_uid="MD_U1", case_no="MD_C1", department_id=dept.id, month_key="2026-01",
        admit_date=date(2026, 1, 2), discharge_date=date(2026, 1, 6), los_days=4,
        physician_code="P1", insurance_type="职工医保", source_dataset="ds_md", source_record_id="R1", data_version="v1",
    )
    c2 = DrgIntelCase(
        case_uid="MD_U2", case_no="MD_C2", department_id=dept.id, month_key="2026-02",
        admit_date=date(2026, 2, 2), discharge_date=date(2026, 2, 6), los_days=4,
        physician_code="P1", insurance_type="职工医保", source_dataset="ds_md", source_record_id="R2", data_version="v1",
    )
    db.add_all([c1, c2])
    db.flush()
    db.add_all([
        DrgIntelSettlement(
            case_id=c1.id, drg_payable=Decimal("6000.00"), actual_total_cost=Decimal("5000.00"),
            drg_balance=Decimal("1000.00"), settlement_status="settled", source_dataset="ds_md", data_version="v1",
        ),
        DrgIntelSettlement(
            case_id=c2.id, drg_payable=Decimal("6000.00"), actual_total_cost=Decimal("7000.00"),
            drg_balance=Decimal("-1000.00"), settlement_status="settled", source_dataset="ds_md", data_version="v1",
        ),
        Hi3ComplianceAlert(
            alert_code="ALRT-MD-001", rule_code="R_ANTIBIOTIC", alert_type="antibiotic_rule",
            risk_level="high", case_code="MD_C2", department_code="D_MULTI", department_name="多域异常科",
            source_type="order", source_record_id="O1", title="抗菌药物越级预警", basis_summary="未见会诊记录",
            review_status="pending_review", created_at=datetime(2026, 2, 10, tzinfo=timezone.utc),
        ),
    ])
    db.commit()

    found = AnomalyService(db).detect_metric_anomalies("2026-02", "hospital", "ALL", data_batch_version="B_MULTI")
    domains = {a.source_domain for a, _ in found}
    assert "drg" in domains
    assert "clinical_compliance" in domains

    # Verify compliance_auditor is blocked from write endpoints (403) while allowed GET (200)
    from app.core.security import create_token
    from app.models.tables import User
    from app.core.database import SessionLocal

    with TestClient(app) as client:
        s = SessionLocal()
        try:
            auditor = s.query(User).filter(User.role == "compliance_auditor").first()
            if auditor is None:
                auditor = User(
                    username="tmp_auditor_check", full_name="只读核查员",
                    password_hash="x", role="compliance_auditor", is_active=True,
                )
                s.add(auditor)
                s.commit()
                s.refresh(auditor)
            aud_h = {"Authorization": f"Bearer {create_token(auditor)}"}
        finally:
            s.close()

        assert client.get("/api/v1/hi31/anomalies", headers=aud_h).status_code == 200
        assert client.post(
            "/api/v1/hi31/anomalies/detect",
            headers=aud_h,
            json={"period_label": "2026-02", "dimension_type": "hospital", "dimension_id": "ALL"},
        ).status_code == 403
