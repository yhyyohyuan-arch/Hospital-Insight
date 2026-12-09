"""Automated test suite for Hospital Insight 3.1 Stage 1 (HI31-STAGE-01 + CLOSURE).

Covers:
1. Frozen 16-metric specification (metric_spec_v1.0)
2. 5-state semantics (VALID / ZERO / NULL_DENOM_ZERO / MISSING / INCOMPLETE)
3. Per-metric INCOMPLETE required-field & DRG C1 propagation
4. Real data_batch_version source filtering & isolation (ops + DRG)
5. calc_rule_version strict allowlist (calc_v1.1_decimal only)
6. cost_category_share_pct strict expense_category dimension enforcement
7. Dual-source caliber isolation & Decimal YoY/MoM formulas
8. Snapshot idempotency, Mock conflict recovery, AND real 2-session concurrent idempotency
9. JWT RBAC & department-level isolation
10. Isolated DB migration (upgrade -> downgrade -> re-upgrade) preserving all 49 existing tables
"""

from __future__ import annotations

import calendar
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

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
from app.modules.analysis_core.metric_registry import DEFAULT_METRIC_REGISTRY  # noqa: E402
from app.modules.drg_intelligence.models import (  # noqa: E402
    DrgIntelCase,
    DrgIntelClinicalProfile,
    DrgIntelExpenseCategory,
    DrgIntelExpenseItem,
    DrgIntelSettlement,
)
from app.modules.hi31.metric_spec import (  # noqa: E402
    CALC_RULE_VERSION,
    FROZEN_METRIC_SPECS,
    METRIC_SPEC_VERSION,
    CrossCaliberError,
    InvalidBatchVersionError,
    MetricValueState,
    SourceCaliber,
    UnsupportedCalcRuleVersionError,
    UnsupportedMetricInStage1Error,
    assert_same_caliber,
    get_frozen_metric_spec,
)
from app.modules.hi31.migrate_hi31 import downgrade as downgrade_hi31  # noqa: E402
from app.modules.hi31.migrate_hi31 import upgrade as upgrade_hi31  # noqa: E402
from app.modules.hi31.models import Hi31MetricSnapshot  # noqa: E402
from app.modules.hi31.snapshot_service import (  # noqa: E402
    MetricSnapshotService,
    compute_period_delta,
    to_display_str,
)


@pytest.fixture()
def isolated_db():
    """Provide a fresh, isolated in-memory SQLite database for unit/service tests."""
    eng = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=eng)
    upgrade_hi31(eng)
    Session = sessionmaker(bind=eng, autoflush=False, autocommit=False, future=True)
    db = Session()
    try:
        yield db, eng
    finally:
        db.close()
        eng.dispose()


def _seed_full_month_ops(
    db,
    dept_id: int,
    batch_id: int,
    year: int,
    month: int,
    revenue_per_day: float | None = 1000.0,
    expense_per_day: float | None = 700.0,
    visits_per_day: int | None = 10,
    discharges_per_day: int | None = 2,
    occupied_per_day: float | None = 8.0,
    open_per_day: float | None = 10.0,
    days_override: int | None = None,
    null_field_on_day1: str | None = None,
):
    total_days = calendar.monthrange(year, month)[1]
    n_days = days_override if days_override is not None else total_days
    for day in range(1, n_days + 1):
        rec = DailyOperationalRecord(
            record_date=date(year, month, day),
            department_id=dept_id,
            batch_id=batch_id,
            outpatient_visits=visits_per_day,
            discharges=discharges_per_day,
            surgeries=1,
            open_bed_days=open_per_day,
            occupied_bed_days=occupied_per_day,
            medical_revenue=revenue_per_day,
            medical_expense=expense_per_day,
            consumables_expense=100.0,
        )
        if day == 1 and null_field_on_day1:
            setattr(rec, null_field_on_day1, None)
        db.add(rec)
    db.commit()


# ---------------------------------------------------------------------------
# 1. Frozen 16-metric definition tests
# ---------------------------------------------------------------------------
def test_frozen_16_metrics_alignment():
    reg_all = DEFAULT_METRIC_REGISTRY.list_all()
    assert len(reg_all) == 16
    assert len(FROZEN_METRIC_SPECS) == 16
    for m in reg_all:
        spec = get_frozen_metric_spec(m.metric_id)
        assert spec.metric_def_version == METRIC_SPEC_VERSION == "metric_spec_v1.0"
        assert spec.metric_name == m.metric_name
        assert spec.formula == m.formula
        assert spec.unit == m.unit
        assert spec.is_supported == m.is_supported

    assert get_frozen_metric_spec("hosp_medical_revenue").source_caliber == SourceCaliber.CALIBER_OPS_DAILY
    assert get_frozen_metric_spec("cost_total_actual").source_caliber == SourceCaliber.CALIBER_DRG_SETTLEMENT
    assert get_frozen_metric_spec("ext_event_period_volume_delta").is_supported is False
    assert get_frozen_metric_spec("ext_event_period_volume_delta").stage1_computable is False
    assert get_frozen_metric_spec("drg_opportunity_priority_score").attribution_eligibility == "forbidden"


# ---------------------------------------------------------------------------
# 2. 5-state semantics tests
# ---------------------------------------------------------------------------
def test_five_state_semantics(isolated_db):
    db, _ = isolated_db
    dept = Department(code="D1", name="测试内科", open_beds=20)
    batch = DataBatch(batch_code="B1", source_type="demo", filename="demo.xlsx")
    db.add_all([dept, batch])
    db.commit()

    svc = MetricSnapshotService(db)

    # VALID: full month non-zero
    _seed_full_month_ops(db, dept.id, batch.id, 2026, 1, revenue_per_day=1000.0)
    s_valid, _ = svc.generate_and_save_snapshot("hosp_medical_revenue", "month", "2026-01", data_batch_version="B1")
    assert s_valid.value_state == MetricValueState.VALID.value
    assert Decimal(s_valid.metric_value) == Decimal("31000.000000")

    # ZERO: full month real zero
    _seed_full_month_ops(db, dept.id, batch.id, 2026, 2, revenue_per_day=0.0, expense_per_day=0.0)
    s_zero, _ = svc.generate_and_save_snapshot("hosp_medical_revenue", "month", "2026-02", data_batch_version="B1")
    assert s_zero.value_state == MetricValueState.ZERO.value
    assert Decimal(s_zero.metric_value) == Decimal("0.000000")

    # NULL_DENOM_ZERO: open_bed_days == 0 -> metric_value must be None (never "0")
    _seed_full_month_ops(db, dept.id, batch.id, 2026, 3, occupied_per_day=5.0, open_per_day=0.0)
    s_denom0, _ = svc.generate_and_save_snapshot("hosp_bed_occupancy_rate", "month", "2026-03", data_batch_version="B1")
    assert s_denom0.value_state == MetricValueState.NULL_DENOM_ZERO.value
    assert s_denom0.metric_value is None

    # MISSING: no records at all -> metric_value must be None (never "0")
    s_miss, _ = svc.generate_and_save_snapshot("hosp_medical_revenue", "month", "2025-06", data_batch_version="B1")
    assert s_miss.value_state == MetricValueState.MISSING.value
    assert s_miss.metric_value is None

    # INCOMPLETE: partial month (10 of 30 days)
    _seed_full_month_ops(db, dept.id, batch.id, 2026, 4, revenue_per_day=500.0, days_override=10)
    s_inc, _ = svc.generate_and_save_snapshot("hosp_medical_revenue", "month", "2026-04", data_batch_version="B1")
    assert s_inc.value_state == MetricValueState.INCOMPLETE.value
    assert Decimal(s_inc.metric_value) == Decimal("5000.000000")

    comp = svc.compute_yoy_mom("hosp_medical_revenue", "month", "2026-04", data_batch_version="B1")
    assert comp["current"]["incomplete_warning"] is True
    assert comp["current"]["ranking_eligible"] is False
    assert comp["current"]["attribution_eligible"] is False
    assert comp["mom"]["incomplete_warning"] is True


