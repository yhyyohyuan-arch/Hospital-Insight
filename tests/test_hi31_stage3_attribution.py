"""Automated tests for HI 3.1 Stage 3: Multi-Dimensional Attribution Engine."""

from __future__ import annotations

import calendar
import json
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import Base  # noqa: E402
from app.models.tables import DailyOperationalRecord, DataBatch, Department  # noqa: E402
from app.modules.hi31.attribution_service import AttributionService, compute_bennet_drg_decomposition  # noqa: E402
from app.modules.hi31.migrate_hi31 import upgrade as upgrade_hi31  # noqa: E402


@pytest.fixture()
def attr_db():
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


def test_bennet_common_new_disappeared_exact_conservation():
    # Stage 0.3 numeric reference case: common groups (G1, G2) + new (G3) + disappeared (G0)
    base_groups = {
        "G0": (5, Decimal("40000.00")),
        "G1": (10, Decimal("100000.00")),
        "G2": (20, Decimal("300000.00")),
    }
    target_groups = {
        "G1": (15, Decimal("165000.00")),
        "G2": (25, Decimal("400000.00")),
        "G3": (8, Decimal("138000.00")),
    }
    factors, b_tot, t_tot, exp_delta, ind_sum = compute_bennet_drg_decomposition(base_groups, target_groups)
    assert b_tot == Decimal("440000.00")
    assert t_tot == Decimal("703000.00")
    assert exp_delta == Decimal("263000.00")
    assert abs(exp_delta - ind_sum) <= Decimal("0.000001")
    assert len(factors) == 5


def test_department_additive_zero_delta_and_incomplete_blocking(attr_db):
    db = attr_db
    d1 = Department(code="A_D1", name="内科A", open_beds=20)
    d2 = Department(code="A_D2", name="外科B", open_beds=20)
    b = DataBatch(batch_code="B_ATTR", source_type="demo", filename="a.xlsx")
    db.add_all([d1, d2, b])
    db.commit()

    def _seed(dept_id: int, y: int, m: int, rev: float, days: int | None = None):
        n = days or calendar.monthrange(y, m)[1]
        for day in range(1, n + 1):
            db.add(DailyOperationalRecord(
                record_date=date(y, m, day), department_id=dept_id, batch_id=b.id,
                outpatient_visits=10, discharges=2, surgeries=1, open_bed_days=10.0, occupied_bed_days=8.0,
                medical_revenue=rev, medical_expense=rev * 0.7, consumables_expense=50.0,
            ))
        db.commit()

    # 2026-01: d1=1000/d (31k), d2=2000/d (62k) -> total 93k
    _seed(d1.id, 2026, 1, 1000.0)
    _seed(d2.id, 2026, 1, 2000.0)
    # 2026-02 (28 days): d1=1000/d (28k), d2=3000/d (84k) -> total 112k (+19k)
    _seed(d1.id, 2026, 2, 1000.0)
    _seed(d2.id, 2026, 2, 3000.0)
    # 2026-03 (incomplete: only 5 days)
    _seed(d1.id, 2026, 3, 1000.0, days=5)

    svc = AttributionService(db)
    # 1. Normal additive attribution -> exact 0.00 conservation
    run_ok = svc.run_attribution("hosp_medical_revenue", "2026-01", "2026-02", "hospital", "ALL", "department", "B_ATTR")
    assert run_ok.attribution_status == "completed"
    assert run_ok.quality_grade == "high_quality"
    assert run_ok.conservation_status == "passed"
    assert Decimal(run_ok.residual_value) == Decimal("0.000000")

    # 2. total_delta == 0 priority branch -> completed / high_quality
    run_zero = svc.run_attribution("hosp_medical_revenue", "2026-01", "2026-01", "hospital", "ALL", "department", "B_ATTR")
    assert run_zero.attribution_status == "completed" and run_zero.quality_grade == "high_quality"

    # 3. INCOMPLETE input -> not_attributable
    run_inc = svc.run_attribution("hosp_medical_revenue", "2026-02", "2026-03", "hospital", "ALL", "department", "B_ATTR")
    assert run_inc.attribution_status == "not_attributable" and run_inc.quality_grade == "not_attributable"


