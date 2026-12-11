"""Deterministic rollup & mirror sync from uploaded DRG cases to daily ops and DRG Intelligence tables."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models.tables import DailyOperationalRecord, Department, DrgCase


def sync_daily_ops_from_drg_batch(db: Session, batch_id: int) -> int:
    """Deterministically roll up DRG cases into daily_operational_records by (settlement_date, department_id)
    for any (date, dept) not already covered by an explicit ops upload.
    """
    cases = db.query(DrgCase).filter(DrgCase.batch_id == batch_id).all()
    if not cases:
        return 0

    existing_keys = {
        (r[0], r[1])
        for r in db.query(DailyOperationalRecord.record_date, DailyOperationalRecord.department_id).all()
    }
    dept_beds = {d.id: (d.open_beds or 30) for d in db.query(Department).all()}

    buckets: dict[tuple[date, int], dict[str, float | int]] = {}
    for c in cases:
        rdate = c.settlement_date or c.discharge_date
        if not rdate or (rdate, c.department_id) in existing_keys:
            continue
        b = buckets.setdefault(
            (rdate, c.department_id),
            {"discharges": 0, "surgeries": 0, "occ_bd": 0.0, "rev": 0.0, "exp": 0.0, "cons": 0.0},
        )
        b["discharges"] = int(b["discharges"]) + 1
        if c.surgery_code or c.surgery_name:
            b["surgeries"] = int(b["surgeries"]) + 1
        b["occ_bd"] = float(b["occ_bd"]) + float(c.los_days or 1)
        cost = float(c.total_cost or 0.0)
        payable = float(c.drg_payable or 0.0)
        b["rev"] = float(b["rev"]) + (payable if payable > 0 else cost)
        b["exp"] = float(b["exp"]) + cost
        b["cons"] = float(b["cons"]) + cost * float(c.consumable_ratio or 0.0) / 100.0

    ops_objs = [
        DailyOperationalRecord(
            record_date=rdate,
            department_id=dept_id,
            batch_id=batch_id,
            outpatient_visits=0,
            discharges=int(b["discharges"]),
            surgeries=int(b["surgeries"]),
            open_bed_days=float(max(dept_beds.get(dept_id, 30), float(b["occ_bd"]))),
            occupied_bed_days=round(float(b["occ_bd"]), 2),
            medical_revenue=round(float(b["rev"]), 2),
            medical_expense=round(float(b["exp"]), 2),
            consumables_expense=round(float(b["cons"]), 2),
            is_suspect=False,
            suspect_reason=None,
        )
        for (rdate, dept_id), b in sorted(buckets.items())
    ]
    if ops_objs:
        db.bulk_save_objects(ops_objs)
        db.flush()
    return len(ops_objs)


def sync_drg_intel_from_drg_batch(db: Session, batch_id: int) -> int:
    """Deterministically mirror imported DrgCase rows into drg_intel_* tables."""
    from app.modules.drg_intelligence.models import (
        DrgIntelCase,
        DrgIntelCaseGrouping,
        DrgIntelClinicalProfile,
        DrgIntelGroup,
        DrgIntelSettlement,
    )

    cases = db.query(DrgCase).filter(DrgCase.batch_id == batch_id).all()
    if not cases:
        return 0

    existing_case_nos = {r[0] for r in db.query(DrgIntelCase.case_no).all()}
    existing_groups = {
        g.drg_code: g
        for g in db.query(DrgIntelGroup).filter(DrgIntelGroup.drg_version == "CHS-DRG 2.0").all()
    }

    for c in cases:
        code = (c.drg_code or "UNGROUPED").strip()
        if code not in existing_groups:
            grp = DrgIntelGroup(
                drg_code=code,
                drg_name=(c.drg_name or "未分组")[:160],
                drg_version="CHS-DRG 2.0",
                mdc_code=code[:2] if len(code) >= 2 else "ZZ",
                department_id=c.department_id,
                base_weight=float(c.weight or 1.0),
                benchmark_rate=Decimal(str(round(float(c.rate or 6650.0), 2))),
                benchmark_los=max(1, int(c.los_days or 7)),
                is_surgical=bool(c.surgery_code or c.surgery_name),
                is_active=True,
            )
            db.add(grp)
            db.flush()
            existing_groups[code] = grp

    synced = 0
    for c in cases:
        if c.case_no in existing_case_nos:
            continue
        existing_case_nos.add(c.case_no)
        ref_d = c.settlement_date or c.discharge_date or date.today()
        ic = DrgIntelCase(
            case_uid=f"IMP-{c.case_no}",
            case_no=c.case_no,
            department_id=c.department_id,
            month_key=ref_d.strftime("%Y-%m"),
            admit_date=c.admit_date or ref_d,
            discharge_date=c.discharge_date or ref_d,
            los_days=max(1, int(c.los_days or 1)),
            gender=(c.gender or "未知")[:8],
            age=int(c.age or 0),
            physician_code=(c.physician_name or "未填医师")[:32],
            insurance_type=(c.insurance_type or "城乡居民医保")[:64],
            source_dataset=f"excel_drg_batch_{batch_id}",
            source_record_id=str(c.id),
            data_version="v1.0",
            is_demo=False,
        )
        db.add(ic)
        db.flush()

        code = (c.drg_code or "UNGROUPED").strip()
        grp = existing_groups[code]
        db.add(DrgIntelCaseGrouping(
            case_id=ic.id,
            drg_group_id=grp.id,
            drg_version="CHS-DRG 2.0",
            is_current=True,
            grouping_status="ungrouped" if code == "UNGROUPED" else "grouped",
            rule_version="import_v1.0",
        ))
        payable = Decimal(str(round(float(c.drg_payable or 0.0), 2)))
        cost = Decimal(str(round(float(c.total_cost or 0.0), 2)))
        bal = Decimal(str(round(float(c.profit_loss if c.profit_loss is not None else (payable - cost)), 2)))
        surplus_pct = round(float(bal / payable * 100), 2) if payable > 0 else None
        db.add(DrgIntelSettlement(
            case_id=ic.id,
            drg_payable=payable if payable > 0 else None,
            actual_total_cost=cost,
            drg_balance=bal,
            surplus_ratio_pct=surplus_pct,
            settlement_status="settled",
            calc_rule_version="import_v1.0",
            source_dataset=f"excel_drg_batch_{batch_id}",
            data_version="v1.0",
        ))
        db.add(DrgIntelClinicalProfile(
            case_id=ic.id,
            main_diag_code=(c.main_diag_code or "UNKNOWN")[:32],
            main_diag_name=(c.main_diag_name or "未填写")[:160],
            other_diags=c.other_diags,
            surgery_code=c.surgery_code[:64] if c.surgery_code else None,
            surgery_name=c.surgery_name[:160] if c.surgery_name else None,
            quality_data_complete=False,
            quality_eval_status="无法评价",
        ))
        synced += 1
    db.flush()
    return synced