# ---------------------------------------------------------------------------
# 3. Per-metric INCOMPLETE required fields & DRG C1 propagation tests
# ---------------------------------------------------------------------------
def test_incomplete_required_fields_and_drg_c1(isolated_db):
    db, _ = isolated_db
    dept = Department(code="D_INC", name="完整性测试科", open_beds=20)
    batch = DataBatch(batch_code="B_INC", source_type="demo", filename="inc.xlsx")
    db.add_all([dept, batch])
    db.commit()

    # Full 31 days covered, but day 1 has medical_expense=None (revenue is complete!)
    _seed_full_month_ops(
        db, dept.id, batch.id, 2026, 1,
        revenue_per_day=1000.0, expense_per_day=600.0, null_field_on_day1="medical_expense",
    )
    svc = MetricSnapshotService(db)

    # hosp_medical_revenue only requires medical_revenue -> VALID
    _, _, _, _, _, c_rev = svc.compute_metric("hosp_medical_revenue", "month", "2026-01", data_batch_version="B_INC")
    assert c_rev.value_state == MetricValueState.VALID
    assert c_rev.metric_value == Decimal("31000.000000")

    # hosp_operating_balance requires medical_revenue + medical_expense -> INCOMPLETE
    _, _, _, _, _, c_bal = svc.compute_metric("hosp_operating_balance", "month", "2026-01", data_batch_version="B_INC")
    assert c_bal.value_state == MetricValueState.INCOMPLETE
    assert c_bal.incomplete_reason is not None and "medical_expense" in c_bal.incomplete_reason

    # hosp_bed_occupancy_rate with partial missing open_bed_days -> INCOMPLETE
    _seed_full_month_ops(
        db, dept.id, batch.id, 2026, 2,
        occupied_per_day=8.0, open_per_day=10.0, null_field_on_day1="open_bed_days",
    )
    _, _, _, _, _, c_bed = svc.compute_metric("hosp_bed_occupancy_rate", "month", "2026-02", data_batch_version="B_INC")
    assert c_bed.value_state == MetricValueState.INCOMPLETE
    assert c_bed.incomplete_reason is not None and "open_bed_days" in c_bed.incomplete_reason

    # DRG C1 blocker propagation: 2 cases, 1 missing settlement -> cost_avg_per_case is INCOMPLETE
    c1 = DrgIntelCase(
        case_uid="INC_U1", case_no="INC_C1", department_id=dept.id, month_key="2026-01",
        admit_date=date(2026, 1, 2), discharge_date=date(2026, 1, 8), los_days=6,
        physician_code="P1", insurance_type="职工医保", source_dataset="ds_c1", source_record_id="R1", data_version="v1",
    )
    c2 = DrgIntelCase(
        case_uid="INC_U2", case_no="INC_C2", department_id=dept.id, month_key="2026-01",
        admit_date=date(2026, 1, 3), discharge_date=date(2026, 1, 9), los_days=6,
        physician_code="P1", insurance_type="职工医保", source_dataset="ds_c1", source_record_id="R2", data_version="v1",
    )
    db.add_all([c1, c2])
    db.flush()
    db.add(DrgIntelSettlement(
        case_id=c1.id, drg_payable=Decimal("10000.00"), actual_total_cost=Decimal("8000.00"),
        drg_balance=Decimal("2000.00"), settlement_status="settled", source_dataset="ds_c1", data_version="v1",
    ))
    db.commit()

    _, _, _, _, _, c_drg_inc = svc.compute_metric(
        "cost_avg_per_case", "month", "2026-01", data_batch_version="ds_c1:v1"
    )
    assert c_drg_inc.value_state == MetricValueState.INCOMPLETE
    assert c_drg_inc.metric_value == Decimal("8000.000000")
    assert c_drg_inc.incomplete_reason is not None and "C1" in c_drg_inc.incomplete_reason

    # Add missing settlement -> now complete & VALID
    db.add(DrgIntelSettlement(
        case_id=c2.id, drg_payable=Decimal("10000.00"), actual_total_cost=Decimal("10000.00"),
        drg_balance=Decimal("0.00"), settlement_status="settled", source_dataset="ds_c1", data_version="v1",
    ))
    db.commit()
    _, _, _, _, _, c_drg_ok = svc.compute_metric(
        "cost_avg_per_case", "month", "2026-01", data_batch_version="ds_c1:v1"
    )
    assert c_drg_ok.value_state == MetricValueState.VALID
    assert c_drg_ok.metric_value == Decimal("9000.000000")


