"""Comprehensive Stage 9 acceptance tests for Hospital Insight 3.0 (HI 3.0)."""

from __future__ import annotations

import io
import sys
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import Base  # noqa: E402
from app.main import app  # noqa: E402
from app.modules.hi3.clinical_service import (  # noqa: E402
    evaluate_order_execution_matches,
    review_alert,
    run_compliance_rule_engine,
)
from app.modules.hi3.drg_version_service import (  # noqa: E402
    compute_version_diff,
    retry_parse_document,
    run_hospital_impact_analysis,
    upload_and_parse_document,
)
from app.modules.hi3.migrate_hi3 import HI3_TABLES_CREATE_ORDER, downgrade, upgrade  # noqa: E402
from app.modules.hi3.models import (  # noqa: E402
    Hi3AlertReview,
    Hi3ClinicalOrder,
    Hi3ComplianceAlert,
    Hi3ComplianceRule,
    Hi3DrgPolicyVersion,
    Hi3OrderExecution,
)
from app.modules.hi3.trace_ingest_service import (  # noqa: E402
    ingest_trace_policy_package,
    ingest_trace_version_diffs,
)


def _make_isolated_engine(tmp_path: Path):
    db_file = tmp_path / "hi3_isolated.db"
    eng = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True)

    @event.listens_for(eng, "connect")
    def _fk_on(dbapi_conn, _):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    return eng


