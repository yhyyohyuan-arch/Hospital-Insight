import json
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, require_roles, write_audit_log
from app.models.tables import (
    DataBatch,
    DataQualityRecord,
    DepartmentAliasMapping,
    FeeCategoryMapping,
    User,
)
from app.modules.data_processing.excel_service import (
    commit_upload_file,
    generate_excel_template,
    inspect_upload_file,
)
from app.modules.data_processing.qwen_router_service import (
    get_qwen_status,
    smart_inspect_upload_file,
)
from app.modules.data_processing.seed_demo import seed_demo_data

router = APIRouter(prefix="/api/v1/data-center", tags=["数据中心"])


class AliasCreate(BaseModel):
    raw_name: str
    standard_name: str
    notes: Optional[str] = None


class FeeMappingCreate(BaseModel):
    raw_subject: str
    standard_category: str
    sub_category: str
    is_tcm: bool = False
    is_antibiotic: bool = False
    notes: Optional[str] = None


@router.get("/batches")
def list_batches(
    _user: User = Depends(require_roles("super_admin", "dean", "ops_manager", "compliance_auditor")),
    db: Session = Depends(get_db),
):
    rows = db.query(DataBatch).order_by(DataBatch.id.desc()).all()
    return [
        {
            "id": r.id,
            "batch_code": r.batch_code,
            "source_type": r.source_type,
            "filename": r.filename,
            "status": r.status,
            "record_count": r.record_count,
            "quality_status": r.quality_status,
            "quality_summary": json.loads(r.quality_summary_json) if r.quality_summary_json else {},
            "uploaded_by": r.uploaded_by,
            "is_demo": r.is_demo,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


@router.get("/quality")
def list_quality_records(
    batch_id: Optional[int] = Query(default=None),
    severity: Optional[str] = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    _user: User = Depends(require_roles("super_admin", "dean", "ops_manager", "compliance_auditor")),
    db: Session = Depends(get_db),
):
    q = db.query(DataQualityRecord)
    if batch_id:
        q = q.filter(DataQualityRecord.batch_id == batch_id)
    if severity:
        q = q.filter(DataQualityRecord.severity == severity)
    rows = q.order_by(DataQualityRecord.id.desc()).limit(limit).all()
    return [
        {
            "id": r.id,
            "batch_id": r.batch_id,
            "check_type": r.check_type,
            "severity": r.severity,
            "target_table": r.target_table,
            "target_ref": r.target_ref,
            "message": r.message,
            "is_resolved": r.is_resolved,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


@router.post("/demo/reset")
def reset_demo(
    current_user: User = Depends(require_roles("super_admin", "ops_manager")),
    db: Session = Depends(get_db),
):
    result = seed_demo_data(db, reset=True)
    write_audit_log(db, current_user, "reset_demo_data", "data_center", result)
    return result


def _sqlite_db_file(db: Session):
    from pathlib import Path

    bind = db.get_bind()
    if bind is None or bind.dialect.name != "sqlite":
        return None
    raw = bind.url.database
    if not raw or raw == ":memory:":
        return None
    p = Path(raw)
    return p if p.is_file() else None


def _create_sqlite_backup(db: Session, tag: str = "manual") -> str | None:
    """Snapshot local SQLite database into data/backups before destructive actions (keep latest 10)."""
    import sqlite3
    from datetime import datetime

    src = _sqlite_db_file(db)
    if not src:
        return None
    backup_dir = src.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    dst = backup_dir / f"snapshot_{ts}_{tag}.db"
    src_conn = sqlite3.connect(str(src))
    dst_conn = sqlite3.connect(str(dst))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    # Retain latest 10 snapshots
    snaps = sorted(backup_dir.glob("snapshot_*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in snaps[10:]:
        try:
            old.unlink()
        except OSError:
            pass
    return dst.name


@router.get("/backups")
def list_backups(
    _user: User = Depends(require_roles("super_admin", "ops_manager")),
    db: Session = Depends(get_db),
):
    from datetime import datetime

    src = _sqlite_db_file(db)
    if not src:
        return {"supported": False, "items": []}
    backup_dir = src.parent / "backups"
    if not backup_dir.exists():
        return {"supported": True, "items": []}
    snaps = sorted(backup_dir.glob("snapshot_*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    return {
        "supported": True,
        "items": [
            {
                "filename": p.name,
                "size_kb": round(p.stat().st_size / 1024, 1),
                "created_at": datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
            }
            for p in snaps
        ],
    }


@router.post("/backups/create")
def create_manual_backup(
    current_user: User = Depends(require_roles("super_admin", "ops_manager")),
    db: Session = Depends(get_db),
):
    name = _create_sqlite_backup(db, tag="manual")
    if not name:
        raise HTTPException(status_code=400, detail="当前数据库非本地 SQLite，请使用 PostgreSQL pg_dump 备份")
    write_audit_log(db, current_user, "create_backup", name, {"filename": name})
    return {"created": True, "filename": name}


@router.post("/backups/{filename}/restore")
def restore_backup(
    filename: str,
    current_user: User = Depends(require_roles("super_admin")),
    db: Session = Depends(get_db),
):
    import re
    import sqlite3

    if not re.fullmatch(r"snapshot_[0-9_a-zA-Z-]+\.db", filename):
        raise HTTPException(status_code=400, detail="非法备份文件名")
    src = _sqlite_db_file(db)
    if not src:
        raise HTTPException(status_code=400, detail="当前数据库非本地 SQLite")
    snap = src.parent / "backups" / filename
    if not snap.is_file():
        raise HTTPException(status_code=404, detail="备份文件不存在")

    # Take a safety snapshot before restoring
    _create_sqlite_backup(db, tag="before_restore")
    db.close()
    src_conn = sqlite3.connect(str(snap))
    dst_conn = sqlite3.connect(str(src))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    return {"restored": True, "filename": filename}


@router.delete("/batches/{batch_id}")
def delete_batch(
    batch_id: int,
    current_user: User = Depends(require_roles("super_admin", "ops_manager")),
    db: Session = Depends(get_db),
):
    from app.models.tables import CaseFeeDetail, DailyOperationalRecord, DrgCase
    from app.modules.drg_intelligence.models import (
        DrgIntelCase,
        DrgIntelCaseGrouping,
        DrgIntelClinicalProfile,
        DrgIntelSettlement,
    )

    batch = db.query(DataBatch).filter(DataBatch.id == batch_id).first()
    if not batch:
        raise HTTPException(status_code=404, detail="导入批次不存在")

    backup_name = _create_sqlite_backup(db, tag="before_del_batch")

    batch_code = batch.batch_code
    filename = batch.filename

    # Clean mirrored drg_intel rows created from this batch
    intel_case_ids = [
        r[0]
        for r in db.query(DrgIntelCase.id)
        .filter(DrgIntelCase.source_dataset == f"excel_drg_batch_{batch_id}")
        .all()
    ]
    if intel_case_ids:
        db.query(DrgIntelCaseGrouping).filter(DrgIntelCaseGrouping.case_id.in_(intel_case_ids)).delete(synchronize_session=False)
        db.query(DrgIntelSettlement).filter(DrgIntelSettlement.case_id.in_(intel_case_ids)).delete(synchronize_session=False)
        db.query(DrgIntelClinicalProfile).filter(DrgIntelClinicalProfile.case_id.in_(intel_case_ids)).delete(synchronize_session=False)
        db.query(DrgIntelCase).filter(DrgIntelCase.id.in_(intel_case_ids)).delete(synchronize_session=False)

    del_quality = db.query(DataQualityRecord).filter(DataQualityRecord.batch_id == batch_id).delete(synchronize_session=False)
    del_ops = db.query(DailyOperationalRecord).filter(DailyOperationalRecord.batch_id == batch_id).delete(synchronize_session=False)
    del_drg = db.query(DrgCase).filter(DrgCase.batch_id == batch_id).delete(synchronize_session=False)
    del_fee = db.query(CaseFeeDetail).filter(CaseFeeDetail.batch_id == batch_id).delete(synchronize_session=False)
    db.flush()
    db.delete(batch)
    db.commit()

    result = {
        "deleted": True,
        "batch_id": batch_id,
        "batch_code": batch_code,
        "filename": filename,
        "backup_snapshot": backup_name,
        "deleted_ops": del_ops,
        "deleted_drg": del_drg,
        "deleted_fee": del_fee,
        "deleted_quality": del_quality,
        "deleted_intel_cases": len(intel_case_ids),
    }
    write_audit_log(db, current_user, "delete_data_batch", f"batch:{batch_code}", result)
    return result


@router.post("/data/clear")
def clear_all_business_data(
    current_user: User = Depends(require_roles("super_admin")),
    db: Session = Depends(get_db),
):
    """Clear all imported/demo business tables while preserving user accounts, rules, and dictionaries."""
    from sqlalchemy import inspect as sa_inspect, text
    from app.models.tables import Department

    keep_tables = {
        "users",
        "hospitals",
        "departments",
        "department_alias_mappings",
        "fee_category_mappings",
        "indicator_definitions",
        "drg_intel_expense_categories",
        "drg_intel_indicator_dict",
        "drg_intel_analysis_rules",
        "hi3_compliance_rules",
        "hi3_drg_policy_versions",
        "audit_logs",
        "sqlite_sequence",
        "alembic_version",
    }
    bind = db.get_bind()
    backup_name = _create_sqlite_backup(db, tag="before_clear")
    table_names = sa_inspect(bind).get_table_names()
    cleared_tables = 0
    is_sqlite = bind.dialect.name == "sqlite"
    if is_sqlite:
        db.execute(text("PRAGMA foreign_keys=OFF"))
    try:
        for t in table_names:
            if t in keep_tables:
                continue
            if is_sqlite:
                db.execute(text(f'DELETE FROM "{t}"'))
            else:
                db.execute(text(f'TRUNCATE TABLE "{t}" RESTART IDENTITY CASCADE'))
            cleared_tables += 1
        removed_auto_depts = (
            db.query(Department)
            .filter(Department.code.like("AUTO_%"))
            .delete(synchronize_session=False)
        )
        db.commit()
    finally:
        if is_sqlite:
            db.execute(text("PRAGMA foreign_keys=ON"))

    result = {
        "cleared_tables": cleared_tables,
        "removed_auto_departments": removed_auto_depts,
        "backup_snapshot": backup_name,
    }
    write_audit_log(db, current_user, "clear_all_business_data", "data_center", result)
    return result


@router.get("/templates/{template_type}")
def download_template(
    template_type: str,
    _user: User = Depends(require_roles("super_admin", "dean", "ops_manager", "compliance_auditor")),
):
    if template_type not in ("ops", "drg", "fee"):
        raise HTTPException(status_code=400, detail="模板类型仅支持 ops / drg / fee")
    data, filename = generate_excel_template(template_type)
    encoded_name = quote(filename)
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded_name}"},
    )


@router.get("/qwen-status")
def qwen_router_status(
    _user: User = Depends(require_roles("super_admin", "ops_manager")),
):
    return get_qwen_status()


@router.post("/upload/inspect")
async def upload_inspect(
    import_type: str = Form("auto"),
    file: UploadFile = File(...),
    _user: User = Depends(require_roles("super_admin", "ops_manager")),
):
    if import_type not in ("auto", "ops", "drg", "fee"):
        raise HTTPException(status_code=400, detail="导入类型仅支持 auto / ops / drg / fee")
    content = await file.read()
    try:
        return smart_inspect_upload_file(content, file.filename or "upload.xlsx", requested_type=import_type)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"文件解析失败：{exc}")


@router.post("/upload/commit")
async def upload_commit(
    import_type: str = Form(...),
    column_mapping_json: str = Form(...),
    sheet_name: Optional[str] = Form(default=None),
    file: UploadFile = File(...),
    current_user: User = Depends(require_roles("super_admin", "ops_manager")),
    db: Session = Depends(get_db),
):
    if import_type not in ("ops", "drg", "fee"):
        raise HTTPException(status_code=400, detail="导入类型仅支持 ops / drg / fee")
    try:
        mapping = json.loads(column_mapping_json)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="列映射 JSON 格式无效")
    content = await file.read()
    result = commit_upload_file(
        db=db,
        content=content,
        filename=file.filename or "upload.xlsx",
        import_type=import_type,
        column_mapping=mapping,
        username=current_user.username,
        sheet_name=sheet_name,
    )
    write_audit_log(db, current_user, "upload_excel", f"batch:{result['batch_code']}", result)
    return result


@router.get("/mappings/departments")
def list_dept_aliases(
    _user: User = Depends(require_roles("super_admin", "dean", "ops_manager", "compliance_auditor")),
    db: Session = Depends(get_db),
):
    rows = db.query(DepartmentAliasMapping).order_by(DepartmentAliasMapping.id.asc()).all()
    return [
        {"id": r.id, "raw_name": r.raw_name, "standard_name": r.standard_name, "notes": r.notes, "is_active": r.is_active}
        for r in rows
    ]


@router.post("/mappings/departments")
def add_dept_alias(
    payload: AliasCreate,
    current_user: User = Depends(require_roles("super_admin", "ops_manager")),
    db: Session = Depends(get_db),
):
    if db.query(DepartmentAliasMapping).filter(DepartmentAliasMapping.raw_name == payload.raw_name.strip()).first():
        raise HTTPException(status_code=400, detail="该原始科室别名已存在")
    item = DepartmentAliasMapping(
        raw_name=payload.raw_name.strip(),
        standard_name=payload.standard_name.strip(),
        notes=payload.notes,
        is_active=True,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    write_audit_log(db, current_user, "add_dept_alias", f"alias:{item.raw_name}->{item.standard_name}")
    return {"id": item.id, "message": "科室别名映射已添加"}


@router.delete("/mappings/departments/{mapping_id}")
def delete_dept_alias(
    mapping_id: int,
    current_user: User = Depends(require_roles("super_admin", "ops_manager")),
    db: Session = Depends(get_db),
):
    item = db.get(DepartmentAliasMapping, mapping_id)
    if not item:
        raise HTTPException(status_code=404, detail="映射记录不存在")
    db.delete(item)
    db.commit()
    write_audit_log(db, current_user, "delete_dept_alias", f"alias_id:{mapping_id}")
    return {"message": "映射记录已删除"}


@router.get("/mappings/fee-categories")
def list_fee_mappings(
    _user: User = Depends(require_roles("super_admin", "dean", "ops_manager", "compliance_auditor")),
    db: Session = Depends(get_db),
):
    rows = db.query(FeeCategoryMapping).order_by(FeeCategoryMapping.id.asc()).all()
    return [
        {
            "id": r.id,
            "raw_subject": r.raw_subject,
            "standard_category": r.standard_category,
            "sub_category": r.sub_category,
            "is_tcm": r.is_tcm,
            "is_antibiotic": r.is_antibiotic,
            "notes": r.notes,
        }
        for r in rows
    ]


@router.post("/mappings/fee-categories")
def add_fee_mapping(
    payload: FeeMappingCreate,
    current_user: User = Depends(require_roles("super_admin", "ops_manager")),
    db: Session = Depends(get_db),
):
    if db.query(FeeCategoryMapping).filter(FeeCategoryMapping.raw_subject == payload.raw_subject.strip()).first():
        raise HTTPException(status_code=400, detail="该原始财务科目已存在")
    item = FeeCategoryMapping(
        raw_subject=payload.raw_subject.strip(),
        standard_category=payload.standard_category.strip(),
        sub_category=payload.sub_category.strip(),
        is_tcm=payload.is_tcm,
        is_antibiotic=payload.is_antibiotic,
        notes=payload.notes,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    write_audit_log(db, current_user, "add_fee_mapping", f"fee:{item.raw_subject}")
    return {"id": item.id, "message": "财务科目映射已添加"}


@router.delete("/mappings/fee-categories/{mapping_id}")
def delete_fee_mapping(
    mapping_id: int,
    current_user: User = Depends(require_roles("super_admin", "ops_manager")),
    db: Session = Depends(get_db),
):
    item = db.get(FeeCategoryMapping, mapping_id)
    if not item:
        raise HTTPException(status_code=404, detail="映射记录不存在")
    db.delete(item)
    db.commit()
    write_audit_log(db, current_user, "delete_fee_mapping", f"fee_mapping_id:{mapping_id}")
    return {"message": "映射记录已删除"}