# ---------------------------------------------------------------------------
# 4. Real data_batch_version source filtering & isolation tests
# ---------------------------------------------------------------------------
def test_batch_filtering_and_isolation(isolated_db):
    db, _ = isolated_db
    dept = Department(code="D_BAT", name="批次测试科", open_beds=20)
    b1 = DataBatch(batch_code="batch_v1", source_type="demo", filename="v1.xlsx")
    b2 = DataBatch(batch_code="batch_v2", source_type="demo", filename="v2.xlsx")
    db.add_all([dept, b1, b2])
    db.commit()

    _seed_full_month_ops(db, dept.id, b1.id, 2026, 1, revenue_per_day=1000.0)
    _seed_full_month_ops(db, dept.id, b2.id, 2026, 1, revenue_per_day=2500.0)

    svc = MetricSnapshotService(db)
    s1, c1 = svc.generate_and_save_snapshot("hosp_medical_revenue", "month", "2026-01", data_batch_version="batch_v1")
    s2, c2 = svc.generate_and_save_snapshot("hosp_medical_revenue", "month", "2026-01", data_batch_version="batch_v2")
    assert c1 is True and c2 is True
    assert Decimal(s1.metric_value) == Decimal("31000.000000")  # ONLY batch_v1, NOT mixed with batch_v2
    assert Decimal(s2.metric_value) == Decimal("77500.000000")  # ONLY batch_v2
    assert s1.snapshot_key != s2.snapshot_key

    # Unknown batch MUST be rejected, never silently degrade to all rows
    with pytest.raises(InvalidBatchVersionError):
        svc.generate_and_save_snapshot("hosp_medical_revenue", "month", "2026-01", data_batch_version="nonexistent_batch")

    # DRG batch isolation via source_dataset:data_version
    db.add_all([
        DrgIntelCase(
            case_uid="DB_U1", case_no="DB_C1", department_id=dept.id, month_key="2026-01",
            admit_date=date(2026, 1, 2), discharge_date=date(2026, 1, 5), los_days=3,
            physician_code="P1", insurance_type="职工医保", source_dataset="drg_ds1", source_record_id="R1", data_version="v1",
        ),
        DrgIntelCase(
            case_uid="DB_U2", case_no="DB_C2", department_id=dept.id, month_key="2026-01",
            admit_date=date(2026, 1, 2), discharge_date=date(2026, 1, 6), los_days=4,
            physician_code="P1", insurance_type="职工医保", source_dataset="drg_ds2", source_record_id="R2", data_version="v2",
        ),
        DrgIntelCase(
            case_uid="DB_U3", case_no="DB_C3", department_id=dept.id, month_key="2026-01",
            admit_date=date(2026, 1, 2), discharge_date=date(2026, 1, 7), los_days=5,
            physician_code="P1", insurance_type="职工医保", source_dataset="drg_ds2", source_record_id="R3", data_version="v2",
        ),
    ])
    db.commit()
    sd1, _ = svc.generate_and_save_snapshot(
        "hosp_discharges", "month", "2026-01",
        source_caliber=SourceCaliber.CALIBER_DRG_SETTLEMENT.value, data_batch_version="drg_ds1:v1",
    )
    sd2, _ = svc.generate_and_save_snapshot(
        "hosp_discharges", "month", "2026-01",
        source_caliber=SourceCaliber.CALIBER_DRG_SETTLEMENT.value, data_batch_version="drg_ds2:v2",
    )
    assert Decimal(sd1.metric_value) == Decimal("1.000000")
    assert Decimal(sd2.metric_value) == Decimal("2.000000")
    assert sd1.snapshot_key != sd2.snapshot_key
    with pytest.raises(InvalidBatchVersionError):
        svc.generate_and_save_snapshot(
            "hosp_discharges", "month", "2026-01",
            source_caliber=SourceCaliber.CALIBER_DRG_SETTLEMENT.value, data_batch_version="unknown_ds:v9",
        )


# ---------------------------------------------------------------------------
# 5. calc_rule_version strict allowlist tests
# ---------------------------------------------------------------------------
def test_calc_rule_version_restriction(isolated_db):
    db, _ = isolated_db
    dept = Department(code="D_RV", name="规则版本科", open_beds=10)
    batch = DataBatch(batch_code="B_RV", source_type="demo", filename="rv.xlsx")
    db.add_all([dept, batch])
    db.commit()
    _seed_full_month_ops(db, dept.id, batch.id, 2026, 1, revenue_per_day=1000.0)

    svc = MetricSnapshotService(db)
    s_ok, c_ok = svc.generate_and_save_snapshot(
        "hosp_medical_revenue", "month", "2026-01", data_batch_version="B_RV", calc_rule_version=CALC_RULE_VERSION
    )
    assert c_ok is True

    # Unknown version rejected and writes 0 rows
    with pytest.raises(UnsupportedCalcRuleVersionError):
        svc.generate_and_save_snapshot(
            "hosp_medical_revenue", "month", "2026-01", data_batch_version="B_RV", calc_rule_version="calc_v9.9_fake"
        )
    assert db.query(Hi31MetricSnapshot).count() == 1
    assert db.query(Hi31MetricSnapshot).first().id == s_ok.id


# ---------------------------------------------------------------------------
# 6. cost_category_share_pct dimension enforcement tests
# ---------------------------------------------------------------------------
def test_cost_category_share_pct_dimensions(isolated_db):
    db, _ = isolated_db
    dept = Department(code="D_CAT", name="费用结构科", open_beds=20)
    cat_drug = DrgIntelExpenseCategory(code="CAT_DRUG", level1_name="药品费", level2_examples="西药", is_unclassified_bucket=False)
    cat_exam = DrgIntelExpenseCategory(code="CAT_EXAM", level1_name="检查费", level2_examples="CT", is_unclassified_bucket=False)
    db.add_all([dept, cat_drug, cat_exam])
    db.flush()

    c = DrgIntelCase(
        case_uid="CAT_U1", case_no="CAT_C1", department_id=dept.id, month_key="2026-01",
        admit_date=date(2026, 1, 2), discharge_date=date(2026, 1, 8), los_days=6,
        physician_code="P1", insurance_type="职工医保", source_dataset="ds_cat", source_record_id="R1", data_version="v1",
    )
    db.add(c)
    db.flush()
    db.add_all([
        DrgIntelExpenseItem(
            case_id=c.id, category_id=cat_drug.id, raw_item_name="阿莫西林", raw_subject="西药",
            raw_amount=Decimal("400.00"), unit_price=Decimal("40.00"), quantity=10.0,
            standard_category="药品费", sub_category="西药", is_unclassified=False,
            source_dataset="ds_cat", source_record_id="E1", data_version="v1",
        ),
        DrgIntelExpenseItem(
            case_id=c.id, category_id=cat_exam.id, raw_item_name="胸部CT", raw_subject="检查",
            raw_amount=Decimal("600.00"), unit_price=Decimal("600.00"), quantity=1.0,
            standard_category="检查费", sub_category="CT", is_unclassified=False,
            source_dataset="ds_cat", source_record_id="E2", data_version="v1",
        ),
    ])
    db.commit()

    svc = MetricSnapshotService(db)
    # Valid expense_category -> 40.00%
    s_cat, _ = svc.generate_and_save_snapshot(
        "cost_category_share_pct", "month", "2026-01",
        dimension_type="expense_category", dimension_id="药品费", data_batch_version="ds_cat:v1",
    )
    assert s_cat.value_state == MetricValueState.VALID.value
    assert Decimal(s_cat.metric_value) == Decimal("40.000000")

    # Non-existent category -> ValueError
    with pytest.raises(ValueError, match="未知的费用类别"):
        svc.generate_and_save_snapshot(
            "cost_category_share_pct", "month", "2026-01",
            dimension_type="expense_category", dimension_id="不存在类别", data_batch_version="ds_cat:v1",
        )

    # hospital / department / drg_group MUST be rejected (never return 100%)
    for bad_dim, bad_id in [("hospital", "ALL"), ("department", str(dept.id)), ("drg_group", "DRG001")]:
        with pytest.raises(ValueError, match="仅支持 dimension_type='expense_category'"):
            svc.generate_and_save_snapshot(
                "cost_category_share_pct", "month", "2026-01",
                dimension_type=bad_dim, dimension_id=bad_id, data_batch_version="ds_cat:v1",
            )


