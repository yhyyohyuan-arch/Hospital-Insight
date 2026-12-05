"""Stage 7: Trace Structured Ingestion API Contract (HI-side only).

Strictly independent of the Trace repository/runtime.
Provides versioned, validated, idempotent ingestion endpoints for:
- Structured policy packages (rules, version metadata, source files, evidence, page/section)
- Structured version diffs
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from app.modules.hi3.models import (
    Hi3DrgParsedItem,
    Hi3DrgPolicyVersion,
    Hi3DrgVersionDiff,
    Hi3TraceIngestLog,
)

SUPPORTED_CONTRACT_VERSIONS = {"1.0"}


def ingest_trace_policy_package(db: Session, payload: dict[str, Any]) -> dict[str, Any]:
    """Idempotently ingest a structured DRG policy package from Trace."""
    contract_version = str(payload.get("contract_version") or "1.0")
    if contract_version not in SUPPORTED_CONTRACT_VERSIONS:
        raise ValueError(f"Unsupported contract_version: {contract_version}")

    idempotency_key = str(payload.get("idempotency_key") or "").strip()
    if not idempotency_key:
        raise ValueError("idempotency_key is required")

    existing = db.query(Hi3TraceIngestLog).filter(Hi3TraceIngestLog.idempotency_key == idempotency_key).first()
    if existing:
        cached = json.loads(existing.response_json or "{}")
        cached["duplicate"] = True
        return cached

    version_meta = payload.get("version") or {}
    version_code = str(version_meta.get("version_code") or "").strip()
    version_name = str(version_meta.get("version_name") or "").strip()
    if not version_code or not version_name:
        raise ValueError("version.version_code and version.version_name are required")

    ver = db.query(Hi3DrgPolicyVersion).filter(Hi3DrgPolicyVersion.version_code == version_code).first()
    if not ver:
        ver = Hi3DrgPolicyVersion(
            version_code=version_code,
            version_name=version_name,
            drg_generation=str(version_meta.get("drg_generation") or "3.0"),
            issuing_authority=str(version_meta.get("issuing_authority") or "外部政策解析(Trace预留)"),
            source_channel=str(version_meta.get("source_channel") or "trace_ingest_v1"),
            published_date=str(version_meta.get("published_date") or "2026-01-01"),
            effective_date=str(version_meta.get("effective_date") or "2026-06-01"),
            region=str(version_meta.get("region") or "全国/待确认"),
            applicable_scope=str(version_meta.get("applicable_scope") or "全院"),
            review_status="under_review",  # Always requires manual review
            is_rules_complete=bool(version_meta.get("is_rules_complete", False)),
            demo_only=True,
        )
        db.add(ver)
        db.flush()

    items = payload.get("items") or []
    ingested = 0
    for item in items:
        code = str(item.get("item_code") or "").strip()
        name = str(item.get("item_name") or "").strip()
        if not code or not name:
            continue
        db.add(
            Hi3DrgParsedItem(
                version_id=ver.id,
                document_id=None,
                entity_category=str(item.get("entity_category") or "grouping_rule"),
                item_code=code,
                item_name=name,
                applicable_scope=str(item.get("applicable_scope") or "全院通用"),
                attributes_json=json.dumps(item.get("attributes") or {}, ensure_ascii=False),
                source_page=str(item.get("source_page") or ""),
                source_section=str(item.get("source_section") or ""),
                source_table_ref=str(item.get("source_table_ref") or ""),
                evidence_text=str(item.get("evidence_text") or ""),
            )
        )
        ingested += 1

    resp = {
        "status": "accepted",
        "duplicate": False,
        "contract_version": contract_version,
        "idempotency_key": idempotency_key,
        "version_id": ver.id,
        "version_code": ver.version_code,
        "records_ingested": ingested,
        "review_status": ver.review_status,
    }
    db.add(
        Hi3TraceIngestLog(
            idempotency_key=idempotency_key,
            contract_version=contract_version,
            ingest_type="policy_package",
            status="accepted",
            target_version_code=ver.version_code,
            records_ingested=ingested,
            response_json=json.dumps(resp, ensure_ascii=False),
        )
    )
    db.commit()
    return resp


def ingest_trace_version_diffs(db: Session, payload: dict[str, Any]) -> dict[str, Any]:
    """Idempotently ingest structured version diffs produced by Trace."""
    contract_version = str(payload.get("contract_version") or "1.0")
    if contract_version not in SUPPORTED_CONTRACT_VERSIONS:
        raise ValueError(f"Unsupported contract_version: {contract_version}")

    idempotency_key = str(payload.get("idempotency_key") or "").strip()
    if not idempotency_key:
        raise ValueError("idempotency_key is required")

    existing = db.query(Hi3TraceIngestLog).filter(Hi3TraceIngestLog.idempotency_key == idempotency_key).first()
    if existing:
        cached = json.loads(existing.response_json or "{}")
        cached["duplicate"] = True
        return cached

    src_code = str(payload.get("source_version_code") or "").strip()
    tgt_code = str(payload.get("target_version_code") or "").strip()
    src_ver = db.query(Hi3DrgPolicyVersion).filter(Hi3DrgPolicyVersion.version_code == src_code).first()
    tgt_ver = db.query(Hi3DrgPolicyVersion).filter(Hi3DrgPolicyVersion.version_code == tgt_code).first()
    if not src_ver or not tgt_ver:
        raise ValueError("Both source_version_code and target_version_code must exist before ingesting diffs")

    diffs = payload.get("diffs") or []
    ingested = 0
    for d in diffs:
        code = str(d.get("item_code") or "").strip()
        name = str(d.get("item_name") or "").strip()
        if not code or not name:
            continue
        db.add(
            Hi3DrgVersionDiff(
                source_version_id=src_ver.id,
                target_version_id=tgt_ver.id,
                entity_category=str(d.get("entity_category") or "grouping_rule"),
                item_code=code,
                item_name=name,
                diff_type=str(d.get("diff_type") or "pending_confirmation"),
                before_json=json.dumps(d.get("before") or {}, ensure_ascii=False),
                after_json=json.dumps(d.get("after") or {}, ensure_ascii=False),
                change_summary=str(d.get("change_summary") or "Trace 结构化差异导入"),
                source_evidence_json=json.dumps(d.get("source_evidence") or {}, ensure_ascii=False),
                target_evidence_json=json.dumps(d.get("target_evidence") or {}, ensure_ascii=False),
            )
        )
        ingested += 1

    resp = {
        "status": "accepted",
        "duplicate": False,
        "contract_version": contract_version,
        "idempotency_key": idempotency_key,
        "source_version_code": src_code,
        "target_version_code": tgt_code,
        "records_ingested": ingested,
    }
    db.add(
        Hi3TraceIngestLog(
            idempotency_key=idempotency_key,
            contract_version=contract_version,
            ingest_type="version_diff",
            status="accepted",
            target_version_code=tgt_code,
            records_ingested=ingested,
            response_json=json.dumps(resp, ensure_ascii=False),
        )
    )
    db.commit()
    return resp
