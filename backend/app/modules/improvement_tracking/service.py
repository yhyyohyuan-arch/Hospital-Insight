"""Improvement Tracking & Effect Evaluation Service (Stage F + HI 2.0 SQLite Persistence).

Persists ImprovementCase, ImprovementBaseline, and ImprovementObservation durably in SQLite
(`hi2_improvement_*` tables) with strict server-side department isolation and Stage A non-causal evaluation.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.modules.analysis_core.enums import ConfidenceLevel, DataQualityStatus, DepartmentScopeType
from app.modules.analysis_core.schemas import DepartmentScopeRef
from app.modules.hi2_models import (
    Hi2ImprovementBaselineRow,
    Hi2ImprovementCaseRow,
    Hi2ImprovementObservationRow,
)
from app.modules.improvement_tracking.schemas import (
    ImprovementBaseline,
    ImprovementCase,
    ImprovementCaseStatus,
    ImprovementDirection,
    ImprovementEffectStatus,
    ImprovementObservation,
    evaluate_improvement_observation,
)


def _row_to_case(r: Hi2ImprovementCaseRow) -> ImprovementCase:
    scope = (
        DepartmentScopeRef(
            department_scope=DepartmentScopeType.SINGLE_DEPARTMENT,
            department_ids=[r.department_id],
            department_names=[r.department_name or f"科室{r.department_id}"],
        )
        if r.department_id is not None
        else DepartmentScopeRef(
            department_scope=DepartmentScopeType.ALL_HOSPITAL,
            department_ids=[],
            department_names=[],
        )
    )
    return ImprovementCase(
        case_id=r.case_id,
        title=r.title,
        source_analysis_id=r.source_analysis_id,
        source_brief_id=r.source_brief_id,
        target_metric_id=r.target_metric_id,
        improvement_direction=ImprovementDirection(r.improvement_direction),
        department_scope=scope,
        owner_role=r.owner_role,
        status=ImprovementCaseStatus(r.status),
        created_at=r.created_at,
        demo_only=r.demo_only,
    )


def _row_to_baseline(r: Hi2ImprovementBaselineRow) -> ImprovementBaseline:
    return ImprovementBaseline(
        baseline_id=r.baseline_id,
        case_id=r.case_id,
        metric_id=r.metric_id,
        unit=r.unit,
        window_label=r.window_label,
        baseline_value=Decimal(r.baseline_value),
        sample_size=r.sample_size,
        data_quality=DataQualityStatus(r.data_quality),
        captured_at=r.captured_at,
    )


def _row_to_obs(r: Hi2ImprovementObservationRow) -> ImprovementObservation:
    return ImprovementObservation(
        observation_id=r.observation_id,
        case_id=r.case_id,
        baseline_id=r.baseline_id,
        metric_id=r.metric_id,
        unit=r.unit,
        window_label=r.window_label,
        observed_value=Decimal(r.observed_value),
        sample_size=r.sample_size,
        delta_value=Decimal(r.delta_value) if r.delta_value is not None else None,
        delta_ratio=Decimal(r.delta_ratio) if r.delta_ratio is not None else None,
        effect_status=ImprovementEffectStatus(r.effect_status),
        confidence=ConfidenceLevel(r.confidence),
        data_quality=DataQualityStatus(r.data_quality),
        non_causal_note=r.non_causal_note,
        limitations=json.loads(r.limitations_json or "[]"),
        observed_at=r.observed_at,
    )


def _check_case_access(row: Hi2ImprovementCaseRow, scoped_dept_id: Optional[int]) -> None:
    if scoped_dept_id is None:
        return
    if row.department_id != scoped_dept_id:
        raise HTTPException(status_code=403, detail="无权访问其他科室或全院级的改进追踪事项")


def list_improvement_cases(db: Session, scoped_dept_id: Optional[int]) -> List[Dict[str, Any]]:
    q = db.query(Hi2ImprovementCaseRow).order_by(Hi2ImprovementCaseRow.created_at.desc())
    if scoped_dept_id is not None:
        q = q.filter(Hi2ImprovementCaseRow.department_id == scoped_dept_id)
    rows = q.all()

    result = []
    for r in rows:
        base_row = db.query(Hi2ImprovementBaselineRow).filter(Hi2ImprovementBaselineRow.case_id == r.case_id).first()
        obs_rows = (
            db.query(Hi2ImprovementObservationRow)
            .filter(Hi2ImprovementObservationRow.case_id == r.case_id)
            .order_by(Hi2ImprovementObservationRow.observed_at.asc())
            .all()
        )
        result.append(
            {
                "case": _row_to_case(r).model_dump(mode="json"),
                "baseline": _row_to_baseline(base_row).model_dump(mode="json") if base_row else None,
                "observation_count": len(obs_rows),
                "latest_effect_status": obs_rows[-1].effect_status if obs_rows else None,
            }
        )
    return result


def get_improvement_case_detail(db: Session, case_id: str, scoped_dept_id: Optional[int]) -> Dict[str, Any]:
    row = db.query(Hi2ImprovementCaseRow).filter(Hi2ImprovementCaseRow.case_id == case_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail=f"未找到改进事项: {case_id}")
    _check_case_access(row, scoped_dept_id)
    base_row = db.query(Hi2ImprovementBaselineRow).filter(Hi2ImprovementBaselineRow.case_id == case_id).first()
    obs_rows = (
        db.query(Hi2ImprovementObservationRow)
        .filter(Hi2ImprovementObservationRow.case_id == case_id)
        .order_by(Hi2ImprovementObservationRow.observed_at.asc())
        .all()
    )
    return {
        "demo_only": True,
        "storage_mode": "sqlite_persistent_hi2",
        "case": _row_to_case(row).model_dump(mode="json"),
        "baseline": _row_to_baseline(base_row).model_dump(mode="json") if base_row else None,
        "observations": [_row_to_obs(o).model_dump(mode="json") for o in obs_rows],
    }


def create_improvement_case(
    db: Session,
    *,
    title: str,
    source_analysis_id: str,
    source_brief_id: Optional[str],
    target_metric_id: str,
    improvement_direction: ImprovementDirection,
    department_id: Optional[int],
    department_name: Optional[str],
    owner_role: str,
    baseline_window: str,
    baseline_value: Decimal,
    baseline_unit: str,
    baseline_sample_size: int,
) -> Dict[str, Any]:
    now = datetime.now(timezone.utc)
    cid = f"imp-{uuid.uuid4().hex[:8]}"
    case_row = Hi2ImprovementCaseRow(
        case_id=cid,
        title=title,
        source_analysis_id=source_analysis_id,
        source_brief_id=source_brief_id,
        target_metric_id=target_metric_id,
        improvement_direction=improvement_direction.value,
        department_scope="single_department" if department_id is not None else "all_hospital",
        department_id=department_id,
        department_name=department_name or (f"科室{department_id}" if department_id is not None else None),
        owner_role=owner_role,
        status=ImprovementCaseStatus.OBSERVING.value,
        demo_only=True,
        created_at=now,
    )
    base_row = Hi2ImprovementBaselineRow(
        baseline_id=f"base-{cid}",
        case_id=cid,
        metric_id=target_metric_id,
        unit=baseline_unit,
        window_label=baseline_window,
        baseline_value=str(baseline_value),
        sample_size=baseline_sample_size,
        data_quality=DataQualityStatus.COMPLETE.value,
        captured_at=now,
    )
    db.add(case_row)
    db.add(base_row)
    db.commit()
    return get_improvement_case_detail(db, cid, scoped_dept_id=department_id)


def add_improvement_observation(
    db: Session,
    *,
    case_id: str,
    scoped_dept_id: Optional[int],
    window_label: str,
    observed_value: Decimal,
    observed_unit: str,
    sample_size: int,
) -> Dict[str, Any]:
    row = db.query(Hi2ImprovementCaseRow).filter(Hi2ImprovementCaseRow.case_id == case_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail=f"未找到改进事项: {case_id}")
    _check_case_access(row, scoped_dept_id)
    base_row = db.query(Hi2ImprovementBaselineRow).filter(Hi2ImprovementBaselineRow.case_id == case_id).first()
    if base_row is None:
        raise HTTPException(status_code=404, detail=f"未找到改进基线: {case_id}")

    obs = evaluate_improvement_observation(
        observation_id=f"obs-{uuid.uuid4().hex[:8]}",
        case=_row_to_case(row),
        baseline=_row_to_baseline(base_row),
        window_label=window_label,
        observed_value=observed_value,
        observed_unit=observed_unit,
        sample_size=sample_size,
        observed_at=datetime.now(timezone.utc),
    )
    obs_row = Hi2ImprovementObservationRow(
        observation_id=obs.observation_id,
        case_id=obs.case_id,
        baseline_id=obs.baseline_id,
        metric_id=obs.metric_id,
        unit=obs.unit,
        window_label=obs.window_label,
        observed_value=str(obs.observed_value),
        sample_size=obs.sample_size,
        delta_value=str(obs.delta_value) if obs.delta_value is not None else None,
        delta_ratio=str(obs.delta_ratio) if obs.delta_ratio is not None else None,
        effect_status=obs.effect_status.value,
        confidence=obs.confidence.value,
        data_quality=obs.data_quality.value,
        non_causal_note=obs.non_causal_note,
        limitations_json=json.dumps(obs.limitations, ensure_ascii=False),
        observed_at=obs.observed_at,
    )
    db.add(obs_row)
    db.commit()
    return {
        "demo_only": True,
        "observation": obs.model_dump(mode="json"),
    }