# ---------------------------------------------------------------------------
# 7. Dual-source caliber isolation & Decimal YoY/MoM formula tests
# ---------------------------------------------------------------------------
def test_dual_source_caliber_isolation_and_decimal_formulas(isolated_db):
    db, _ = isolated_db
    dept = Department(code="D2", name="测试外科", open_beds=30)
    batch = DataBatch(batch_code="B2", source_type="demo", filename="demo.xlsx")
    db.add_all([dept, batch])
    db.commit()

    _seed_full_month_ops(db, dept.id, batch.id, 2026, 1, discharges_per_day=2)
    for i in range(3):
        c = DrgIntelCase(
            case_uid=f"U{i}", case_no=f"C{i}", department_id=dept.id, month_key="2026-01",
            admit_date=date(2026, 1, 2), discharge_date=date(2026, 1, 10 + i), los_days=8 + i,
            physician_code="P1", insurance_type="职工医保", source_dataset="ds_iso", source_record_id=f"R{i}", data_version="v1",
        )
        db.add(c)
    db.commit()

    svc = MetricSnapshotService(db)
    s_ops, _ = svc.generate_and_save_snapshot(
        "hosp_discharges", "month", "2026-01",
        source_caliber=SourceCaliber.CALIBER_OPS_DAILY.value, data_batch_version="B2",
    )
    s_drg, _ = svc.generate_and_save_snapshot(
        "hosp_discharges", "month", "2026-01",
        source_caliber=SourceCaliber.CALIBER_DRG_SETTLEMENT.value, data_batch_version="ds_iso:v1",
    )
    assert Decimal(s_ops.metric_value) == Decimal("62.000000")
    assert Decimal(s_drg.metric_value) == Decimal("3.000000")
    assert s_ops.snapshot_key != s_drg.snapshot_key

    with pytest.raises(CrossCaliberError):
        assert_same_caliber(s_ops.source_caliber, s_drg.source_caliber)
    with pytest.raises(CrossCaliberError):
        svc.generate_and_save_snapshot(
            "hosp_medical_revenue", "month", "2026-01",
            source_caliber=SourceCaliber.CALIBER_DRG_SETTLEMENT.value, data_batch_version="ds_iso:v1",
        )

    # Pure Decimal delta & pct edge cases
    d, p = compute_period_delta(Decimal("120.005"), Decimal("100.000"))
    assert d == Decimal("20.005000") and to_display_str(d) == "20.01" and p == Decimal("20.005000")
    assert compute_period_delta(Decimal("-50"), Decimal("-100")) == (Decimal("50.000000"), Decimal("50.000000"))
    assert compute_period_delta(Decimal("100"), Decimal("0")) == (Decimal("100.000000"), None)
    assert compute_period_delta(Decimal("100"), None) == (None, None)

    with pytest.raises(UnsupportedMetricInStage1Error):
        svc.compute_metric("ext_event_period_volume_delta", "month", "2026-01")
    res_unsup = svc.compute_yoy_mom("ext_event_period_volume_delta", "month", "2026-01")
    assert res_unsup["status"] == "unsupported_in_stage1" and res_unsup["is_supported"] is False


# ---------------------------------------------------------------------------
# 8. Real 2-session concurrent idempotency test + Mock conflict recovery test
# ---------------------------------------------------------------------------
def test_real_concurrent_idempotency_two_sessions(tmp_path):
    """[REAL CONCURRENCY] Two independent DB sessions concurrently generate the same snapshot."""
    db_file = tmp_path / "concurrent_hi31.db"
    eng = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True)
    Base.metadata.create_all(bind=eng)
    upgrade_hi31(eng)
    SessionLocal = sessionmaker(bind=eng, autoflush=False, autocommit=False, future=True)

    setup_db = SessionLocal()
    dept = Department(code="D_CONC", name="并发测试科", open_beds=20)
    batch = DataBatch(batch_code="B_CONC", source_type="demo", filename="conc.xlsx")
    setup_db.add_all([dept, batch])
    setup_db.commit()
    _seed_full_month_ops(setup_db, dept.id, batch.id, 2026, 1, revenue_per_day=1500.0)
    setup_db.close()

    barrier = threading.Barrier(2)

    def _worker():
        sess = SessionLocal()
        try:
            svc = MetricSnapshotService(sess)
            barrier.wait(timeout=5)
            snap, created = svc.generate_and_save_snapshot(
                "hosp_medical_revenue", "month", "2026-01", data_batch_version="B_CONC"
            )
            return snap.id, snap.snapshot_key, created
        finally:
            sess.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_worker)
        f2 = pool.submit(_worker)
        r1 = f1.result(timeout=10)
        r2 = f2.result(timeout=10)

    assert r1[0] == r2[0]  # Both sessions obtained the exact same snapshot ID
    assert r1[1] == r2[1]  # Same snapshot_key

    check_db = SessionLocal()
    try:
        assert check_db.query(Hi31MetricSnapshot).count() == 1
    finally:
        check_db.close()
        eng.dispose()


