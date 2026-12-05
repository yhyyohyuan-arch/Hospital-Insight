"""Stage 1 & Stage 2: Clinical Order/Execution Matching & Versioned Compliance Rule Engine.

All calculations are 100% deterministic.
- Never marks cancelled/stopped/postponed/patient_refused/not-yet-due orders as violations.
- Never treats informal clinical pathways as mandatory rules.
- Never presents automated alerts as final violation conclusions (always requires manual review).
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.modules.hi3.models import (
    Hi3AlertReview,
    Hi3ClinicalOrder,
    Hi3ComplianceAlert,
    Hi3ComplianceRule,
    Hi3OrderExecution,
    Hi3OrderExecutionMatch,
)

VALID_UNEXECUTED_STATUSES = {"cancelled", "stopped", "postponed", "patient_refused", "scheduled"}
DEFAULT_DISCLAIMER = "系统自动预警提示，非最终违规结论，须经人工复核确认。"


def _naive(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=None) if dt.tzinfo is not None else dt


def evaluate_order_execution_matches(db: Session, reference_now: datetime | None = None) -> dict[str, Any]:
    """Deterministically match all clinical orders with execution records."""
    now = _naive(reference_now or datetime.now(timezone.utc))
    orders = db.query(Hi3ClinicalOrder).order_by(Hi3ClinicalOrder.id.asc()).all()
    executions = db.query(Hi3OrderExecution).order_by(Hi3OrderExecution.id.asc()).all()

    exec_by_order: dict[int, list[Hi3OrderExecution]] = defaultdict(list)
    unordered_execs: list[Hi3OrderExecution] = []
    for ex in executions:
        if ex.order_id is None:
            unordered_execs.append(ex)
        else:
            exec_by_order[ex.order_id].append(ex)

    # Refresh match table cleanly
    db.query(Hi3OrderExecutionMatch).delete()
    summary_counts: dict[str, int] = defaultdict(int)

    for order in orders:
        matched_execs = exec_by_order.get(order.id, [])
        if not matched_execs:
            sched = _naive(order.scheduled_at)
            if order.order_status in VALID_UNEXECUTED_STATUSES:
                status = "unexecuted_valid"
                reason = f"医嘱状态为 {order.order_status}（{order.status_reason or '正常未执行情形'}），不判定为违规"
            elif sched is not None and sched > now:
                status = "unexecuted_valid"
                reason = "尚未到达计划执行时间，属正常待执行状态"
            else:
                status = "unexecuted_alert"
                reason = "有效医嘱已过计划执行时间但无对应执行记录，需人工复核"
            db.add(
                Hi3OrderExecutionMatch(
                    case_code=order.case_code,
                    order_id=order.id,
                    execution_id=None,
                    match_status=status,
                    reason=reason,
                )
            )
            summary_counts[status] += 1
            continue

        for ex in matched_execs:
            ex_time = _naive(ex.executed_at)
            stop_time = _naive(order.stopped_at)
            sched_time = _naive(order.scheduled_at)
            diff_min = round((ex_time - sched_time).total_seconds() / 60.0, 1) if (ex_time and sched_time) else None

            if order.order_status in ("stopped", "cancelled") and (stop_time is None or (ex_time and ex_time > stop_time)):
                status = "post_stop_execution"
                reason = "医嘱已停止/取消，但停止时间之后仍存在执行记录"
            elif ex.item_code != order.item_code:
                status = "content_mismatch"
                reason = f"执行项目({ex.item_code})与医嘱项目({order.item_code})不一致"
            elif (
                (order.dosage and ex.actual_dosage and order.dosage != ex.actual_dosage)
                or (order.frequency and ex.actual_frequency and order.frequency != ex.actual_frequency)
                or (order.route and ex.actual_route and order.route != ex.actual_route)
                or abs(float(order.planned_qty) - float(ex.actual_qty)) > 1e-6
            ):
                status = "dosage_mismatch"
                reason = "实际执行剂量、频次、给药途径或数量与医嘱存在偏差"
            elif diff_min is not None and (diff_min > 240.0 or diff_min < -60.0):
                status = "timing_anomaly"
                reason = f"执行时间与计划时间偏差 {diff_min} 分钟，超出常规窗口"
            elif (not ex.emr_documented) or (not ex.billed_flag):
                status = "billing_mismatch"
                reason = "执行记录与病历文书或收费记录不一致（缺少病历记录或未计费）"
            else:
                status = "matched"
                reason = "医嘱、执行、病历与收费一致"

            db.add(
                Hi3OrderExecutionMatch(
                    case_code=order.case_code,
                    order_id=order.id,
                    execution_id=ex.id,
                    match_status=status,
                    reason=reason,
                    time_diff_minutes=diff_min,
                )
            )
            summary_counts[status] += 1

    for ex in unordered_execs:
        db.add(
            Hi3OrderExecutionMatch(
                case_code=ex.case_code,
                order_id=None,
                execution_id=ex.id,
                match_status="unordered_execution",
                reason=f"存在执行记录 {ex.exec_no}（{ex.item_name}），但未关联有效医嘱",
            )
        )
        summary_counts["unordered_execution"] += 1

    db.commit()
    return {"total_matches": sum(summary_counts.values()), "breakdown": dict(summary_counts)}


def _upsert_alert(
    db: Session,
    *,
    alert_code: str,
    rule: Hi3ComplianceRule | None,
    alert_type: str,
    risk_level: str,
    case_code: str,
    department_code: str,
    department_name: str,
    source_type: str,
    source_record_id: str,
    title: str,
    basis_summary: str,
    evidence: dict[str, Any],
) -> Hi3ComplianceAlert:
    existing = db.query(Hi3ComplianceAlert).filter(Hi3ComplianceAlert.alert_code == alert_code).first()
    if existing:
        existing.basis_summary = basis_summary
        existing.evidence_json = json.dumps(evidence, ensure_ascii=False)
        existing.updated_at = datetime.now(timezone.utc)
        return existing

    row = Hi3ComplianceAlert(
        alert_code=alert_code,
        rule_id=rule.id if rule else None,
        rule_code=rule.rule_code if rule else f"SYS-{alert_type.upper()}",
        rule_version=rule.version if rule else "1.0.0",
        alert_type=alert_type,
        risk_level=risk_level,
        case_code=case_code,
        department_code=department_code,
        department_name=department_name,
        source_type=source_type,
        source_record_id=source_record_id,
        title=title,
        basis_summary=basis_summary,
        evidence_json=json.dumps(evidence, ensure_ascii=False),
        review_status="pending_review",
        disclaimer=DEFAULT_DISCLAIMER,
        demo_only=True,
    )
    db.add(row)
    return row


def run_compliance_rule_engine(db: Session, reference_now: datetime | None = None) -> dict[str, Any]:
    """Run deterministic versioned compliance rules over orders, executions and matches."""
    match_summary = evaluate_order_execution_matches(db, reference_now=reference_now)

    active_rules = db.query(Hi3ComplianceRule).filter(Hi3ComplianceRule.is_active.is_(True)).all()
    rules_by_alert_type: dict[str, Hi3ComplianceRule] = {}
    for r in active_rules:
        # Never enforce informal clinical pathways as mandatory rules
        if not r.is_mandatory and not r.clinical_pathway_formal:
            continue
        rules_by_alert_type[r.alert_type] = r

    orders_map = {o.id: o for o in db.query(Hi3ClinicalOrder).all()}
    execs_map = {e.id: e for e in db.query(Hi3OrderExecution).all()}
    matches = db.query(Hi3OrderExecutionMatch).all()

    match_to_alert = {
        "unexecuted_alert": ("unexecuted_order", "high", "有医嘱未执行（待复核）"),
        "unordered_execution": ("unordered_execution", "high", "无医嘱执行记录（待复核）"),
        "content_mismatch": ("content_mismatch", "high", "执行内容与医嘱不一致（待复核）"),
        "dosage_mismatch": ("dosage_mismatch", "medium", "剂量/频次/途径/数量不一致（待复核）"),
        "post_stop_execution": ("post_stop_execution", "high", "已停止医嘱仍有执行记录（待复核）"),
        "timing_anomaly": ("timing_anomaly", "low", "医嘱执行时间异常（待复核）"),
        "billing_mismatch": ("emr_exec_billing_mismatch", "medium", "病历、执行与收费不一致（待复核）"),
    }

    generated = 0
    for m in matches:
        if m.match_status not in match_to_alert:
            continue
        alert_type, default_risk, title_prefix = match_to_alert[m.match_status]
        rule = rules_by_alert_type.get(alert_type)
        order = orders_map.get(m.order_id) if m.order_id else None
        ex = execs_map.get(m.execution_id) if m.execution_id else None
        dept_code = order.department_code if order else (ex.department_code if ex else "UNKNOWN")
        dept_name = order.department_name if order else dept_code
        rec_id = order.order_no if order else (ex.exec_no if ex else str(m.id))
        item_name = order.item_name if order else (ex.item_name if ex else "未知项目")
        alert_code = f"ALT-{alert_type[:6].upper()}-{m.case_code}-{rec_id}"

        _upsert_alert(
            db,
            alert_code=alert_code,
            rule=rule,
            alert_type=alert_type,
            risk_level=rule.risk_level if rule else default_risk,
            case_code=m.case_code,
            department_code=dept_code,
            department_name=dept_name,
            source_type="order" if order else "execution",
            source_record_id=rec_id,
            title=f"{title_prefix}：{item_name}",
            basis_summary=m.reason,
            evidence={
                "order_no": order.order_no if order else None,
                "order_status": order.order_status if order else None,
                "planned_qty": order.planned_qty if order else None,
                "dosage": order.dosage if order else None,
                "exec_no": ex.exec_no if ex else None,
                "actual_qty": ex.actual_qty if ex else None,
                "actual_dosage": ex.actual_dosage if ex else None,
                "emr_documented": ex.emr_documented if ex else None,
                "billed_flag": ex.billed_flag if ex else None,
                "time_diff_minutes": m.time_diff_minutes,
            },
        )
        generated += 1

    # Duplicate exam/lab detection (same case + same item_code within 24 hours)
    exam_orders = [o for o in orders_map.values() if o.order_category in ("exam", "lab") and o.order_status not in ("cancelled",)]
    by_case_item: dict[tuple[str, str], list[Hi3ClinicalOrder]] = defaultdict(list)
    for o in exam_orders:
        by_case_item[(o.case_code, o.item_code)].append(o)

    dup_rule = rules_by_alert_type.get("duplicate_exam")
    for (case_code, item_code), group in by_case_item.items():
        if len(group) < 2:
            continue
        group_sorted = sorted(group, key=lambda x: _naive(x.ordered_at) or datetime.min)
        for prev, curr in zip(group_sorted, group_sorted[1:]):
            t1, t2 = _naive(prev.ordered_at), _naive(curr.ordered_at)
            if t1 and t2 and (t2 - t1) <= timedelta(hours=24):
                _upsert_alert(
                    db,
                    alert_code=f"ALT-DUPEXM-{case_code}-{curr.order_no}",
                    rule=dup_rule,
                    alert_type="duplicate_exam",
                    risk_level=dup_rule.risk_level if dup_rule else "medium",
                    case_code=case_code,
                    department_code=curr.department_code,
                    department_name=curr.department_name,
                    source_type="order",
                    source_record_id=curr.order_no,
                    title=f"24小时内疑似重复检查/检验（待复核）：{curr.item_name}",
                    basis_summary=f"同病例在 {round((t2 - t1).total_seconds()/3600, 1)} 小时内重复开具 {curr.item_name}（{prev.order_no} / {curr.order_no}）",
                    evidence={
                        "first_order_no": prev.order_no,
                        "second_order_no": curr.order_no,
                        "item_code": item_code,
                        "interval_hours": round((t2 - t1).total_seconds() / 3600.0, 2),
                    },
                )
                generated += 1

    # Antibiotic rule check (antibiotic ordered without lab culture/sensitivity in same case)
    abx_rule = rules_by_alert_type.get("antibiotic_rule")
    lab_cases = {o.case_code for o in orders_map.values() if o.order_category == "lab"}
    for o in orders_map.values():
        if o.is_antibiotic and o.order_status not in ("cancelled",) and o.case_code not in lab_cases:
            _upsert_alert(
                db,
                alert_code=f"ALT-ABX-{o.case_code}-{o.order_no}",
                rule=abx_rule,
                alert_type="antibiotic_rule",
                risk_level=abx_rule.risk_level if abx_rule else "medium",
                case_code=o.case_code,
                department_code=o.department_code,
                department_name=o.department_name,
                source_type="order",
                source_record_id=o.order_no,
                title=f"抗菌药物使用前缺少病原学送检证据（待复核）：{o.item_name}",
                basis_summary="病例使用抗菌药物但未检索到配套检验/病原学送检医嘱，属证据不足待复核情形",
                evidence={"order_no": o.order_no, "item_code": o.item_code, "is_antibiotic": True, "lab_orders_found": 0},
            )
            generated += 1

    db.commit()
    total_alerts = db.query(func.count(Hi3ComplianceAlert.id)).scalar() or 0
    return {"match_summary": match_summary, "alerts_evaluated": generated, "total_alerts": total_alerts}


def review_alert(db: Session, alert_id: int, reviewer: str, decision: str, comment: str) -> Hi3ComplianceAlert:
    """Record manual review decision (confirmed_issue / false_positive / resolved / reopen)."""
    alert = db.query(Hi3ComplianceAlert).filter(Hi3ComplianceAlert.id == alert_id).first()
    if not alert:
        raise ValueError(f"Alert {alert_id} not found")
    valid_decisions = {"confirmed_issue", "false_positive", "resolved", "reopen"}
    if decision not in valid_decisions:
        raise ValueError(f"Invalid decision: {decision}")

    review = Hi3AlertReview(alert_id=alert.id, reviewer=reviewer, decision=decision, comment=comment)
    db.add(review)
    alert.review_status = "pending_review" if decision == "reopen" else decision
    alert.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(alert)
    return alert
