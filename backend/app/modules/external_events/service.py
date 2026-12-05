"""External Environment & Hospital Correlation Service (Stage E, DEMO_ONLY).

Strictly uses Stage A ExternalEvent contract and existing DailyOperationalRecord data.
Never connects to real Trace or external networks. Distinguishes temporal co-occurrence
from statistical association and never claims causal proof.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.tables import DailyOperationalRecord, Department
from app.modules.analysis_core.enums import (
    AnalysisResultStatus,
    ConfidenceLevel,
    DataQualityStatus,
    DepartmentScopeType,
    EvidenceSourceType,
    FindingLevel,
)
from app.modules.analysis_core.schemas import AnalysisFinding, AnalysisResult, EvidenceRecord
from app.modules.external_events.schemas import (
    CorrectionStatus,
    ExternalEvent,
    ExternalEventStatus,
    ExternalEventType,
    apply_event_update,
)


def _d(val: Any) -> Decimal:
    return Decimal(str(val)) if val is not None else Decimal("0")


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _q4(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _build_demo_events(anchor_date: date) -> List[Dict[str, Any]]:
    """Build deterministic DEMO_ONLY external events anchored around the latest DB date."""
    e1_start = datetime(anchor_date.year, anchor_date.month, max(1, anchor_date.day - 20), 0, 0, tzinfo=timezone.utc)
    e1_v1 = ExternalEvent(
        event_id="ext-demo-weather-01",
        source_system="trace_demo",
        source_event_id="TRC-DEMO-W01",
        event_type=ExternalEventType.WEATHER_EXTREME,
        event_name="寒潮降温黄色预警（模拟）",
        region_code="CN-310000",
        start_time=e1_start,
        end_time=e1_start + timedelta(days=4),
        status=ExternalEventStatus.FORECAST,
        severity_level="yellow",
        confidence=ConfidenceLevel.MEDIUM,
        demo_only=True,
        attributes={"temp_drop_c": "8", "category": "weather"},
        notes="DEMO_ONLY 模拟外部气象事件，非真实 Trace 接入。",
    )
    e1_v2 = apply_event_update(
        e1_v1,
        status=ExternalEventStatus.OBSERVED,
        severity_level="orange",
        notes="预测转为实际发生并升级预警等级（DEMO_ONLY 模拟版本演进）。",
    )

    e2_start = datetime(anchor_date.year, anchor_date.month, max(1, anchor_date.day - 12), 0, 0, tzinfo=timezone.utc)
    e2 = ExternalEvent(
        event_id="ext-demo-holiday-02",
        source_system="trace_demo",
        source_event_id="TRC-DEMO-H02",
        event_type=ExternalEventType.PUBLIC_HOLIDAY,
        event_name="区域法定节假日窗口（模拟）",
        region_code="CN-310000",
        start_time=e2_start,
        end_time=e2_start + timedelta(days=3),
        status=ExternalEventStatus.OBSERVED,
        severity_level="info",
        confidence=ConfidenceLevel.HIGH,
        demo_only=True,
        attributes={"holiday_days": "3"},
        notes="DEMO_ONLY 模拟节假日排班与就诊波动窗口。",
    )

    e3_start = datetime(anchor_date.year, anchor_date.month, max(1, anchor_date.day - 6), 0, 0, tzinfo=timezone.utc)
    e3 = ExternalEvent(
        event_id="ext-demo-epidemic-03",
        source_system="trace_demo",
        source_event_id="TRC-DEMO-E03",
        event_type=ExternalEventType.EPIDEMIC_SURGE,
        event_name="季节性呼吸道就诊高峰提示（模拟）",
        region_code="CN-310000",
        start_time=e3_start,
        end_time=e3_start + timedelta(days=5),
        status=ExternalEventStatus.OBSERVED,
        severity_level="high",
        confidence=ConfidenceLevel.MEDIUM,
        demo_only=True,
        attributes={"seasonal_factor": "respiratory"},
        notes="DEMO_ONLY 模拟公共卫生事件。",
    )

    e4_start = datetime(anchor_date.year, anchor_date.month, max(1, anchor_date.day - 2), 0, 0, tzinfo=timezone.utc)
    e4 = ExternalEvent(
        event_id="ext-demo-policy-04",
        source_system="trace_demo",
        source_event_id="TRC-DEMO-P04",
        event_type=ExternalEventType.POLICY_CHANGE,
        event_name="医保支付分组权重调整通知（模拟）",
        region_code="CN-310000",
        start_time=e4_start,
        end_time=e4_start + timedelta(days=2),
        status=ExternalEventStatus.FORECAST,
        correction_status=CorrectionStatus.ORIGINAL,
        severity_level="medium",
        confidence=ConfidenceLevel.LOW,
        demo_only=True,
        attributes={"policy_domain": "drg_payment"},
        notes="DEMO_ONLY 模拟政策预期事件。",
    )

    return [
        {"current": e1_v2, "history": [e1_v1, e1_v2]},
        {"current": e2, "history": [e2]},
        {"current": e3, "history": [e3]},
        {"current": e4, "history": [e4]},
    ]


def _latest_ops_date(db: Session) -> date:
    row = (
        db.query(DailyOperationalRecord.record_date)
        .order_by(DailyOperationalRecord.record_date.desc())
        .first()
    )
    return row[0] if row else date(2026, 2, 28)


def list_external_events(db: Session) -> List[Dict[str, Any]]:
    anchor = _latest_ops_date(db)
    entries = _build_demo_events(anchor)
    out = []
    for entry in entries:
        ev: ExternalEvent = entry["current"]
        d = ev.model_dump(mode="json")
        d["dedup_key"] = ev.dedup_key
        d["version_history_count"] = len(entry["history"])
        out.append(d)
    return out


def analyze_event_correlation(
    db: Session,
    event_id: str,
    scoped_dept_id: Optional[int],
) -> Dict[str, Any]:
    """Compare hospital operational metrics during event window vs preceding window (non-causal)."""
    anchor = _latest_ops_date(db)
    entries = _build_demo_events(anchor)
    entry = next((e for e in entries if e["current"].event_id == event_id), None)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"未找到外部事件: {event_id}")

    ev: ExternalEvent = entry["current"]
    start_d = ev.start_time.date()
    end_d = ev.end_time.date()
    span_days = max(1, (end_d - start_d).days + 1)
    prev_end = start_d - timedelta(days=1)
    prev_start = prev_end - timedelta(days=span_days - 1)

    def _window_sum(d1: date, d2: date) -> Dict[str, Decimal]:
        q = db.query(DailyOperationalRecord).filter(
            DailyOperationalRecord.record_date >= d1,
            DailyOperationalRecord.record_date <= d2,
        )
        if scoped_dept_id is not None:
            q = q.filter(DailyOperationalRecord.department_id == scoped_dept_id)
        rows = q.all()
        return {
            "revenue": _q2(sum((_d(r.medical_revenue) for r in rows), Decimal("0"))),
            "visits": sum((_d(r.outpatient_visits) for r in rows), Decimal("0")),
            "discharges": sum((_d(r.discharges) for r in rows), Decimal("0")),
            "row_count": Decimal(str(len(rows))),
        }

    cur_w = _window_sum(start_d, end_d)
    prev_w = _window_sum(prev_start, prev_end)

    rev_delta = _q2(cur_w["revenue"] - prev_w["revenue"])
    rev_ratio = _q4(rev_delta / prev_w["revenue"]) if prev_w["revenue"] > 0 else None
    vis_delta = cur_w["visits"] - prev_w["visits"]
    vis_ratio = _q4(vis_delta / prev_w["visits"]) if prev_w["visits"] > 0 else None

    depts = {d.id: d.name for d in db.query(Department).filter(Department.is_active == True).all()}  # noqa: E712
    if scoped_dept_id is not None:
        scope_type = DepartmentScopeType.SINGLE_DEPARTMENT
        dept_ids = [scoped_dept_id]
        dept_names = [depts.get(scoped_dept_id, f"科室{scoped_dept_id}")]
    else:
        scope_type = DepartmentScopeType.ALL_HOSPITAL
        dept_ids = sorted(depts.keys())
        dept_names = [depts[i] for i in dept_ids]

    ev_ref = f"ev:ext:{ev.event_id}:{scoped_dept_id or 'all'}"
    evidence = EvidenceRecord(
        evidence_id=ev_ref,
        evidence_type=EvidenceSourceType.EXTERNAL_EVENT,
        source_module="external_events",
        source_record_ref=f"{ev.source_system}:{ev.source_event_id}:v{ev.version}",
        metric_id="hosp_outpatient_visits",
        observed_value=cur_w["visits"],
        reference_value=prev_w["visits"],
        delta_value=vis_delta,
        delta_ratio=vis_ratio,
        unit="visits",
        period=f"{start_d.isoformat()}..{end_d.isoformat()}",
        comparison_period=f"{prev_start.isoformat()}..{prev_end.isoformat()}",
        department_scope=scope_type,
        department_ids=dept_ids,
        dimensions={"event_type": ev.event_type.value, "span_days": span_days},
        calculation_method="Event window vs preceding equal-length window comparison",
        calculation_version="ext_corr_v1.0",
        data_quality_status=DataQualityStatus.COMPLETE if cur_w["row_count"] > 0 else DataQualityStatus.INSUFFICIENT_SAMPLE,
        confidence=ConfidenceLevel.LOW,
        limitations="仅反映时间窗口同期变化（temporal_association），严禁据此推断因果关系。",
        demo_only=True,
    )

    analysis = AnalysisResult(
        analysis_id=f"ana:ext:{ev.event_id}:{scoped_dept_id or 'all'}",
        analysis_type="external_event_correlation",
        title=f"外部事件关联观察：{ev.event_name}",
        summary=(
            f"事件窗口（{start_d} 至 {end_d}）门急诊 {int(cur_w['visits'])} 人次"
            + (f"（较前 {span_days} 天 {vis_ratio * 100:+.2f}%）" if vis_ratio is not None else "")
            + f"，医疗收入 ¥{cur_w['revenue']:,.2f}。"
        ),
        metric_ids=["hosp_outpatient_visits", "hosp_medical_revenue"],
        analysis_period=f"{start_d.isoformat()}..{end_d.isoformat()}",
        comparison_period=f"{prev_start.isoformat()}..{prev_end.isoformat()}",
        department_scope=scope_type,
        department_ids=dept_ids,
        department_names=dept_names,
        dimensions={"association_level": "temporal_association", "event_id": ev.event_id},
        result_status=AnalysisResultStatus.AVAILABLE if cur_w["row_count"] > 0 else AnalysisResultStatus.INSUFFICIENT_DATA,
        findings=[
            AnalysisFinding(
                finding_level=FindingLevel.STATISTICAL_ASSOCIATION,
                statement=f"事件期间与前期等长窗口相比，门急诊变动 {int(vis_delta):+d} 人次，医疗收入变动 ¥{rev_delta:+,.2f}。",
                evidence_refs=[ev_ref],
                limitations="同期发生不等于因果关系，受院内排班、季节基线与多因素共同影响。",
            )
        ],
        evidence_refs=[ev_ref],
        limitations=[
            "DEMO_ONLY 模拟外部事件，未连接真实 Trace。",
            "区分：同期发生 / 时间关联 / 统计关联 / 假设 / 已证实事实；本结果仅属时间关联观察。",
        ],
        data_quality_status=DataQualityStatus.COMPLETE if cur_w["row_count"] > 0 else DataQualityStatus.INSUFFICIENT_SAMPLE,
        calculation_version="ext_corr_v1.0",
        demo_only=True,
    )

    return {
        "demo_only": True,
        "event": ev.model_dump(mode="json"),
        "version_history": [h.model_dump(mode="json") for h in entry["history"]],
        "window_comparison": {
            "event_window": f"{start_d.isoformat()}..{end_d.isoformat()}",
            "previous_window": f"{prev_start.isoformat()}..{prev_end.isoformat()}",
            "event_revenue": str(cur_w["revenue"]),
            "previous_revenue": str(prev_w["revenue"]),
            "revenue_delta": str(rev_delta),
            "revenue_ratio": str(rev_ratio) if rev_ratio is not None else None,
            "event_visits": int(cur_w["visits"]),
            "previous_visits": int(prev_w["visits"]),
            "visits_delta": int(vis_delta),
            "visits_ratio": str(vis_ratio) if vis_ratio is not None else None,
        },
        "analysis": analysis.model_dump(mode="json"),
        "evidence": evidence.model_dump(mode="json"),
    }