def test_mock_conflict_recovery_idempotency(isolated_db):
    """[MOCK] Explicitly verifies IntegrityError recovery path when pre-check misses a concurrent insert."""
    db, _ = isolated_db
    dept = Department(code="D3", name="测试骨科", open_beds=25)
    batch = DataBatch(batch_code="B3", source_type="demo", filename="demo.xlsx")
    db.add_all([dept, batch])
    db.commit()
    _seed_full_month_ops(db, dept.id, batch.id, 2026, 1, revenue_per_day=2000.0)

    svc = MetricSnapshotService(db)
    s1, c1 = svc.generate_and_save_snapshot("hosp_medical_revenue", "month", "2026-01", data_batch_version="B3")
    assert c1 is True

    orig_query = db.query
    first_check_done = {"flag": False}

    class _MockQuery:
        def __init__(self, real_q):
            self._real_q = real_q

        def filter(self, *args, **kwargs):
            return _MockQuery(self._real_q.filter(*args, **kwargs))

        def first(self):
            if not first_check_done["flag"]:
                first_check_done["flag"] = True
                return None
            return self._real_q.first()

    def _patched_query(model, *args, **kwargs):
        q = orig_query(model, *args, **kwargs)
        if model is Hi31MetricSnapshot:
            return _MockQuery(q)
        return q

    with patch.object(db, "query", side_effect=_patched_query):
        s_conc, c_conc = svc.generate_and_save_snapshot("hosp_medical_revenue", "month", "2026-01", data_batch_version="B3")
    assert c_conc is False
    assert s_conc.id == s1.id


# ---------------------------------------------------------------------------
# 9. API & RBAC permission tests
# ---------------------------------------------------------------------------
def _login(client: TestClient, username: str, password: str) -> str:
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def test_hi31_api_and_rbac_isolation():
    with TestClient(app) as client:
        assert client.get("/api/v1/hi31/metrics").status_code == 401

        dean_h = {"Authorization": f"Bearer {_login(client, 'dean', 'Dean@2026')}"}
        dir_h = {"Authorization": f"Bearer {_login(client, 'director_w2', 'Dept@2026')}"}

        r_metrics = client.get("/api/v1/hi31/metrics", headers=dean_h)
        assert r_metrics.status_code == 200 and r_metrics.json()["count"] == 16

        # Unknown batch & unknown calc_rule_version rejected with 400
        assert client.post(
            "/api/v1/hi31/snapshots/generate", headers=dean_h,
            json={"metric_id": "hosp_medical_revenue", "period_label": "2026-01", "data_batch_version": "NO_SUCH_BATCH"},
        ).status_code == 400
        assert client.post(
            "/api/v1/hi31/snapshots/generate", headers=dean_h,
            json={"metric_id": "hosp_medical_revenue", "period_label": "2026-01", "calc_rule_version": "fake_v9"},
        ).status_code == 400

        # Dean can generate & compare hospital-level metric (resolves latest real batch)
        r_gen = client.post(
            "/api/v1/hi31/snapshots/generate", headers=dean_h,
            json={"metric_id": "hosp_medical_revenue", "period_type": "month", "period_label": "2026-01"},
        )
        assert r_gen.status_code == 200 and r_gen.json()["status"] == "ok"

        r_comp = client.get(
            "/api/v1/hi31/metrics/hosp_medical_revenue/comparison", headers=dean_h, params={"period_label": "2026-01"}
        )
        assert r_comp.status_code == 200 and r_comp.json()["source_caliber"] == "caliber_ops_daily"

        # dept_director cannot access hospital scope
        assert client.get(
            "/api/v1/hi31/metrics/hosp_medical_revenue/comparison", headers=dir_h,
            params={"period_label": "2026-01", "dimension_type": "hospital", "dimension_id": "ALL"},
        ).status_code == 403

        own_dept = client.get("/api/v1/auth/me", headers=dir_h).json()["department_id"]
        other_dept = own_dept + 1 if own_dept else 999

        assert client.get(
            "/api/v1/hi31/metrics/hosp_medical_revenue/comparison", headers=dir_h,
            params={"period_label": "2026-01", "dimension_type": "department", "dimension_id": str(own_dept)},
        ).status_code == 200
        assert client.get(
            "/api/v1/hi31/metrics/hosp_medical_revenue/comparison", headers=dir_h,
            params={"period_label": "2026-01", "dimension_type": "department", "dimension_id": str(other_dept)},
        ).status_code == 403


# ---------------------------------------------------------------------------
# 10. Isolated migration test: upgrade -> downgrade -> re-upgrade
# ---------------------------------------------------------------------------
def test_hi31_stage1_migration_upgrade_downgrade_reupgrade(tmp_path):
    db_file = tmp_path / "hi31_stage1_mig.db"
    eng = create_engine(f"sqlite:///{db_file}", future=True)
    try:
        hi31_names = {
            "hi31_metric_snapshots",
            "hi31_anomaly_events",
            "hi31_attribution_runs",
            "hi31_external_events",
            "hi31_external_correlations",
        }
        baseline_tables = [t for name, t in Base.metadata.tables.items() if name not in hi31_names]
        Base.metadata.create_all(bind=eng, tables=baseline_tables)
        before_tables = set(inspect(eng).get_table_names())
        assert not (hi31_names & before_tables) and len(before_tables) == 49

        assert set(upgrade_hi31(eng)) == hi31_names
        after_up = set(inspect(eng).get_table_names())
        assert after_up - before_tables == hi31_names and len(after_up) == 54

        assert set(downgrade_hi31(eng)) == hi31_names
        assert set(inspect(eng).get_table_names()) == before_tables

        assert set(upgrade_hi31(eng)) == hi31_names
        assert set(inspect(eng).get_table_names()) == after_up
    finally:
        eng.dispose()


