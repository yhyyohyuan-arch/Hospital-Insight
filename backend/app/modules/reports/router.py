"""Module 12: Traceable Hospital Management Report Center API (HI 2.0, DEMO_ONLY).

Activates existing `report_records` table without altering schema.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, resolve_department_scope
from app.models.tables import User
from app.modules.analysis_core.service import build_cockpit_summary
from app.modules.hi2_models import Hi2ReportRecord

router = APIRouter(prefix="/api/v1/reports", tags=["医院经营分析报告中心"])


class GenerateReportRequest(BaseModel):
    report_type: str = Field(default="monthly", pattern="^(monthly|quarterly|annual|department|drg|improvement)$")
    month: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}$")
    department_id: Optional[int] = None


@router.get("")
def list_reports(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = db.query(Hi2ReportRecord).order_by(Hi2ReportRecord.id.desc()).limit(20).all()
    items = []
    for r in rows:
        meta = json.loads(r.summary_json or "{}")
        items.append(
            {
                "id": r.id,
                "title": r.title,
                "report_type": r.report_type,
                "period_label": r.period_label,
                "created_by": r.created_by,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "meta": meta,
            }
        )
    return {"demo_only": True, "count": len(items), "items": items}


@router.post("/generate")
def generate_report(
    payload: GenerateReportRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scoped_dept_id = resolve_department_scope(current_user, payload.department_id)
    cockpit = build_cockpit_summary(db=db, department_id=scoped_dept_id, month=payload.month)
    period = cockpit.get("period") or "unknown"
    scope_label = "全院" if scoped_dept_id is None else (cockpit["department_names"][0] if cockpit["department_names"] else f"科室{scoped_dept_id}")
    title = f"{period} {scope_label}经营分析报告（{payload.report_type} · DEMO_ONLY）"

    kpi_lines = [
        f"- **{k['metric_name']}** (`{k['metric_id']}`): {k['value']} {k['unit']}（口径: {k.get('comparison_basis')}）"
        for k in cockpit.get("kpis", [])
    ]
    finding_lines = [
        f"- [{f['analysis_id']}] {f['title']}：{f['summary']}"
        for f in cockpit.get("key_findings", [])
    ]
    markdown_body = "\n".join(
        [
            f"# {title}",
            "",
            f"> 生成时间：{datetime.now(timezone.utc).isoformat()} | 生成人：{current_user.username} | 范围：{scope_label} | 声明：DEMO_ONLY",
            "",
            "## 一、核心经营指标",
            *kpi_lines,
            "",
            "## 二、关键经营发现与溯源 ID",
            *finding_lines,
            "",
            "## 三、DRG 经营摘要",
            f"- 病例数：{cockpit['drg_summary']['case_count']} | 累计盈亏：¥{cockpit['drg_summary']['total_profit_loss']}",
        ]
    )

    summary_payload = {
        "demo_only": True,
        "department_id": scoped_dept_id,
        "scope_label": scope_label,
        "source_analysis_ids": [f["analysis_id"] for f in cockpit.get("key_findings", [])],
        "markdown": markdown_body,
    }
    rec = Hi2ReportRecord(
        title=title,
        report_type=payload.report_type,
        period_label=period,
        department_id=scoped_dept_id,
        summary_json=json.dumps(summary_payload, ensure_ascii=False),
        created_by=current_user.username,
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return {
        "demo_only": True,
        "id": rec.id,
        "title": rec.title,
        "period_label": rec.period_label,
        "markdown": markdown_body,
        "source_analysis_ids": summary_payload["source_analysis_ids"],
    }


@router.get("/{report_id}")
def get_report_detail(
    report_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rec = db.query(Hi2ReportRecord).filter(Hi2ReportRecord.id == report_id).first()
    if rec is None:
        raise HTTPException(status_code=404, detail="未找到报告")
    meta = json.loads(rec.summary_json or "{}")
    if current_user.role == "dept_director" and meta.get("department_id") != current_user.department_id:
        raise HTTPException(status_code=403, detail="无权查看其他科室或全院报告")
    return {
        "demo_only": True,
        "id": rec.id,
        "title": rec.title,
        "report_type": rec.report_type,
        "period_label": rec.period_label,
        "markdown": meta.get("markdown", ""),
        "source_analysis_ids": meta.get("source_analysis_ids", []),
    }
