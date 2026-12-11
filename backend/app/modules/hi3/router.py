"""Unified FastAPI Router for Hospital Insight 3.0 (Stages 1–7)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.tables import User
from app.modules.hi3.clinical_service import (
    evaluate_order_execution_matches,
    review_alert,
    run_compliance_rule_engine,
)
from app.modules.hi3.drg_execution_service import (
    get_drg_execution_case_detail,
    get_drg_execution_overview,
    list_drg_execution_cases,
)
from app.modules.hi3.drg_version_service import (
    compute_version_diff,
    retry_parse_document,
    run_hospital_impact_analysis,
    upload_and_parse_document,
)
from app.modules.hi3.models import (
    Hi3AlertReview,
    Hi3ClinicalOrder,
    Hi3ComplianceAlert,
    Hi3ComplianceRule,
    Hi3DrgImpactRun,
    Hi3DrgParsedItem,
    Hi3DrgPolicyDocument,
    Hi3DrgPolicyVersion,
    Hi3DrgVersionDiff,
    Hi3OrderExecution,
    Hi3OrderExecutionMatch,
    Hi3RemediationTask,
    Hi3TraceIngestLog,
)
from app.modules.hi3.trace_ingest_service import (
    ingest_trace_policy_package,
    ingest_trace_version_diffs,
)

router = APIRouter(tags=["Hospital Insight 3.0"])


# =====================================================================
# Stage 1 & 2: Clinical Orders, Executions & Compliance Alerts
# =====================================================================

class OrderCreateIn(BaseModel):
    order_no: str
    case_code: str
    department_code: str = "DEPT-01"
    department_name: str = "呼吸内科"
    order_category: str = Field(..., pattern="^(drug|exam|lab|treatment|surgery)$")
    item_code: str
    item_name: str
    is_antibiotic: bool = False
    dosage: Optional[str] = None
    frequency: Optional[str] = None
    route: Optional[str] = None
    planned_qty: float = 1.0
    unit: str = "次"
    order_status: str = "active"
    ordered_by: str = "演示医生"
    ordered_at: Optional[datetime] = None
    scheduled_at: Optional[datetime] = None
    stopped_at: Optional[datetime] = None
    status_reason: Optional[str] = None


class ExecutionCreateIn(BaseModel):
    exec_no: str
    order_id: Optional[int] = None
    case_code: str
    department_code: str = "DEPT-01"
    exec_category: str = Field(..., pattern="^(drug|exam|lab|treatment|surgery)$")
    item_code: str
    item_name: str
    actual_dosage: Optional[str] = None
    actual_frequency: Optional[str] = None
    actual_route: Optional[str] = None
    actual_qty: float = 1.0
    executor_name: str = "演示护师"
    executed_at: Optional[datetime] = None
    emr_documented: bool = True
    billed_flag: bool = True
    billed_amount: float = 0.0


class AlertReviewIn(BaseModel):
    decision: str = Field(..., pattern="^(confirmed_issue|false_positive|resolved|reopen)$")
    comment: str = Field(..., min_length=2)


@router.get("/api/clinical-compliance/orders")
def list_clinical_orders(
    case_code: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    q = db.query(Hi3ClinicalOrder)
    if case_code:
        q = q.filter(Hi3ClinicalOrder.case_code == case_code)
    if category:
        q = q.filter(Hi3ClinicalOrder.order_category == category)
    if status:
        q = q.filter(Hi3ClinicalOrder.order_status == status)
    rows = q.order_by(Hi3ClinicalOrder.ordered_at.desc()).limit(200).all()
    matches = {m.order_id: m for m in db.query(Hi3OrderExecutionMatch).filter(Hi3OrderExecutionMatch.order_id.isnot(None)).all()}
    return {
        "demo_only": True,
        "total": len(rows),
        "items": [
            {
                "id": o.id,
                "order_no": o.order_no,
                "case_code": o.case_code,
                "department_name": o.department_name,
                "order_category": o.order_category,
                "item_code": o.item_code,
                "item_name": o.item_name,
                "dosage": o.dosage,
                "frequency": o.frequency,
                "route": o.route,
                "planned_qty": o.planned_qty,
                "unit": o.unit,
                "order_status": o.order_status,
                "status_reason": o.status_reason,
                "ordered_by": o.ordered_by,
                "ordered_at": o.ordered_at.isoformat() if o.ordered_at else None,
                "scheduled_at": o.scheduled_at.isoformat() if o.scheduled_at else None,
                "match_status": matches[o.id].match_status if o.id in matches else "pending",
                "match_reason": matches[o.id].reason if o.id in matches else "",
            }
            for o in rows
        ],
    }


@router.post("/api/clinical-compliance/orders")
def create_clinical_order(
    payload: OrderCreateIn,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    row = Hi3ClinicalOrder(
        **payload.model_dump(exclude={"ordered_at", "scheduled_at"}),
        ordered_at=payload.ordered_at or now,
        scheduled_at=payload.scheduled_at or now,
        demo_only=True,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"id": row.id, "order_no": row.order_no, "demo_only": True}


@router.post("/api/clinical-compliance/executions")
def create_order_execution(
    payload: ExecutionCreateIn,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    row = Hi3OrderExecution(
        **payload.model_dump(exclude={"executed_at"}),
        executed_at=payload.executed_at or now,
        demo_only=True,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"id": row.id, "exec_no": row.exec_no, "demo_only": True}


@router.post("/api/clinical-compliance/evaluate")
def trigger_compliance_evaluation(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    res = run_compliance_rule_engine(db)
    return {"demo_only": True, **res}


@router.get("/api/clinical-compliance/rules")
def list_compliance_rules(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    rows = db.query(Hi3ComplianceRule).order_by(Hi3ComplianceRule.rule_code.asc()).all()
    return {
        "total": len(rows),
        "items": [
            {
                "id": r.id,
                "rule_code": r.rule_code,
                "version": r.version,
                "rule_name": r.rule_name,
                "domain": r.domain,
                "alert_type": r.alert_type,
                "risk_level": r.risk_level,
                "is_active": r.is_active,
                "is_mandatory": r.is_mandatory,
                "clinical_pathway_formal": r.clinical_pathway_formal,
                "source_basis": r.source_basis,
            }
            for r in rows
        ],
    }


@router.get("/api/clinical-compliance/alerts")
def list_compliance_alerts(
    search: Optional[str] = None,
    alert_type: Optional[str] = None,
    risk_level: Optional[str] = None,
    review_status: Optional[str] = None,
    department_name: Optional[str] = None,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    q = db.query(Hi3ComplianceAlert)
    if alert_type:
        q = q.filter(Hi3ComplianceAlert.alert_type == alert_type)
    if risk_level:
        q = q.filter(Hi3ComplianceAlert.risk_level == risk_level)
    if review_status:
        q = q.filter(Hi3ComplianceAlert.review_status == review_status)
    if department_name:
        q = q.filter(Hi3ComplianceAlert.department_name == department_name)
    rows = q.order_by(Hi3ComplianceAlert.created_at.desc()).all()
    if search:
        kw = search.lower()
        rows = [r for r in rows if kw in r.title.lower() or kw in r.case_code.lower() or kw in r.basis_summary.lower()]

    reviews_by_alert: dict[int, list[dict[str, Any]]] = {}
    for rv in db.query(Hi3AlertReview).order_by(Hi3AlertReview.reviewed_at.desc()).all():
        reviews_by_alert.setdefault(rv.alert_id, []).append(
            {
                "reviewer": rv.reviewer,
                "decision": rv.decision,
                "comment": rv.comment,
                "reviewed_at": rv.reviewed_at.isoformat() if rv.reviewed_at else None,
            }
        )

    return {
        "demo_only": True,
        "total": len(rows),
        "summary": {
            "pending_review": sum(1 for r in rows if r.review_status == "pending_review"),
            "confirmed_issue": sum(1 for r in rows if r.review_status == "confirmed_issue"),
            "false_positive": sum(1 for r in rows if r.review_status == "false_positive"),
            "high_risk": sum(1 for r in rows if r.risk_level == "high"),
        },
        "items": [
            {
                "id": a.id,
                "alert_code": a.alert_code,
                "rule_code": a.rule_code,
                "rule_version": a.rule_version,
                "alert_type": a.alert_type,
                "risk_level": a.risk_level,
                "case_code": a.case_code,
                "department_name": a.department_name,
                "source_type": a.source_type,
                "source_record_id": a.source_record_id,
                "title": a.title,
                "basis_summary": a.basis_summary,
                "evidence": json.loads(a.evidence_json or "{}"),
                "review_status": a.review_status,
                "disclaimer": a.disclaimer,
                "reviews": reviews_by_alert.get(a.id, []),
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in rows
        ],
    }


@router.post("/api/clinical-compliance/alerts/{alert_id}/review")
def submit_alert_review(
    alert_id: int,
    payload: AlertReviewIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    try:
        updated = review_alert(db, alert_id, user.username, payload.decision, payload.comment)
        return {
            "id": updated.id,
            "alert_code": updated.alert_code,
            "review_status": updated.review_status,
            "disclaimer": updated.disclaimer,
        }
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# =====================================================================
# Stage 3: DRG Execution Quality Analysis
# =====================================================================

@router.get("/api/drg-execution/overview")
def drg_execution_overview(
    department_name: Optional[str] = None,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    return get_drg_execution_overview(db, department_name=department_name)


@router.get("/api/drg-execution/cases")
def drg_execution_cases(
    department_name: Optional[str] = None,
    only_abnormal: bool = False,
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    items = list_drg_execution_cases(db, department_name=department_name, only_abnormal=only_abnormal, limit=limit)
    return {"demo_only": True, "total": len(items), "items": items}


@router.get("/api/drg-execution/cases/{case_id}")
def drg_execution_case_detail(
    case_id: int,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    try:
        return get_drg_execution_case_detail(db, case_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# =====================================================================
# Stage 4: DRG Policy Version & Document Management Center
# =====================================================================

class PolicyVersionCreateIn(BaseModel):
    version_code: str
    version_name: str
    drg_generation: str = Field(..., pattern="^(2\\.0|3\\.0)$")
    issuing_authority: str
    source_channel: str = "官方文件导入"
    published_date: str
    effective_date: str
    region: str
    applicable_scope: str
    parent_version_id: Optional[int] = None
    is_rules_complete: bool = False


class VersionReviewIn(BaseModel):
    review_status: str = Field(..., pattern="^(draft|under_review|approved|superseded)$")
    is_rules_complete: Optional[bool] = None


@router.get("/api/drg-versions")
def list_drg_versions(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    versions = db.query(Hi3DrgPolicyVersion).order_by(Hi3DrgPolicyVersion.id.asc()).all()
    if not versions:
        v2 = Hi3DrgPolicyVersion(
            version_code="CHS-DRG-2.0",
            version_name="CHS-DRG 2.0 版本",
            drg_generation="2.0",
            issuing_authority="国家/统筹区医保局",
            source_channel="官方文件导入",
            published_date="2024-07-01",
            effective_date="2025-01-01",
            region="本统筹区",
            applicable_scope="二级及以上定点医疗机构",
            review_status="draft",
            is_rules_complete=False,
            demo_only=False,
        )
        v3 = Hi3DrgPolicyVersion(
            version_code="CHS-DRG-3.0",
            version_name="CHS-DRG 3.0 版本",
            drg_generation="3.0",
            issuing_authority="国家/统筹区医保局",
            source_channel="官方文件导入",
            published_date="2026-01-01",
            effective_date="2026-07-01",
            region="本统筹区",
            applicable_scope="二级及以上定点医疗机构",
            review_status="draft",
            is_rules_complete=False,
            demo_only=False,
        )
        db.add_all([v2, v3])
        db.flush()
        v3.parent_version_id = v2.id
        db.commit()
        versions = [v2, v3]
    docs = db.query(Hi3DrgPolicyDocument).order_by(Hi3DrgPolicyDocument.uploaded_at.desc()).all()
    docs_by_ver: dict[int, list[dict[str, Any]]] = {}
    for d in docs:
        docs_by_ver.setdefault(d.version_id, []).append(
            {
                "id": d.id,
                "filename": d.filename,
                "file_ext": d.file_ext,
                "file_hash": d.file_hash,
                "file_size_bytes": d.file_size_bytes,
                "is_supplement": d.is_supplement,
                "parse_status": d.parse_status,
                "parse_error": d.parse_error,
                "parsed_item_count": d.parsed_item_count,
                "retry_count": d.retry_count,
                "review_status": d.review_status,
                "uploaded_by": d.uploaded_by,
                "uploaded_at": d.uploaded_at.isoformat() if d.uploaded_at else None,
            }
        )
    return {
        "demo_only": True,
        "items": [
            {
                "id": v.id,
                "version_code": v.version_code,
                "version_name": v.version_name,
                "drg_generation": v.drg_generation,
                "issuing_authority": v.issuing_authority,
                "source_channel": v.source_channel,
                "published_date": v.published_date,
                "effective_date": v.effective_date,
                "region": v.region,
                "applicable_scope": v.applicable_scope,
                "review_status": v.review_status,
                "parent_version_id": v.parent_version_id,
                "is_rules_complete": v.is_rules_complete,
                "documents": docs_by_ver.get(v.id, []),
            }
            for v in versions
        ],
    }


@router.post("/api/drg-versions")
def create_drg_version(
    payload: PolicyVersionCreateIn,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    if db.query(Hi3DrgPolicyVersion).filter(Hi3DrgPolicyVersion.version_code == payload.version_code).first():
        raise HTTPException(status_code=409, detail="Version code already exists")
    ver = Hi3DrgPolicyVersion(**payload.model_dump(), review_status="draft", demo_only=True)
    db.add(ver)
    db.commit()
    db.refresh(ver)
    return {"id": ver.id, "version_code": ver.version_code, "review_status": ver.review_status}


@router.post("/api/drg-versions/{version_id}/review")
def review_drg_version(
    version_id: int,
    payload: VersionReviewIn,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    ver = db.query(Hi3DrgPolicyVersion).filter(Hi3DrgPolicyVersion.id == version_id).first()
    if not ver:
        raise HTTPException(status_code=404, detail="Version not found")
    ver.review_status = payload.review_status
    if payload.is_rules_complete is not None:
        ver.is_rules_complete = payload.is_rules_complete
    db.commit()
    return {"id": ver.id, "version_code": ver.version_code, "review_status": ver.review_status, "is_rules_complete": ver.is_rules_complete}


def _bg_parse_full_pdf(document_id: int) -> None:
    from app.core.database import SessionLocal
    from app.modules.hi3.drg_version_service import parse_document_bytes

    db = SessionLocal()
    try:
        doc = db.query(Hi3DrgPolicyDocument).filter(Hi3DrgPolicyDocument.id == document_id).first()
        if not doc or not doc.stored_path:
            return
        from pathlib import Path
        import json

        content = Path(doc.stored_path).read_bytes()
        parsed = parse_document_bytes(doc.file_ext, content, parse_all_pages=True)
        db.query(Hi3DrgParsedItem).filter(Hi3DrgParsedItem.document_id == doc.id).delete(synchronize_session=False)
        for item in parsed:
            db.add(
                Hi3DrgParsedItem(
                    version_id=doc.version_id,
                    document_id=doc.id,
                    entity_category=item["entity_category"],
                    item_code=item["item_code"],
                    item_name=item["item_name"],
                    applicable_scope=item["applicable_scope"],
                    attributes_json=json.dumps(item["attributes"], ensure_ascii=False),
                    source_page=item["source_page"],
                    source_section=item["source_section"],
                    source_table_ref=item["source_table_ref"],
                    evidence_text=item["evidence_text"],
                )
            )
        doc.parse_status = "parsed"
        doc.parse_error = None
        doc.parsed_item_count = len(parsed)
        db.commit()
    except Exception as exc:
        db.rollback()
        doc = db.query(Hi3DrgPolicyDocument).filter(Hi3DrgPolicyDocument.id == document_id).first()
        if doc:
            doc.parse_status = "failed"
            doc.parse_error = f"后台全量解析失败: {exc}"
            db.commit()
    finally:
        db.close()


@router.post("/api/drg-versions/{version_id}/documents")
async def upload_drg_document(
    version_id: int,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    is_supplement: bool = Form(False),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    content = await file.read()
    fname = file.filename or "upload.csv"
    try:
        res = upload_and_parse_document(
            db,
            version_id=version_id,
            filename=fname,
            content=content,
            uploaded_by=user.username,
            is_supplement=is_supplement,
        )
        # For large PDFs (> 4 MB), schedule background full-document parse so no pages are truncated
        if fname.lower().endswith(".pdf") and len(content) > 4 * 1024 * 1024 and not res.get("duplicate_detected"):
            background_tasks.add_task(_bg_parse_full_pdf, res["document_id"])
            res["background_full_parse_scheduled"] = True
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/drg-versions/documents/{document_id}/retry")
def retry_drg_document_parse(
    document_id: int,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    try:
        doc = retry_parse_document(db, document_id)
        return {
            "document_id": doc.id,
            "parse_status": doc.parse_status,
            "parse_error": doc.parse_error,
            "parsed_item_count": doc.parsed_item_count,
            "retry_count": doc.retry_count,
        }
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/api/drg-versions/documents/{document_id}/review")
def review_drg_document(
    document_id: int,
    review_status: str = Query(..., pattern="^(pending_review|approved|rejected)$"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    doc = db.query(Hi3DrgPolicyDocument).filter(Hi3DrgPolicyDocument.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    doc.review_status = review_status
    doc.reviewed_by = user.username
    db.commit()
    return {"document_id": doc.id, "review_status": doc.review_status, "reviewed_by": doc.reviewed_by}


@router.delete("/api/drg-versions/documents/{document_id}")
def delete_drg_document(
    document_id: int,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    from pathlib import Path

    doc = db.query(Hi3DrgPolicyDocument).filter(Hi3DrgPolicyDocument.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="DRG 文件不存在")
    filename = doc.filename
    stored_path = doc.stored_path
    removed_items = (
        db.query(Hi3DrgParsedItem)
        .filter(Hi3DrgParsedItem.document_id == document_id)
        .delete(synchronize_session=False)
    )
    db.delete(doc)
    db.commit()
    if stored_path:
        try:
            p = Path(stored_path)
            if p.is_file():
                p.unlink()
        except OSError:
            pass
    return {
        "deleted": True,
        "document_id": document_id,
        "filename": filename,
        "removed_items": removed_items,
    }


# =====================================================================
# Stage 5: Structured DRG 2.0 / 3.0 Diffs
# =====================================================================

@router.post("/api/drg-diff/compare")
def compare_drg_versions(
    source_version_id: int = Query(...),
    target_version_id: int = Query(...),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    try:
        return compute_version_diff(db, source_version_id, target_version_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/api/drg-diff/items")
def list_drg_diffs(
    source_version_id: Optional[int] = None,
    target_version_id: Optional[int] = None,
    entity_category: Optional[str] = None,
    diff_type: Optional[str] = None,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    q = db.query(Hi3DrgVersionDiff)
    if source_version_id:
        q = q.filter(Hi3DrgVersionDiff.source_version_id == source_version_id)
    if target_version_id:
        q = q.filter(Hi3DrgVersionDiff.target_version_id == target_version_id)
    if entity_category:
        q = q.filter(Hi3DrgVersionDiff.entity_category == entity_category)
    if diff_type:
        q = q.filter(Hi3DrgVersionDiff.diff_type == diff_type)
    rows = q.order_by(Hi3DrgVersionDiff.id.asc()).all()
    return {
        "total": len(rows),
        "items": [
            {
                "id": d.id,
                "entity_category": d.entity_category,
                "item_code": d.item_code,
                "item_name": d.item_name,
                "diff_type": d.diff_type,
                "change_summary": d.change_summary,
                "before": json.loads(d.before_json or "{}"),
                "after": json.loads(d.after_json or "{}"),
                "source_evidence": json.loads(d.source_evidence_json or "{}"),
                "target_evidence": json.loads(d.target_evidence_json or "{}"),
            }
            for d in rows
        ],
    }


# =====================================================================
# Stage 6: Hospital Impact Analysis & Unified Remediation Loop
# =====================================================================

@router.post("/api/drg-impact/run")
def trigger_hospital_impact_run(
    source_version_id: int = Query(...),
    target_version_id: int = Query(...),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    try:
        run = run_hospital_impact_analysis(db, source_version_id, target_version_id)
        return {
            "id": run.id,
            "run_code": run.run_code,
            "result_type": run.result_type,
            "regrouping_allowed": run.regrouping_allowed,
            "blocker_reasons": json.loads(run.blocker_reasons_json or "[]"),
            "summary": json.loads(run.summary_json or "{}"),
            "details": json.loads(run.details_json or "{}"),
        }
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/api/drg-impact/runs")
def list_hospital_impact_runs(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    runs = db.query(Hi3DrgImpactRun).order_by(Hi3DrgImpactRun.id.desc()).limit(20).all()
    return {
        "demo_only": True,
        "items": [
            {
                "id": r.id,
                "run_code": r.run_code,
                "source_version_id": r.source_version_id,
                "target_version_id": r.target_version_id,
                "result_type": r.result_type,
                "regrouping_allowed": r.regrouping_allowed,
                "blocker_reasons": json.loads(r.blocker_reasons_json or "[]"),
                "summary": json.loads(r.summary_json or "{}"),
                "details": json.loads(r.details_json or "{}"),
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in runs
        ],
    }


class RemediationCreateIn(BaseModel):
    source_type: str = Field(..., pattern="^(compliance_alert|drg_diff|drg_execution)$")
    source_ref_id: str
    title: str
    department_name: str
    owner_name: str
    requirement: str
    due_date: str
    before_metrics: dict[str, Any] = {}


class RemediationUpdateIn(BaseModel):
    evidence_note: Optional[str] = None
    review_conclusion: Optional[str] = None
    after_metrics: Optional[dict[str, Any]] = None
    verification_status: Optional[str] = Field(None, pattern="^(pending|in_progress|verified_effective|verified_ineffective|closed)$")


@router.get("/api/remediation/tasks")
def list_remediation_tasks(
    source_type: Optional[str] = None,
    verification_status: Optional[str] = None,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    q = db.query(Hi3RemediationTask)
    if source_type:
        q = q.filter(Hi3RemediationTask.source_type == source_type)
    if verification_status:
        q = q.filter(Hi3RemediationTask.verification_status == verification_status)
    rows = q.order_by(Hi3RemediationTask.id.desc()).all()
    return {
        "demo_only": True,
        "total": len(rows),
        "items": [
            {
                "id": t.id,
                "task_code": t.task_code,
                "source_type": t.source_type,
                "source_ref_id": t.source_ref_id,
                "title": t.title,
                "department_name": t.department_name,
                "owner_name": t.owner_name,
                "requirement": t.requirement,
                "due_date": t.due_date,
                "evidence_note": t.evidence_note,
                "review_conclusion": t.review_conclusion,
                "before_metrics": json.loads(t.before_metrics_json or "{}"),
                "after_metrics": json.loads(t.after_metrics_json or "{}"),
                "verification_status": t.verification_status,
            }
            for t in rows
        ],
    }


@router.post("/api/remediation/tasks")
def create_remediation_task(
    payload: RemediationCreateIn,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    code = f"REM-{int(datetime.now(timezone.utc).timestamp())}"
    row = Hi3RemediationTask(
        task_code=code,
        source_type=payload.source_type,
        source_ref_id=payload.source_ref_id,
        title=payload.title,
        department_name=payload.department_name,
        owner_name=payload.owner_name,
        requirement=payload.requirement,
        due_date=payload.due_date,
        before_metrics_json=json.dumps(payload.before_metrics, ensure_ascii=False),
        verification_status="pending",
        demo_only=True,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"id": row.id, "task_code": row.task_code, "verification_status": row.verification_status}


@router.patch("/api/remediation/tasks/{task_id}")
def update_remediation_task(
    task_id: int,
    payload: RemediationUpdateIn,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    row = db.query(Hi3RemediationTask).filter(Hi3RemediationTask.id == task_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Remediation task not found")
    if payload.evidence_note is not None:
        row.evidence_note = payload.evidence_note
    if payload.review_conclusion is not None:
        row.review_conclusion = payload.review_conclusion
    if payload.after_metrics is not None:
        row.after_metrics_json = json.dumps(payload.after_metrics, ensure_ascii=False)
    if payload.verification_status is not None:
        row.verification_status = payload.verification_status
    row.updated_at = datetime.now(timezone.utc)
    db.commit()
    return {"id": row.id, "task_code": row.task_code, "verification_status": row.verification_status}


# =====================================================================
# Stage 7: Trace Structured Ingestion API Contract (HI-side only)
# =====================================================================

@router.post("/api/trace-ingest/v1/policy-packages")
def trace_ingest_policy_package(
    payload: dict[str, Any],
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    try:
        return ingest_trace_policy_package(db, payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/api/trace-ingest/v1/version-diffs")
def trace_ingest_version_diffs(
    payload: dict[str, Any],
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    try:
        return ingest_trace_version_diffs(db, payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/api/trace-ingest/v1/logs")
def list_trace_ingest_logs(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    rows = db.query(Hi3TraceIngestLog).order_by(Hi3TraceIngestLog.id.desc()).limit(50).all()
    return {
        "total": len(rows),
        "items": [
            {
                "id": r.id,
                "idempotency_key": r.idempotency_key,
                "contract_version": r.contract_version,
                "ingest_type": r.ingest_type,
                "status": r.status,
                "target_version_code": r.target_version_code,
                "records_ingested": r.records_ingested,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
    }