# ---------------------------------------------------------------------------
# 11. Task 1: DRG child-table batch isolation (same business case + same case_id)
# ---------------------------------------------------------------------------
def test_drg_child_table_batch_isolation_same_business_case(isolated_db):
    db, _ = isolated_db
    from app.modules.drg_intelligence.models import DrgIntelCaseGrouping, DrgIntelGroup

    dept = Department(code="D_DRG_ISO", name="DRG子表隔离科", open_beds=20)
    cat_drug = DrgIntelExpenseCategory(code="CAT_DRUG_I", level1_name="药品费", level2_examples="西药", is_unclassified_bucket=False)
    cat_exam = DrgIntelExpenseCategory(code="CAT_EXAM_I", level1_name="检查费", level2_examples="CT", is_unclassified_bucket=False)
    grp = DrgIntelGroup(drg_code="DRG_ISO_01", drg_name="测试病组", drg_version="CHS-DRG 2.0", mdc_code="MDC_A", department_id=1, base_weight=1.0)
    db.add_all([dept, cat_drug, cat_exam])
    db.flush()
    grp.department_id = dept.id
    db.add(grp)
    db.flush()

    # Same business case (source_record_id="BIZ-CASE-001") in v1 and v2
    c_v1 = DrgIntelCase(
        case_uid="ISO_V1_U1", case_no="ISO_V1_C1", department_id=dept.id, month_key="2026-01",
        admit_date=date(2026, 1, 2), discharge_date=date(2026, 1, 8), los_days=6,
        physician_code="P1", insurance_type="职工医保",
        source_dataset="ds_ver", source_record_id="BIZ-CASE-001", data_version="v1",
    )
    c_v2 = DrgIntelCase(
        case_uid="ISO_V2_U1", case_no="ISO_V2_C1", department_id=dept.id, month_key="2026-01",
        admit_date=date(2026, 1, 2), discharge_date=date(2026, 1, 8), los_days=6,
        physician_code="P1", insurance_type="职工医保",
        source_dataset="ds_ver", source_record_id="BIZ-CASE-001", data_version="v2",
    )
    db.add_all([c_v1, c_v2])
    db.flush()
    db.add_all([
        DrgIntelCaseGrouping(case_id=c_v1.id, drg_group_id=grp.id, drg_version="CHS-DRG 2.0", is_current=True),
        DrgIntelCaseGrouping(case_id=c_v2.id, drg_group_id=grp.id, drg_version="CHS-DRG 2.0", is_current=True),
    ])

    # Settlements: v1 has cost=1000, payable=1200 (balance +200); v2 has cost=3000, payable=2500 (balance -500)
    db.add_all([
        DrgIntelSettlement(
            case_id=c_v1.id, drg_payable=Decimal("1200.00"), actual_total_cost=Decimal("1000.00"),
            drg_balance=Decimal("200.00"), settlement_status="settled", source_dataset="ds_ver", data_version="v1",
        ),
        DrgIntelSettlement(
            case_id=c_v2.id, drg_payable=Decimal("2500.00"), actual_total_cost=Decimal("3000.00"),
            drg_balance=Decimal("-500.00"), settlement_status="settled", source_dataset="ds_ver", data_version="v2",
        ),
    ])

    # Expense items: attach BOTH v1 items AND a stray v2 item onto c_v1.id to prove child-table filtering!
    db.add_all([
        DrgIntelExpenseItem(
            case_id=c_v1.id, category_id=cat_drug.id, raw_item_name="药A", raw_subject="西药",
            raw_amount=Decimal("200.00"), unit_price=Decimal("200.00"), quantity=1.0,
            standard_category="药品费", sub_category="西药", is_unclassified=False,
            source_dataset="ds_ver", source_record_id="E1", data_version="v1",
        ),
        DrgIntelExpenseItem(
            case_id=c_v1.id, category_id=cat_exam.id, raw_item_name="检A", raw_subject="检查",
            raw_amount=Decimal("800.00"), unit_price=Decimal("800.00"), quantity=1.0,
            standard_category="检查费", sub_category="CT", is_unclassified=False,
            source_dataset="ds_ver", source_record_id="E2", data_version="v1",
        ),
        # Cross-version pollution attempt on c_v1.id tagged with data_version="v2" (and unclassified!)
        DrgIntelExpenseItem(
            case_id=c_v1.id, category_id=cat_drug.id, raw_item_name="污染项", raw_subject="西药",
            raw_amount=Decimal("9999.00"), unit_price=Decimal("9999.00"), quantity=1.0,
            standard_category="药品费", sub_category="西药", is_unclassified=True,
            source_dataset="ds_ver", source_record_id="E_POLLUTE", data_version="v2",
        ),
        # Legitimate v2 items on c_v2.id: drug=1500, exam=1500 (50% share)
        DrgIntelExpenseItem(
            case_id=c_v2.id, category_id=cat_drug.id, raw_item_name="药B", raw_subject="西药",
            raw_amount=Decimal("1500.00"), unit_price=Decimal("1500.00"), quantity=1.0,
            standard_category="药品费", sub_category="西药", is_unclassified=False,
            source_dataset="ds_ver", source_record_id="E3", data_version="v2",
        ),
        DrgIntelExpenseItem(
            case_id=c_v2.id, category_id=cat_exam.id, raw_item_name="检B", raw_subject="检查",
            raw_amount=Decimal("1500.00"), unit_price=Decimal("1500.00"), quantity=1.0,
            standard_category="检查费", sub_category="CT", is_unclassified=False,
            source_dataset="ds_ver", source_record_id="E4", data_version="v2",
        ),
    ])
    db.commit()

    svc = MetricSnapshotService(db)
    # 1. cost_total_actual: v1=1000 (ignores 9999 v2 item on c_v1.id!), v2=3000
    t1, _ = svc.generate_and_save_snapshot("cost_total_actual", "month", "2026-01", data_batch_version="ds_ver:v1")
    t2, _ = svc.generate_and_save_snapshot("cost_total_actual", "month", "2026-01", data_batch_version="ds_ver:v2")
    assert Decimal(t1.metric_value) == Decimal("1000.000000") and t1.value_state == MetricValueState.VALID.value
    assert Decimal(t2.metric_value) == Decimal("3000.000000") and t2.value_state == MetricValueState.VALID.value

    # 2. cost_avg_per_case: v1=1000, v2=3000
    a1, _ = svc.generate_and_save_snapshot("cost_avg_per_case", "month", "2026-01", data_batch_version="ds_ver:v1")
    a2, _ = svc.generate_and_save_snapshot("cost_avg_per_case", "month", "2026-01", data_batch_version="ds_ver:v2")
    assert Decimal(a1.metric_value) == Decimal("1000.000000")
    assert Decimal(a2.metric_value) == Decimal("3000.000000")

    # 3. cost_category_share_pct: v1 drug=20%, v2 drug=50%
    sh1, _ = svc.generate_and_save_snapshot(
        "cost_category_share_pct", "month", "2026-01",
        dimension_type="expense_category", dimension_id="药品费", data_batch_version="ds_ver:v1",
    )
    sh2, _ = svc.generate_and_save_snapshot(
        "cost_category_share_pct", "month", "2026-01",
        dimension_type="expense_category", dimension_id="药品费", data_batch_version="ds_ver:v2",
    )
    assert Decimal(sh1.metric_value) == Decimal("20.000000")
    assert Decimal(sh2.metric_value) == Decimal("50.000000")

    # 4. drg_settled_balance: v1=+200, v2=-500
    b1, _ = svc.generate_and_save_snapshot("drg_settled_balance", "month", "2026-01", data_batch_version="ds_ver:v1")
    b2, _ = svc.generate_and_save_snapshot("drg_settled_balance", "month", "2026-01", data_batch_version="ds_ver:v2")
    assert Decimal(b1.metric_value) == Decimal("200.000000")
    assert Decimal(b2.metric_value) == Decimal("-500.000000")

    # 5. drg_data_quality_blocker_groups: v1=0 (stray unclassified v2 item ignored!)
    dq1, _ = svc.generate_and_save_snapshot("drg_data_quality_blocker_groups", "month", "2026-01", data_batch_version="ds_ver:v1")
    assert Decimal(dq1.metric_value) == Decimal("0.000000") and dq1.value_state == MetricValueState.ZERO.value


