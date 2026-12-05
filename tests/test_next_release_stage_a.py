"""Automated tests for Next Release Stage A: Unified Business Analysis Foundation.

Covers:
- 14.1 Metric Registry
- 14.2 Analysis Result Schema & DRG non-invasive adapter
- 14.3 Evidence Schema
- 14.4 Executive Brief Schema, lifecycle transitions, dedup key, deterministic ranking
- 14.5 External Event Schema, dedup key, version/correction updates, demo_only rules
- 14.6 Improvement Tracking Schema & non-causal observation evaluation
- 10.3 Permission / Department Scope isolation alignment with existing RBAC
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.core.security import resolve_department_scope
from app.models.tables import User
from app.modules.analysis_core import (
    DEFAULT_METRIC_REGISTRY,
    AnalysisFinding,
    AnalysisResult,
    AnalysisResultStatus,
    ConfidenceLevel,
    DataQualityStatus,
    DepartmentScopeRef,
    DepartmentScopeType,
    EvidenceRecord,
    EvidenceSourceType,
    FindingLevel,
    MetricDefinition,
    MetricRegistry,
    adapt_drg_class_a_to_analysis_result,
)
from app.modules.executive_brief import (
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
from app.modules.external_events import (
    ExternalEvent,
    ExternalEventStatus,
    ExternalEventType,
    apply_event_update,
    build_event_dedup_key,
)
from app.modules.improvement_tracking import (
    ImprovementBaseline,
    ImprovementCase,
    ImprovementCaseStatus,
    ImprovementDirection,
    ImprovementEffectStatus,
    evaluate_improvement_observation,
)


def _now() -> datetime:
    return datetime(2026, 3, 15, 10, 0, 0, tzinfo=timezone.utc)


def _hospital_scope() -> DepartmentScopeRef:
    return DepartmentScopeRef(
        department_scope=DepartmentScopeType.ALL_HOSPITAL,
        department_ids=[1, 2],
        department_names=["心内科", "骨科"],
    )


def _single_dept_scope(dept_id: int = 1, name: str = "心内科") -> DepartmentScopeRef:
    return DepartmentScopeRef(
        department_scope=DepartmentScopeType.SINGLE_DEPARTMENT,
        department_ids=[dept_id],
        department_names=[name],
    )


# ---------------------------------------------------------------------------
# 14.1 Metric Registry
# ---------------------------------------------------------------------------


def test_metric_registry_covers_all_categories_and_reserved_unsupported():
    all_metrics = DEFAULT_METRIC_REGISTRY.list_all()
    assert len(all_metrics) >= 16
    categories = {m.metric_category for m in all_metrics}
    assert len(categories) >= 5

    supported = DEFAULT_METRIC_REGISTRY.get("hosp_medical_revenue")
    assert supported.is_supported is True
    assert supported.unit == "yuan"

    unsupported = [m for m in all_metrics if not m.is_supported]
    assert len(unsupported) >= 1


def test_metric_registry_forbids_duplicate_registration_and_unknown_lookup():
    reg = MetricRegistry()
    m = MetricDefinition(
        metric_id="test_metric",
        metric_name="测试指标",
        metric_category="hospital_overall",
        description="测试描述",
        formula="SUM(x)",
        unit="yuan",
        aggregation_method="sum_decimal",
        source="monthly_metrics",
        data_quality_requirements="非空",
        missing_data_policy="返回 None",
        comparability_requirements="同周期",
        calculation_version="metric_v1.0",
        is_supported=True,
    )
    reg.register(m)
    with pytest.raises(ValueError, match="Duplicate"):
        reg.register(m)

    with pytest.raises(KeyError):
        reg.get("nonexistent_metric")


# ---------------------------------------------------------------------------
# 14.2 Analysis Result Schema & 14.3 Evidence Schema
# ---------------------------------------------------------------------------


def test_analysis_result_and_evidence_validation_and_drg_adapter():
    ev = EvidenceRecord(
        evidence_id="ev-1",
        evidence_type=EvidenceSourceType.DRG_ANALYSIS,
        source_module="drg_intelligence",
        source_record_ref="drg:EB19:2026-01",
        metric_id="hosp_medical_revenue",
        observed_value=Decimal("125000.50"),
        reference_value=Decimal("100000.00"),
        delta_value=Decimal("25000.50"),
        delta_ratio=Decimal("0.2500"),
        unit="yuan",
        period="2026-01",
        department_scope=DepartmentScopeType.SINGLE_DEPARTMENT,
        department_ids=[1],
        calculation_method="sum_decimal",
        calculation_version="metric_v1.0",
        data_quality_status=DataQualityStatus.COMPLETE,
        confidence=ConfidenceLevel.HIGH,
        limitations="DEMO_ONLY",
        demo_only=True,
    )
    assert ev.observed_value == Decimal("125000.50")

    # Unit mismatch must fail
    with pytest.raises(ValidationError):
        EvidenceRecord(
            evidence_id="ev-bad-unit",
            evidence_type=EvidenceSourceType.INTERNAL_METRIC,
            source_module="dashboard",
            source_record_ref="m:1",
            metric_id="hosp_medical_revenue",
            unit="ratio",
            period="2026-01",
            department_scope=DepartmentScopeType.ALL_HOSPITAL,
            calculation_method="sum_decimal",
            calculation_version="metric_v1.0",
            data_quality_status=DataQualityStatus.COMPLETE,
            limitations="DEMO_ONLY",
        )

    # Non-finite Decimal must fail
    with pytest.raises(ValidationError):
        EvidenceRecord(
            evidence_id="ev-nan",
            evidence_type=EvidenceSourceType.INTERNAL_METRIC,
            source_module="dashboard",
            source_record_ref="m:1",
            metric_id="hosp_medical_revenue",
            observed_value=Decimal("NaN"),
            unit="yuan",
            period="2026-01",
            department_scope=DepartmentScopeType.ALL_HOSPITAL,
            calculation_method="sum_decimal",
            calculation_version="metric_v1.0",
            data_quality_status=DataQualityStatus.COMPLETE,
            limitations="DEMO_ONLY",
        )

    # AVAILABLE AnalysisResult without evidence_refs must fail
    with pytest.raises(ValidationError):
        AnalysisResult(
            analysis_id="ana-bad",
            analysis_type="drg_cost",
            title="Missing evidence",
            summary="No evidence refs",
            metric_ids=["hosp_medical_revenue"],
            analysis_period="2026-01",
            department_scope=DepartmentScopeType.ALL_HOSPITAL,
            result_status=AnalysisResultStatus.AVAILABLE,
            evidence_refs=[],
            data_quality_status=DataQualityStatus.COMPLETE,
            calculation_version="v1.0",
        )

    # Non-invasive DRG Class A adapter
    adapted = adapt_drg_class_a_to_analysis_result(
        {
            "opportunity_id": "opp-eb19",
            "drg_code": "EB19",
            "drg_name": "冠状动脉支架植入术",
            "drg_version": "CHS-DRG-2.0",
            "comparison_stratum_key": "EB19|2.0|all",
            "department_scope": "all_hospital",
            "department_ids": [1, 2],
            "department_names": ["心内科", "骨科"],
            "score_status": "complete",
            "evidence_summary": "同层费用高于基准",
            "limitations": "DEMO_ONLY 模拟数据",
            "score_rule_version": "demo_opportunity_v1.2",
        },
        analysis_period="2026-01",
    )
    assert adapted.result_status == AnalysisResultStatus.AVAILABLE
    assert len(adapted.findings) == 1
    assert adapted.findings[0].finding_level == FindingLevel.FACT
    assert adapted.evidence_refs == ["ev:opp-eb19"]
    assert adapted.demo_only is True


# ---------------------------------------------------------------------------
# 14.4 Executive Brief Schema, Lifecycle, Dedup, Ranking
# ---------------------------------------------------------------------------


def test_executive_brief_lifecycle_dedup_and_deterministic_ranking():
    # Business lifecycle transitions
    assert validate_business_transition(BriefBusinessStatus.DRAFT, BriefBusinessStatus.ACTIVE)
    assert validate_business_transition(BriefBusinessStatus.ACTIVE, BriefBusinessStatus.UPDATED)
    assert validate_business_transition(BriefBusinessStatus.ACTIVE, BriefBusinessStatus.RESOLVED)
    assert not validate_business_transition(BriefBusinessStatus.DISMISSED, BriefBusinessStatus.ACTIVE)
    assert not validate_business_transition(BriefBusinessStatus.EXPIRED, BriefBusinessStatus.ACTIVE)

    # User read status transitions
    assert validate_user_read_transition(BriefUserReadStatus.UNREAD, BriefUserReadStatus.VIEWED)
    assert validate_user_read_transition(BriefUserReadStatus.VIEWED, BriefUserReadStatus.ACKNOWLEDGED)
    assert not validate_user_read_transition(BriefUserReadStatus.ACKNOWLEDGED, BriefUserReadStatus.UNREAD)

    b_low = ExecutiveBrief(
        brief_id="b-1",
        source_analysis_id="ana-1",
        brief_type=BriefType.OPPORTUNITY_HIGHLIGHT,
        title="常规机会",
        summary="低优先级提示",
        importance=ImportanceLevel.LOW,
        confidence=ConfidenceLevel.HIGH,
        business_status=BriefBusinessStatus.ACTIVE,
        user_read_status=BriefUserReadStatus.UNREAD,
        department_scope=_hospital_scope(),
        time_window="2026-01",
        evidence_refs=["ev-1"],
        created_at=_now(),
    )
    b_crit = ExecutiveBrief(
        brief_id="b-2",
        source_analysis_id="ana-2",
        brief_type=BriefType.RISK_ALERT,
        title="高风险告警",
        summary="关键费用异常",
        importance=ImportanceLevel.CRITICAL,
        confidence=ConfidenceLevel.MEDIUM,
        business_status=BriefBusinessStatus.ACTIVE,
        user_read_status=BriefUserReadStatus.UNREAD,
        department_scope=_hospital_scope(),
        time_window="2026-01",
        evidence_refs=["ev-2"],
        created_at=_now(),
    )

    assert b_crit.dedup_key == build_brief_dedup_key("ana-2", BriefType.RISK_ALERT)
    score, explanation = compute_brief_rank_score(b_crit)
    assert score > compute_brief_rank_score(b_low)[0]
    assert "importance(critical=400)" in explanation

    ranked = rank_executive_briefs([b_low, b_crit])
    assert [b.brief_id for b in ranked] == ["b-2", "b-1"]


# ---------------------------------------------------------------------------
# 14.5 External Event Schema, Dedup, Version/Correction, Demo Guard
# ---------------------------------------------------------------------------


def test_external_event_validation_dedup_and_updates():
    start = datetime(2026, 1, 10, 0, 0, tzinfo=timezone.utc)
    end = datetime(2026, 1, 12, 0, 0, tzinfo=timezone.utc)

    ev = ExternalEvent(
        event_id="ext-1",
        source_system="trace_demo",
        source_event_id="TRC-2026-001",
        event_type=ExternalEventType.WEATHER_EXTREME,
        event_name="寒潮蓝色预警",
        region_code="CN-310000",
        start_time=start,
        end_time=end,
        status=ExternalEventStatus.FORECAST,
        demo_only=True,
    )
    ev_renamed = ev.model_copy(update={"event_name": "寒潮黄色预警（修订）"})
    assert ev.dedup_key == ev_renamed.dedup_key
    assert ev.dedup_key == build_event_dedup_key(
        source_system="trace_demo",
        source_event_id="TRC-2026-001",
        event_type=ExternalEventType.WEATHER_EXTREME,
        region_code="CN-310000",
        start_time=start,
    )

    observed = apply_event_update(ev, status=ExternalEventStatus.OBSERVED, severity_level="yellow")
    assert observed.version == 2
    assert observed.status == ExternalEventStatus.OBSERVED

    with pytest.raises(ValueError, match="downgrade"):
        apply_event_update(observed, status=ExternalEventStatus.FORECAST)

    with pytest.raises(ValidationError):
        ExternalEvent(
            event_id="ext-bad-time",
            source_system="trace_demo",
            source_event_id="TRC-BAD",
            event_type=ExternalEventType.PUBLIC_HOLIDAY,
            event_name="Bad Time",
            region_code="CN-310000",
            start_time=end,
            end_time=start,
            status=ExternalEventStatus.OBSERVED,
            demo_only=True,
        )

    with pytest.raises(ValidationError):
        ExternalEvent(
            event_id="ext-bad-demo",
            source_system="trace_prod",
            source_event_id="TRC-PROD",
            event_type=ExternalEventType.POLICY_CHANGE,
            event_name="Policy",
            region_code="CN-310000",
            start_time=start,
            end_time=end,
            status=ExternalEventStatus.OBSERVED,
            demo_only=True,
        )


# ---------------------------------------------------------------------------
# 14.6 Improvement Tracking & Non-Causal Evaluation
# ---------------------------------------------------------------------------


def test_improvement_tracking_evaluation_statuses():
    case = ImprovementCase(
        case_id="imp-1",
        title="降低 EB19 组均次费用",
        source_analysis_id="ana-drg-a-1",
        target_metric_id="cost_avg_per_case",
        improvement_direction=ImprovementDirection.LOWER_IS_BETTER,
        department_scope=_single_dept_scope(),
        owner_role="dept_director",
        status=ImprovementCaseStatus.OBSERVING,
        created_at=_now(),
    )
    baseline = ImprovementBaseline(
        baseline_id="base-1",
        case_id="imp-1",
        metric_id="cost_avg_per_case",
        unit="yuan",
        window_label="2026-01",
        baseline_value=Decimal("20000.00"),
        sample_size=30,
        captured_at=_now(),
    )

    obs_ok = evaluate_improvement_observation(
        observation_id="obs-1",
        case=case,
        baseline=baseline,
        window_label="2026-02",
        observed_value=Decimal("18000.00"),
        observed_unit="yuan",
        sample_size=28,
        observed_at=_now(),
    )
    assert obs_ok.effect_status == ImprovementEffectStatus.IMPROVED
    assert obs_ok.delta_value == Decimal("-2000.0000")
    assert obs_ok.delta_ratio == Decimal("-0.1000")
    assert "correlational only" in obs_ok.non_causal_note

    obs_unit = evaluate_improvement_observation(
        observation_id="obs-2",
        case=case,
        baseline=baseline,
        window_label="2026-02",
        observed_value=Decimal("0.85"),
        observed_unit="ratio",
        sample_size=28,
        observed_at=_now(),
    )
    assert obs_unit.effect_status == ImprovementEffectStatus.NOT_COMPARABLE
    assert obs_unit.delta_value is None

    obs_small = evaluate_improvement_observation(
        observation_id="obs-3",
        case=case,
        baseline=baseline,
        window_label="2026-02",
        observed_value=Decimal("17000.00"),
        observed_unit="yuan",
        sample_size=3,
        observed_at=_now(),
    )
    assert obs_small.effect_status == ImprovementEffectStatus.INCONCLUSIVE


# ---------------------------------------------------------------------------
# 10.3 Permission / Department Scope Alignment with Existing RBAC
# ---------------------------------------------------------------------------


def test_rbac_department_scope_isolation_preserved():
    director = User(
        id=10,
        username="dir_cardio",
        password_hash="x",
        full_name="心内科主任",
        role="dept_director",
        department_id=1,
        is_active=True,
    )
    dean = User(
        id=1,
        username="dean",
        password_hash="x",
        full_name="院长",
        role="dean",
        department_id=None,
        is_active=True,
    )

    assert resolve_department_scope(director, None) == 1
    assert resolve_department_scope(director, 1) == 1
    with pytest.raises(HTTPException) as exc:
        resolve_department_scope(director, 2)
    assert exc.value.status_code == 403

    assert resolve_department_scope(dean, None) is None
    assert resolve_department_scope(dean, 2) == 2