def test_db_backed_drg_bennet_8cat_and_non_additive_guard(attr_db):
    from app.modules.drg_intelligence.models import (
        DrgIntelCase,
        DrgIntelCaseGrouping,
        DrgIntelExpenseCategory,
        DrgIntelExpenseItem,
        DrgIntelGroup,
        DrgIntelSettlement,
    )

    db = attr_db
    dept = Department(code="A_DRG", name="归因DRG科", open_beds=20)
    cat_drug = DrgIntelExpenseCategory(code="CAT_DRUG_A", level1_name="药品费", level2_examples="西药", is_unclassified_bucket=False)
    cat_exam = DrgIntelExpenseCategory(code="CAT_EXAM_A", level1_name="检查费", level2_examples="CT", is_unclassified_bucket=False)
    db.add_all([dept, cat_drug, cat_exam])
    db.flush()

    g1 = DrgIntelGroup(drg_code="DRG_A1", drg_name="病组1", drg_version="CHS-DRG 2.0", mdc_code="MDC_A", department_id=dept.id, base_weight=1.0)
    g2 = DrgIntelGroup(drg_code="DRG_A2", drg_name="病组2", drg_version="CHS-DRG 2.0", mdc_code="MDC_A", department_id=dept.id, base_weight=1.2)
    db.add_all([g1, g2])
    db.flush()

    # Jan: 1 case in DRG_A1 (drug=400, exam=600, total=1000)
    # Feb: 1 case in DRG_A1 (drug=700, exam=600, total=1300) + 1 new case in DRG_A2 (drug=500, exam=500, total=1000)
    c_jan = DrgIntelCase(
        case_uid="AD_U1", case_no="AD_C1", department_id=dept.id, month_key="2026-01",
        admit_date=date(2026, 1, 2), discharge_date=date(2026, 1, 6), los_days=4,
        physician_code="P1", insurance_type="职工医保", source_dataset="ds_ad", source_record_id="R1", data_version="v1",
    )
    c_feb1 = DrgIntelCase(
        case_uid="AD_U2", case_no="AD_C2", department_id=dept.id, month_key="2026-02",
        admit_date=date(2026, 2, 2), discharge_date=date(2026, 2, 6), los_days=4,
        physician_code="P1", insurance_type="职工医保", source_dataset="ds_ad", source_record_id="R2", data_version="v1",
    )
    c_feb2 = DrgIntelCase(
        case_uid="AD_U3", case_no="AD_C3", department_id=dept.id, month_key="2026-02",
        admit_date=date(2026, 2, 3), discharge_date=date(2026, 2, 7), los_days=4,
        physician_code="P1", insurance_type="职工医保", source_dataset="ds_ad", source_record_id="R3", data_version="v1",
    )
    db.add_all([c_jan, c_feb1, c_feb2])
    db.flush()
    db.add_all([
        DrgIntelCaseGrouping(case_id=c_jan.id, drg_group_id=g1.id, drg_version="CHS-DRG 2.0", is_current=True),
        DrgIntelCaseGrouping(case_id=c_feb1.id, drg_group_id=g1.id, drg_version="CHS-DRG 2.0", is_current=True),
        DrgIntelCaseGrouping(case_id=c_feb2.id, drg_group_id=g2.id, drg_version="CHS-DRG 2.0", is_current=True),
        DrgIntelSettlement(case_id=c_jan.id, drg_payable=Decimal("1200.00"), actual_total_cost=Decimal("1000.00"), drg_balance=Decimal("200.00"), settlement_status="settled", source_dataset="ds_ad", data_version="v1"),
        DrgIntelSettlement(case_id=c_feb1.id, drg_payable=Decimal("1200.00"), actual_total_cost=Decimal("1300.00"), drg_balance=Decimal("-100.00"), settlement_status="settled", source_dataset="ds_ad", data_version="v1"),
        DrgIntelSettlement(case_id=c_feb2.id, drg_payable=Decimal("1200.00"), actual_total_cost=Decimal("1000.00"), drg_balance=Decimal("200.00"), settlement_status="settled", source_dataset="ds_ad", data_version="v1"),
        DrgIntelExpenseItem(case_id=c_jan.id, category_id=cat_drug.id, raw_item_name="药", raw_subject="西药", raw_amount=Decimal("400.00"), unit_price=Decimal("400.00"), quantity=1.0, standard_category="药品费", sub_category="西药", is_unclassified=False, source_dataset="ds_ad", source_record_id="E1", data_version="v1"),
        DrgIntelExpenseItem(case_id=c_jan.id, category_id=cat_exam.id, raw_item_name="检", raw_subject="检查", raw_amount=Decimal("600.00"), unit_price=Decimal("600.00"), quantity=1.0, standard_category="检查费", sub_category="CT", is_unclassified=False, source_dataset="ds_ad", source_record_id="E2", data_version="v1"),
        DrgIntelExpenseItem(case_id=c_feb1.id, category_id=cat_drug.id, raw_item_name="药", raw_subject="西药", raw_amount=Decimal("700.00"), unit_price=Decimal("700.00"), quantity=1.0, standard_category="药品费", sub_category="西药", is_unclassified=False, source_dataset="ds_ad", source_record_id="E3", data_version="v1"),
        DrgIntelExpenseItem(case_id=c_feb1.id, category_id=cat_exam.id, raw_item_name="检", raw_subject="检查", raw_amount=Decimal("600.00"), unit_price=Decimal("600.00"), quantity=1.0, standard_category="检查费", sub_category="CT", is_unclassified=False, source_dataset="ds_ad", source_record_id="E4", data_version="v1"),
        DrgIntelExpenseItem(case_id=c_feb2.id, category_id=cat_drug.id, raw_item_name="药", raw_subject="西药", raw_amount=Decimal("500.00"), unit_price=Decimal("500.00"), quantity=1.0, standard_category="药品费", sub_category="西药", is_unclassified=False, source_dataset="ds_ad", source_record_id="E5", data_version="v1"),
        DrgIntelExpenseItem(case_id=c_feb2.id, category_id=cat_exam.id, raw_item_name="检", raw_subject="检查", raw_amount=Decimal("500.00"), unit_price=Decimal("500.00"), quantity=1.0, standard_category="检查费", sub_category="CT", is_unclassified=False, source_dataset="ds_ad", source_record_id="E6", data_version="v1"),
    ])
    db.commit()

    svc = AttributionService(db)
    # 1. End-to-end DB DRG Bennet attribution (1000 -> 2300, delta=+1300)
    r_bennet = svc.run_attribution("cost_total_actual", "2026-01", "2026-02", "hospital", "ALL", "drg_group", "ds_ad:v1")
    assert r_bennet.attribution_status == "completed" and r_bennet.conservation_status == "passed"
    assert Decimal(r_bennet.residual_value) == Decimal("0.000000")

    # 2. End-to-end DB 8-category unit-cost attribution (1000 -> 1150, delta=+150)
    r_cat = svc.run_attribution("cost_avg_per_case", "2026-01", "2026-02", "hospital", "ALL", "expense_category", "ds_ad:v1")
    assert r_cat.attribution_status == "completed" and r_cat.conservation_status == "passed"
    assert Decimal(r_cat.residual_value) == Decimal("0.000000")

    # 3. Non-additive metric blocked from department additive drill
    with pytest.raises(ValueError, match="非科室可加性指标"):
        svc.run_attribution("cost_avg_per_case", "2026-01", "2026-02", "hospital", "ALL", "department", "ds_ad:v1")