# ---------------------------------------------------------------------------
# 12. Task 2: incomplete_reason persistence & API exposure
# ---------------------------------------------------------------------------
def test_incomplete_reason_persistence_and_api_exposure(tmp_path):
    db_file = tmp_path / "inc_reason.db"
    eng = create_engine(f"sqlite:///{db_file}", future=True)
    Base.metadata.create_all(bind=eng)
    upgrade_hi31(eng)
    Sess = sessionmaker(bind=eng, autoflush=False, autocommit=False, future=True)

    s1 = Sess()
    dept = Department(code="D_IR", name="原因持久化科", open_beds=10)
    batch = DataBatch(batch_code="B_IR", source_type="demo", filename="ir.xlsx")
    s1.add_all([dept, batch])
    s1.commit()
    _seed_full_month_ops(s1, dept.id, batch.id, 2026, 1, revenue_per_day=100.0, days_override=10)
    _seed_full_month_ops(s1, dept.id, batch.id, 2026, 2, revenue_per_day=100.0, days_override=12)

    svc1 = MetricSnapshotService(s1)
    comp = svc1.compute_yoy_mom("hosp_medical_revenue", "month", "2026-02", data_batch_version="B_IR")
    assert comp["current"]["value_state"] == MetricValueState.INCOMPLETE.value
    assert comp["current"]["incomplete_reason"] and "12/28" in comp["current"]["incomplete_reason"]
    assert comp["mom"]["reference_value_state"] == MetricValueState.INCOMPLETE.value
    assert comp["mom"]["reference_incomplete_reason"] and "10/31" in comp["mom"]["reference_incomplete_reason"]
    s1.close()

    # Re-open a brand new session to prove DB persistence
    s2 = Sess()
    row = s2.query(Hi31MetricSnapshot).filter(Hi31MetricSnapshot.period_label == "2026-02").first()
    assert row is not None
    assert row.incomplete_reason is not None and "12/28" in row.incomplete_reason
    s2.close()
    eng.dispose()


# ---------------------------------------------------------------------------
# 13. Task 3: Strict 5-state priority boundaries
# ---------------------------------------------------------------------------
def test_five_state_priority_boundaries(isolated_db):
    db, _ = isolated_db
    dept = Department(code="D_5S", name="五态优先级科", open_beds=10)
    batch = DataBatch(batch_code="B_5S", source_type="demo", filename="5s.xlsx")
    db.add_all([dept, batch])
    db.commit()
    svc = MetricSnapshotService(db)

    # 1. No records -> MISSING
    _, _, _, _, _, r_miss = svc.compute_metric("hosp_medical_revenue", "month", "2024-01", data_batch_version="B_5S")
    assert r_miss.value_state == MetricValueState.MISSING and r_miss.metric_value is None

    # 2. Records exist, ALL required fields NULL -> INCOMPLETE (NOT MISSING)
    _seed_full_month_ops(db, dept.id, batch.id, 2026, 1, revenue_per_day=None)
    _, _, _, _, _, r_all_null = svc.compute_metric("hosp_medical_revenue", "month", "2026-01", data_batch_version="B_5S")
    assert r_all_null.value_state == MetricValueState.INCOMPLETE and r_all_null.metric_value is None
    assert r_all_null.incomplete_reason and "全部缺失" in r_all_null.incomplete_reason

    # 3. Incomplete data AND denom == 0 -> INCOMPLETE (NOT NULL_DENOM_ZERO)
    _seed_full_month_ops(db, dept.id, batch.id, 2026, 2, occupied_per_day=5.0, open_per_day=0.0, days_override=10)
    _, _, _, _, _, r_inc_d0 = svc.compute_metric("hosp_bed_occupancy_rate", "month", "2026-02", data_batch_version="B_5S")
    assert r_inc_d0.value_state == MetricValueState.INCOMPLETE and r_inc_d0.metric_value is None

    # 4. Complete data AND denom == 0 -> NULL_DENOM_ZERO
    _seed_full_month_ops(db, dept.id, batch.id, 2026, 3, occupied_per_day=5.0, open_per_day=0.0)
    _, _, _, _, _, r_d0 = svc.compute_metric("hosp_bed_occupancy_rate", "month", "2026-03", data_batch_version="B_5S")
    assert r_d0.value_state == MetricValueState.NULL_DENOM_ZERO and r_d0.metric_value is None

    # 5. Complete data AND real zero -> ZERO
    _seed_full_month_ops(db, dept.id, batch.id, 2026, 4, revenue_per_day=0.0)
    _, _, _, _, _, r_zero = svc.compute_metric("hosp_medical_revenue", "month", "2026-04", data_batch_version="B_5S")
    assert r_zero.value_state == MetricValueState.ZERO and r_zero.metric_value == Decimal("0.000000")

    # 6. DRG cases exist, ALL settlements missing -> INCOMPLETE (NOT NULL_DENOM_ZERO)
    # 7. DRG cases exist, ALL clinical profiles missing/invalid -> INCOMPLETE (NOT NULL_DENOM_ZERO)
    c_only = DrgIntelCase(
        case_uid="5S_U1", case_no="5S_C1", department_id=dept.id, month_key="2026-05",
        admit_date=date(2026, 5, 2), discharge_date=date(2026, 5, 6), los_days=4,
        physician_code="P1", insurance_type="职工医保", source_dataset="ds_5s", source_record_id="R1", data_version="v1",
    )
    db.add(c_only)
    db.flush()
    db.add(DrgIntelClinicalProfile(
        case_id=c_only.id, main_diag_code="J18.9", main_diag_name="肺炎", severity_tier="undetermined",
    ))
    db.commit()

    _, _, _, _, _, r_drg_noset = svc.compute_metric("cost_avg_per_case", "month", "2026-05", data_batch_version="ds_5s:v1")
    assert r_drg_noset.value_state == MetricValueState.INCOMPLETE and r_drg_noset.metric_value is None

    _, _, _, _, _, r_drg_nobal = svc.compute_metric("drg_settled_balance", "month", "2026-05", data_batch_version="ds_5s:v1")
    assert r_drg_nobal.value_state == MetricValueState.INCOMPLETE and r_drg_nobal.metric_value is None

    _, _, _, _, _, r_drg_nocpx = svc.compute_metric("drg_high_complexity_ratio_pct", "month", "2026-05", data_batch_version="ds_5s:v1")
    assert r_drg_nocpx.value_state == MetricValueState.INCOMPLETE and r_drg_nocpx.metric_value is None


