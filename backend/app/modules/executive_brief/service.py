"""Executive Brief Service (Stage C).

Consumes standardized AnalysisResult objects from analysis_core without recomputing metrics.
Separates:
- business_status (shared brief lifecycle: draft/active/updated/resolved/expired/dismissed)
- user_read_status (per-user read state: unread/viewed/acknowledged)
- converted_case_id (independent link to ImprovementCase)
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.modules.analysis_core.enums import ConfidenceLevel, DataQualityStatus
from app.modules.analysis_core.schemas import AnalysisResult, DepartmentScopeRef
from app.modules.analysis_core.service import generate_unified_analyses
from app.modules.executive_brief.schemas import (
    BriefBusinessStatus,
    BriefType,
    BriefUserReadStatus,
    ExecutiveBrief,
    ImportanceLevel,
    build_brief_dedup_key,
    compute_brief_rank_score,
    rank_executive_briefs,
    validate_business_transition,
    validate_user_read_transition,
)

# DEMO_ONLY in-memory stores (zero DB schema changes)
_BRIEF_BUSINESS_STORE: Dict[str, BriefBusinessStatus] = {}
_BRIEF_USER_READ_STORE: Dict[Tuple[int, str], BriefUserReadStatus] = {}
_BRIEF_CONVERSION_STORE: Dict[str, str] = {}


def reset_brief_status_store() -> None:
    _BRIEF_BUSINESS_STORE.clear()
    _BRIEF_USER_READ_STORE.clear()
    _BRIEF_CONVERSION_STORE.clear()


def _map_analysis_to_brief(analysis: AnalysisResult, user_id: int) -> ExecutiveBrief:
    type_map = {
        "revenue_mom_change": (BriefType.RISK_ALERT, ImportanceLevel.HIGH),
        "expense_structure_anomaly": (BriefType.COST_ANOMALY, ImportanceLevel.HIGH),
        "volume_revenue_divergence": (BriefType.OPPORTUNITY_HIGHLIGHT, ImportanceLevel.MEDIUM),
        "data_quality_anomaly": (BriefType.DATA_QUALITY_WARNING, ImportanceLevel.CRITICAL),
    }
    brief_type, base_imp = type_map.get(
        analysis.analysis_type,
        (BriefType.OPPORTUNITY_HIGHLIGHT, ImportanceLevel.MEDIUM),
    )
    if analysis.dimensions.get("triggered"):
        importance = ImportanceLevel.CRITICAL if base_imp == ImportanceLevel.HIGH else ImportanceLevel.HIGH
    else:
        importance = base_imp

    confidence = (
        ConfidenceLevel.MEDIUM
        if analysis.data_quality_status == DataQualityStatus.COMPLETE
        else ConfidenceLevel.LOW
    )

    brief_id = f"brief:{analysis.analysis_id}"
    biz_status = _BRIEF_BUSINESS_STORE.get(brief_id, BriefBusinessStatus.ACTIVE)
    read_status = _BRIEF_USER_READ_STORE.get((user_id, brief_id), BriefUserReadStatus.UNREAD)
    converted_case_id = _BRIEF_CONVERSION_STORE.get(brief_id)

    return ExecutiveBrief(
        brief_id=brief_id,
        source_analysis_id=analysis.analysis_id,
        brief_type=brief_type,
        title=analysis.title,
        summary=analysis.summary,
        importance=importance,
        confidence=confidence,
        business_status=biz_status,
        user_read_status=read_status,
        converted_case_id=converted_case_id,
        department_scope=DepartmentScopeRef(
            department_scope=analysis.department_scope,
            department_ids=analysis.department_ids,
            department_names=analysis.department_names,
        ),
        time_window=analysis.analysis_period,
        evidence_refs=analysis.evidence_refs,
        recommended_actions=["查看原始分析详情与证据链", "必要时发起经营改进追踪事项"],
        limitations=analysis.limitations,
        demo_only=True,
        created_at=analysis.generated_at or datetime.now(timezone.utc),
    )


def _check_brief_scope(brief_id: str, scoped_dept_id: Optional[int]) -> None:
    if scoped_dept_id is not None:
        if ":all_hospital:" in brief_id:
            raise HTTPException(status_code=403, detail="无权操作全院级经营速报")
        if ":dept_" in brief_id and f":dept_{scoped_dept_id}:" not in brief_id:
            raise HTTPException(status_code=403, detail="无权跨科室操作其他科室的经营速报")


def list_executive_briefs(
    db: Session,
    user_id: int,
    scoped_dept_id: Optional[int],
    month: Optional[str] = None,
    limit: int = 3,
    include_dismissed: bool = False,
) -> List[Dict]:
    analyses, _ = generate_unified_analyses(db=db, department_id=scoped_dept_id, month=month)
    deduped: Dict[str, ExecutiveBrief] = {}
    for ana in analyses:
        b = _map_analysis_to_brief(ana, user_id=user_id)
        if not include_dismissed and b.business_status in {
            BriefBusinessStatus.DISMISSED,
            BriefBusinessStatus.EXPIRED,
        }:
            continue
        key = build_brief_dedup_key(b.source_analysis_id, b.brief_type)
        deduped[key] = b

    ranked = rank_executive_briefs(list(deduped.values()))[: max(1, min(limit, 5))]
    output = []
    for b in ranked:
        score, explanation = compute_brief_rank_score(b)
        d = b.model_dump(mode="json")
        d["rank_score"] = score
        d["rank_explanation"] = explanation
        d["dedup_key"] = b.dedup_key
        output.append(d)
    return output


def transition_business_status(
    db: Session,
    brief_id: str,
    target_status: BriefBusinessStatus,
    user_id: int,
    scoped_dept_id: Optional[int],
) -> Dict:
    _check_brief_scope(brief_id, scoped_dept_id)
    all_briefs = list_executive_briefs(
        db=db, user_id=user_id, scoped_dept_id=scoped_dept_id, limit=5, include_dismissed=True
    )
    current_item = next((b for b in all_briefs if b["brief_id"] == brief_id), None)
    if current_item is None:
        raise HTTPException(status_code=404, detail=f"未找到经营速报: {brief_id}")

    current_status = BriefBusinessStatus(current_item["business_status"])
    if not validate_business_transition(current_status, target_status):
        raise HTTPException(
            status_code=400,
            detail=f"不允许的业务状态流转: {current_status.value} -> {target_status.value}",
        )

    _BRIEF_BUSINESS_STORE[brief_id] = target_status
    current_item["business_status"] = target_status.value
    return current_item


def update_user_read_status(
    db: Session,
    brief_id: str,
    target_read_status: BriefUserReadStatus,
    user_id: int,
    scoped_dept_id: Optional[int],
) -> Dict:
    _check_brief_scope(brief_id, scoped_dept_id)
    all_briefs = list_executive_briefs(
        db=db, user_id=user_id, scoped_dept_id=scoped_dept_id, limit=5, include_dismissed=True
    )
    current_item = next((b for b in all_briefs if b["brief_id"] == brief_id), None)
    if current_item is None:
        raise HTTPException(status_code=404, detail=f"未找到经营速报: {brief_id}")

    current_read = BriefUserReadStatus(current_item["user_read_status"])
    if not validate_user_read_transition(current_read, target_read_status):
        raise HTTPException(
            status_code=400,
            detail=f"不允许的阅读状态流转: {current_read.value} -> {target_read_status.value}",
        )

    _BRIEF_USER_READ_STORE[(user_id, brief_id)] = target_read_status
    current_item["user_read_status"] = target_read_status.value
    return current_item
