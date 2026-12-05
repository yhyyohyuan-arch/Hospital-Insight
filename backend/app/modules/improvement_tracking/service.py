"""Improvement Tracking & Effect Evaluation Service (Stage F, DEMO_ONLY).

Zero DB Schema changes: uses a clean in-memory DEMO_ONLY store pre-seeded with realistic
improvement cases, baselines, and observations, enforcing strict server-side department
isolation and Stage A non-causal evaluation rules.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional
import uuid

from fastapi import HTTPException

from app.modules.analysis_core.enums import DataQualityStatus, DepartmentScopeType
from app.modules.analysis_core.schemas import DepartmentScopeRef
from app.modules.improvement_tracking.schemas import (
    ImprovementBaseline,
    ImprovementCase,
    ImprovementCaseStatus,
    ImprovementDirection,
    ImprovementObservation,
    evaluate_improvement_observation,
)

_CASES: Dict[str, ImprovementCase] = {}
_BASELINES: Dict[str, ImprovementBaseline] = {}
_OBSERVATIONS: Dict[str, List[ImprovementObservation]] = {}
_SEEDED = False


def _ensure_seeded() -> None:
    global _SEEDED
    if _SEEDED:
        return
    now = datetime(2026, 2, 1, 9, 0, 0, tzinfo=timezone.utc)

    c1 = ImprovementCase(
        case_id="imp-demo-001",
        title="全院高值耗材占比专项复核（模拟）",
        source_analysis_id="ana:balance_struct:all_hospital:2026-01",
        source_brief_id="brief:ana:balance_struct:all_hospital:2026-01",
        target_metric_id="hosp_operating_balance",
        improvement_direction=ImprovementDirection.HIGHER_IS_BETTER,
        department_scope=DepartmentScopeRef(
            department_scope=DepartmentScopeType.ALL_HOSPITAL,
            department_ids=[],
            department_names=[],
        ),
        owner_role="ops_manager",
        status=ImprovementCaseStatus.OBSERVING,
        created_at=now,
        demo_only=True,
    )
    b1 = ImprovementBaseline(
        baseline_id="base-demo-001",
        case_id=c1.case_id,
        metric_id="hosp_operating_balance",
        unit="yuan",
        window_label="2026-01",
        baseline_value=Decimal("420000.00"),
        sample_size=31,
        data_quality=DataQualityStatus.COMPLETE,
        captured_at=now,
    )
    o1 = evaluate_improvement_observation(
        observation_id="obs-demo-001",
        case=c1,
        baseline=b1,
        window_label="2026-02",
        observed_value=Decimal("458000.00"),
        observed_unit="yuan",
        sample_size=28,
        observed_at=datetime(2026, 3, 1, 9, 0, 0, tzinfo=timezone.utc),
    )

    c2 = ImprovementCase(
        case_id="imp-demo-002",
        title="心内科 DRG 均次费用结构观察（模拟）",
        source_analysis_id="ana:rev_mom:dept_1:2026-01",
        target_metric_id="cost_avg_per_case",
        improvement_direction=ImprovementDirection.LOWER_IS_BETTER,
        department_scope=DepartmentScopeRef(
            department_scope=DepartmentScopeType.SINGLE_DEPARTMENT,
            department_ids=[1],
            department_names=["心内科"],
        ),
        owner_role="dept_director",
        status=ImprovementCaseStatus.OBSERVING,
        created_at=now,
        demo_only=True,
    )
    b2 = ImprovementBaseline(
        baseline_id="base-demo-002",
        case_id=c2.case_id,
        metric_id="cost_avg_per_case",
        unit="yuan",
        window_label="2026-01",
        baseline_value=Decimal("18500.00"),
        sample_size=24,
        data_quality=DataQualityStatus.COMPLETE,
        captured_at=now,
    )
    o2 = evaluate_improvement_observation(
        observation_id="obs-demo-002",
        case=c2,
        baseline=b2,
        window_label="2026-02",
        observed_value=Decimal("17600.00"),
        observed_unit="yuan",
        sample_size=22,
        observed_at=datetime(2026, 3, 1, 9, 0, 0, tzinfo=timezone.utc),
    )

    _CASES[c1.case_id] = c1
    _BASELINES[c1.case_id] = b1
    _OBSERVATIONS[c1.case_id] = [o1]

    _CASES[c2.case_id] = c2
    _BASELINES[c2.case_id] = b2
    _OBSERVATIONS[c2.case_id] = [o2]
    _SEEDED = True


def _check_case_access(case: ImprovementCase, scoped_dept_id: Optional[int]) -> None:
    if scoped_dept_id is None:
        return
    if (
        case.department_scope.department_scope != DepartmentScopeType.SINGLE_DEPARTMENT
        or case.department_scope.department_ids != [scoped_dept_id]
    ):
        raise HTTPException(status_code=403, detail="无权访问其他科室或全院级的改进追踪事项")


def list_improvement_cases(scoped_dept_id: Optional[int]) -> List[Dict[str, Any]]:
    _ensure_seeded()
    result = []
    for cid, case in _CASES.items():
        if scoped_dept_id is not None:
            if (
                case.department_scope.department_scope != DepartmentScopeType.SINGLE_DEPARTMENT
                or case.department_scope.department_ids != [scoped_dept_id]
            ):
                continue
        obs_list = _OBSERVATIONS.get(cid, [])
        latest = obs_list[-1] if obs_list else None
        result.append(
            {
                "case": case.model_dump(mode="json"),
                "baseline": _BASELINES[cid].model_dump(mode="json") if cid in _BASELINES else None,
                "observation_count": len(obs_list),
                "latest_effect_status": latest.effect_status.value if latest else None,
            }
        )
    return result


def get_improvement_case_detail(case_id: str, scoped_dept_id: Optional[int]) -> Dict[str, Any]:
    _ensure_seeded()
    case = _CASES.get(case_id)
    if case is None:
        raise HTTPException(status_code=404, detail=f"未找到改进事项: {case_id}")
    _check_case_access(case, scoped_dept_id)
    return {
        "demo_only": True,
        "storage_mode": "in_memory_demo_only_no_db_schema_change",
        "case": case.model_dump(mode="json"),
        "baseline": _BASELINES[case_id].model_dump(mode="json"),
        "observations": [o.model_dump(mode="json") for o in _OBSERVATIONS.get(case_id, [])],
    }


def create_improvement_case(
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
    _ensure_seeded()
    now = datetime.now(timezone.utc)
    cid = f"imp-{uuid.uuid4().hex[:8]}"
    scope = (
        DepartmentScopeRef(
            department_scope=DepartmentScopeType.SINGLE_DEPARTMENT,
            department_ids=[department_id],
            department_names=[department_name or f"科室{department_id}"],
        )
        if department_id is not None
        else DepartmentScopeRef(
            department_scope=DepartmentScopeType.ALL_HOSPITAL,
            department_ids=[],
            department_names=[],
        )
    )
    case = ImprovementCase(
        case_id=cid,
        title=title,
        source_analysis_id=source_analysis_id,
        source_brief_id=source_brief_id,
        target_metric_id=target_metric_id,
        improvement_direction=improvement_direction,
        department_scope=scope,
        owner_role=owner_role,
        status=ImprovementCaseStatus.OBSERVING,
        created_at=now,
        demo_only=True,
    )
    baseline = ImprovementBaseline(
        baseline_id=f"base-{cid}",
        case_id=cid,
        metric_id=target_metric_id,
        unit=baseline_unit,
        window_label=baseline_window,
        baseline_value=baseline_value,
        sample_size=baseline_sample_size,
        data_quality=DataQualityStatus.COMPLETE,
        captured_at=now,
    )
    _CASES[cid] = case
    _BASELINES[cid] = baseline
    _OBSERVATIONS[cid] = []
    return get_improvement_case_detail(cid, scoped_dept_id=department_id)


def add_improvement_observation(
    *,
    case_id: str,
    scoped_dept_id: Optional[int],
    window_label: str,
    observed_value: Decimal,
    observed_unit: str,
    sample_size: int,
) -> Dict[str, Any]:
    _ensure_seeded()
    case = _CASES.get(case_id)
    if case is None:
        raise HTTPException(status_code=404, detail=f"未找到改进事项: {case_id}")
    _check_case_access(case, scoped_dept_id)
    baseline = _BASELINES[case_id]
    obs = evaluate_improvement_observation(
        observation_id=f"obs-{uuid.uuid4().hex[:8]}",
        case=case,
        baseline=baseline,
        window_label=window_label,
        observed_value=observed_value,
        observed_unit=observed_unit,
        sample_size=sample_size,
        observed_at=datetime.now(timezone.utc),
    )
    _OBSERVATIONS.setdefault(case_id, []).append(obs)
    return {
        "demo_only": True,
        "observation": obs.model_dump(mode="json"),
    }