# ---------------------------------------------------------------------------
# 14. Task 4: list_hi31_snapshots dept_director invalid dimension_id -> HTTP 400
# ---------------------------------------------------------------------------
def test_list_snapshots_dept_director_invalid_dimension_id():
    with TestClient(app) as client:
        dir_h = {"Authorization": f"Bearer {_login(client, 'director_w2', 'Dept@2026')}"}
        own_dept = client.get("/api/v1/auth/me", headers=dir_h).json()["department_id"]
        other_dept = own_dept + 1 if own_dept else 999

        # Invalid string & empty string -> HTTP 400 (NEVER 500)
        assert client.get(
            "/api/v1/hi31/snapshots", headers=dir_h,
            params={"dimension_type": "department", "dimension_id": "not_an_int"},
        ).status_code == 400
        assert client.get(
            "/api/v1/hi31/snapshots", headers=dir_h,
            params={"dimension_type": "department", "dimension_id": ""},
        ).status_code == 400

        # Valid own department -> HTTP 200 (and incomplete_reason field exposed)
        r_ok = client.get(
            "/api/v1/hi31/snapshots", headers=dir_h,
            params={"dimension_type": "department", "dimension_id": str(own_dept)},
        )
        assert r_ok.status_code == 200

        # Other department -> HTTP 403
        assert client.get(
            "/api/v1/hi31/snapshots", headers=dir_h,
            params={"dimension_type": "department", "dimension_id": str(other_dept)},
        ).status_code == 403


# ---------------------------------------------------------------------------
# 15. TD-01 Closure: cost_total_actual empty target category -> ZERO (not INCOMPLETE)
# ---------------------------------------------------------------------------
def test_td01_cost_total_actual_empty_category_is_zero(isolated_db):
    db, _ = isolated_db
    dept = Department(code="D_TD01", name="TD01测试科", open_beds=20)
    cat_drug = DrgIntelExpenseCategory(code="CAT_DRUG_T", level1_name="药品费", level2_examples="西药", is_unclassified_bucket=False)
    cat_exam = DrgIntelExpenseCategory(code="CAT_EXAM_T", level1_name="检查费", level2_examples="CT", is_unclassified_bucket=False)
    db.add_all([dept, cat_drug, cat_exam])
    db.flush()

    # Case 1 (2026-01): complete expense items in 药品费 only; 检查费 has 0 items -> ZERO
    c1 = DrgIntelCase(
        case_uid="TD01_U1", case_no="TD01_C1", department_id=dept.id, month_key="2026-01",
        admit_date=date(2026, 1, 2), discharge_date=date(2026, 1, 6), los_days=4,
        physician_code="P1", insurance_type="职工医保",
        source_dataset="ds_td01", source_record_id="R1", data_version="v1",
    )
    # Case 2 (2026-02): NO expense items at all in batch -> INCOMPLETE
    c2 = DrgIntelCase(
        case_uid="TD01_U2", case_no="TD01_C2", department_id=dept.id, month_key="2026-02",
        admit_date=date(2026, 2, 2), discharge_date=date(2026, 2, 6), los_days=4,
        physician_code="P1", insurance_type="职工医保",
        source_dataset="ds_td01", source_record_id="R2", data_version="v1",
    )
    # Case 3 (2026-03): has C1 unmapped non-CAT_OTHER item; 检查费 has 0 items -> INCOMPLETE
    c3 = DrgIntelCase(
        case_uid="TD01_U3", case_no="TD01_C3", department_id=dept.id, month_key="2026-03",
        admit_date=date(2026, 3, 2), discharge_date=date(2026, 3, 6), los_days=4,
        physician_code="P1", insurance_type="职工医保",
        source_dataset="ds_td01", source_record_id="R3", data_version="v1",
    )
    db.add_all([c1, c2, c3])
    db.flush()
    db.add_all([
        DrgIntelExpenseItem(
            case_id=c1.id, category_id=cat_drug.id, raw_item_name="药A", raw_subject="西药",
            raw_amount=Decimal("500.00"), unit_price=Decimal("500.00"), quantity=1.0,
            standard_category="药品费", sub_category="西药", is_unclassified=False,
            source_dataset="ds_td01", source_record_id="E1", data_version="v1",
        ),
        DrgIntelExpenseItem(
            case_id=c3.id, category_id=cat_drug.id, raw_item_name="未映射项", raw_subject="未知",
            raw_amount=Decimal("100.00"), unit_price=Decimal("100.00"), quantity=1.0,
            standard_category="药品费", sub_category="未知", is_unclassified=True,
            source_dataset="ds_td01", source_record_id="E3", data_version="v1",
        ),
    ])
    db.commit()

    svc = MetricSnapshotService(db)
    # 1. Other categories complete, target category empty -> ZERO (not INCOMPLETE)
    s_zero, _ = svc.generate_and_save_snapshot(
        "cost_total_actual", "month", "2026-01",
        dimension_type="expense_category", dimension_id="检查费", data_batch_version="ds_td01:v1",
    )
    assert s_zero.value_state == MetricValueState.ZERO.value
    assert Decimal(s_zero.metric_value) == Decimal("0.000000")
    assert s_zero.incomplete_reason is None

    # 2. Batch completely missing expense items -> INCOMPLETE
    s_no_items, _ = svc.generate_and_save_snapshot(
        "cost_total_actual", "month", "2026-02",
        dimension_type="expense_category", dimension_id="检查费", data_batch_version="ds_td01:v1",
    )
    assert s_no_items.value_state == MetricValueState.INCOMPLETE.value
    assert s_no_items.metric_value is None
    assert s_no_items.incomplete_reason is not None

    # 3. Batch has C1 unmapped blocker -> INCOMPLETE even when target category is 0
    s_c1, _ = svc.generate_and_save_snapshot(
        "cost_total_actual", "month", "2026-03",
        dimension_type="expense_category", dimension_id="检查费", data_batch_version="ds_td01:v1",
    )
    assert s_c1.value_state == MetricValueState.INCOMPLETE.value
    assert Decimal(s_c1.metric_value) == Decimal("0.000000")
    assert s_c1.incomplete_reason is not None and "C1" in s_c1.incomplete_reason

    # 4. Unknown category -> ValueError
    with pytest.raises(ValueError, match="未知的费用类别"):
        svc.generate_and_save_snapshot(
            "cost_total_actual", "month", "2026-01",
            dimension_type="expense_category", dimension_id="不存在类别", data_batch_version="ds_td01:v1",
        )