def test_hi3_migration_upgrade_downgrade_reupgrade_and_fk(tmp_path: Path):
    eng = _make_isolated_engine(tmp_path)
    expected_names = {t.name for t in HI3_TABLES_CREATE_ORDER}

    # 1. Upgrade
    created = upgrade(eng)
    assert set(created) == expected_names
    assert expected_names.issubset(set(inspect(eng).get_table_names()))

    # 2. Foreign key constraint check (orphan alert review must fail)
    Session = sessionmaker(bind=eng)
    with Session() as db:
        db.add(Hi3AlertReview(alert_id=999999, reviewer="tester", decision="false_positive", comment="orphan"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    # 3. Downgrade
    dropped = downgrade(eng)
    assert set(dropped) == expected_names
    assert expected_names.isdisjoint(set(inspect(eng).get_table_names()))

    # 4. Re-upgrade
    recreated = upgrade(eng)
    assert set(recreated) == expected_names
    assert expected_names.issubset(set(inspect(eng).get_table_names()))
    eng.dispose()


def test_order_execution_boundaries_and_false_positive_review(tmp_path: Path):
    eng = _make_isolated_engine(tmp_path)
    upgrade(eng)
    Session = sessionmaker(bind=eng)
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    with Session() as db:
        # Informal clinical pathway rule must NOT be enforced
        db.add(Hi3ComplianceRule(rule_code="CPW-01", version="0.1", rule_name="草案路径", domain="treatment_surgery", alert_type="unexecuted_order", risk_level="low", is_mandatory=False, clinical_pathway_formal=False, source_basis="草案"))

        # Valid unexecuted statuses: cancelled, postponed, patient_refused, scheduled(future)
        o_cancel = Hi3ClinicalOrder(order_no="T-CAN", case_code="C1", department_code="D1", department_name="呼吸内科", order_category="exam", item_code="E1", item_name="彩超", order_status="cancelled", ordered_by="医生", ordered_at=now - timedelta(hours=3), scheduled_at=now - timedelta(hours=2))
        o_refuse = Hi3ClinicalOrder(order_no="T-REF", case_code="C1", department_code="D1", department_name="呼吸内科", order_category="treatment", item_code="T1", item_name="雾化", order_status="patient_refused", ordered_by="医生", ordered_at=now - timedelta(hours=3), scheduled_at=now - timedelta(hours=2))
        o_future = Hi3ClinicalOrder(order_no="T-FUT", case_code="C1", department_code="D1", department_name="呼吸内科", order_category="lab", item_code="L1", item_name="血常规", order_status="active", ordered_by="医生", ordered_at=now, scheduled_at=now + timedelta(hours=5))
        # Real unexecuted alert
        o_miss = Hi3ClinicalOrder(order_no="T-MISS", case_code="C1", department_code="D1", department_name="呼吸内科", order_category="drug", item_code="D1", item_name="氨溴索", order_status="active", ordered_by="医生", ordered_at=now - timedelta(hours=6), scheduled_at=now - timedelta(hours=5))
        # Post-stop execution
        o_stop = Hi3ClinicalOrder(order_no="T-STOP", case_code="C1", department_code="D1", department_name="呼吸内科", order_category="drug", item_code="D2", item_name="肝素", order_status="stopped", stopped_at=now - timedelta(hours=4), ordered_by="医生", ordered_at=now - timedelta(hours=8), scheduled_at=now - timedelta(hours=5))
        db.add_all([o_cancel, o_refuse, o_future, o_miss, o_stop])
        db.flush()

        # Post-stop execution & unordered execution
        db.add(Hi3OrderExecution(exec_no="E-POST", order_id=o_stop.id, case_code="C1", department_code="D1", exec_category="drug", item_code="D2", item_name="肝素", executor_name="护师", executed_at=now - timedelta(hours=2)))
        db.add(Hi3OrderExecution(exec_no="E-UNORD", order_id=None, case_code="C1", department_code="D1", exec_category="treatment", item_code="T9", item_name="无医嘱项目", executor_name="护师", executed_at=now - timedelta(hours=1)))
        db.commit()

        res = run_compliance_rule_engine(db, reference_now=now)
        breakdown = res["match_summary"]["breakdown"]
        assert breakdown["unexecuted_valid"] == 3
        assert breakdown["unexecuted_alert"] == 1
        assert breakdown["post_stop_execution"] == 1
        assert breakdown["unordered_execution"] == 1

        alert = db.query(Hi3ComplianceAlert).filter(Hi3ComplianceAlert.alert_type == "unexecuted_order").first()
        assert alert is not None
        assert alert.review_status == "pending_review"
        assert "非最终违规结论" in alert.disclaimer

        # Manual false-positive review
        updated = review_alert(db, alert.id, "reviewer_a", "false_positive", "临床确认口头暂缓执行")
        assert updated.review_status == "false_positive"
    eng.dispose()


def test_drg_document_upload_duplicate_retry_diff_and_incomplete_gating(tmp_path: Path):
    eng = _make_isolated_engine(tmp_path)
    Base.metadata.create_all(bind=eng)
    upgrade(eng)
    Session = sessionmaker(bind=eng)

    with Session() as db:
        v2 = Hi3DrgPolicyVersion(version_code="V2-T", version_name="2.0", drg_generation="2.0", issuing_authority="医保局", source_channel="官方", published_date="2024-01-01", effective_date="2025-01-01", region="示范区", applicable_scope="全院", review_status="approved", is_rules_complete=True)
        v3 = Hi3DrgPolicyVersion(version_code="V3-T", version_name="3.0草案", drg_generation="3.0", issuing_authority="医保局", source_channel="官方", published_date="2026-01-01", effective_date="2027-01-01", region="示范区", applicable_scope="全院", review_status="draft", is_rules_complete=False)
        db.add_all([v2, v3])
        db.commit()

        csv_v2 = "entity_category,item_code,item_name,applicable_scope,weight\ndrg_group,EB19,肺部感染,全院,1.15\n".encode("utf-8")
        r1 = upload_and_parse_document(db, version_id=v2.id, filename="v2.csv", content=csv_v2, storage_dir=tmp_path / "docs")
        assert r1["duplicate_detected"] is False
        assert r1["parse_status"] == "parsed"
        assert Path(r1["stored_path"]).read_bytes() == csv_v2  # Original preserved

        # Duplicate SHA-256 detection
        r_dup = upload_and_parse_document(db, version_id=v2.id, filename="v2_copy.csv", content=csv_v2, storage_dir=tmp_path / "docs")
        assert r_dup["duplicate_detected"] is True

        # DOCX upload
        docx_buf = io.BytesIO()
        with zipfile.ZipFile(docx_buf, "w") as zf:
            zf.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>drg_group|EB19|肺部感染|全院|{"weight":1.30}</w:t></w:r></w:p></w:body></w:document>')
        r_docx = upload_and_parse_document(db, version_id=v3.id, filename="v3.docx", content=docx_buf.getvalue(), storage_dir=tmp_path / "docs")
        assert r_docx["parse_status"] == "parsed"

        # Invalid PDF parse failure & retry
        r_fail = upload_and_parse_document(db, version_id=v3.id, filename="bad.pdf", content=b"NOT_A_PDF", storage_dir=tmp_path / "docs")
        assert r_fail["parse_status"] == "failed"
        retried = retry_parse_document(db, r_fail["document_id"])
        assert retried.retry_count == 1
        assert retried.parse_status == "failed"

        # Unapproved target version -> diff marked pending_confirmation
        diff_res = compute_version_diff(db, v2.id, v3.id)
        assert diff_res["breakdown"].get("pending_confirmation", 0) >= 1

        # Incomplete/unapproved version -> regrouping simulation MUST be blocked
        imp = run_hospital_impact_analysis(db, v2.id, v3.id)
        assert imp.result_type == "simulation"
        assert imp.regrouping_allowed is False
    eng.dispose()


def test_trace_ingest_contract_validation_and_idempotency(tmp_path: Path):
    eng = _make_isolated_engine(tmp_path)
    upgrade(eng)
    Session = sessionmaker(bind=eng)

    with Session() as db:
        pkg = {
            "contract_version": "1.0",
            "idempotency_key": "trace-pkg-001",
            "version": {"version_code": "TRACE-DRG-3.0", "version_name": "Trace导入3.0", "drg_generation": "3.0"},
            "items": [{"entity_category": "drg_group", "item_code": "T001", "item_name": "测试组", "source_page": "P3", "evidence_text": "原文证据"}],
        }
        r1 = ingest_trace_policy_package(db, pkg)
        assert r1["status"] == "accepted"
        assert r1["duplicate"] is False
        assert r1["records_ingested"] == 1

        # Idempotent replay
        r2 = ingest_trace_policy_package(db, pkg)
        assert r2["duplicate"] is True

        # Unsupported contract version rejected
        with pytest.raises(ValueError):
            ingest_trace_policy_package(db, {**pkg, "contract_version": "9.9", "idempotency_key": "trace-pkg-002"})
    eng.dispose()


def test_hi3_api_end_to_end_with_auth():
    with TestClient(app) as client:
        login = client.post("/api/v1/auth/login", json={"username": "dean", "password": "Dean@2026"})
        assert login.status_code == 200
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        assert client.get("/api/clinical-compliance/alerts", headers=headers).status_code == 200
        assert client.get("/api/clinical-compliance/orders", headers=headers).status_code == 200
        assert client.get("/api/clinical-compliance/rules", headers=headers).status_code == 200
        assert client.get("/api/drg-execution/overview", headers=headers).status_code == 200
        assert client.get("/api/drg-execution/cases", headers=headers).status_code == 200
        assert client.get("/api/drg-versions", headers=headers).status_code == 200
        assert client.get("/api/drg-diff/items", headers=headers).status_code == 200
        assert client.get("/api/drg-impact/runs", headers=headers).status_code == 200
        assert client.get("/api/remediation/tasks", headers=headers).status_code == 200
        assert client.get("/api/trace-ingest/v1/logs", headers=headers).status_code == 200
