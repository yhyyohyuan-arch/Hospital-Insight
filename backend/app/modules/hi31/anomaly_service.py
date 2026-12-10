"""HI 3.1 Stage 2: Deterministic Anomaly Detection & Append-Only State Machine Service."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.tables import Department
from app.modules.hi3.models import Hi3ComplianceAlert
from app.modules.hi31.metric_spec import InvalidBatchVersionError, MetricValueState
from app.modules.hi31.models import Hi31AnomalyEvent
from app.modules.hi31.snapshot_service import MetricSnapshotService, get_previous_period_label, parse_period_bounds

ANOMALY_RULE_VERSION = "anom_rule_v1.0"

# Allowed state transitions (Stage 0.3 HI31_ANOMALY_LIFECYCLE_SPEC)
ALLOWED_TRANSITIONS: Dict[str, set[str]] = {
    "open": {"acknowledged", "false_positive", "in_remediation", "resolved", "auto_resolved"},
    "acknowledged": {"in_remediation", "false_positive", "resolved", "auto_resolved"},
    "in_remediation": {"resolved", "auto_resolved", "open"},
    "false_positive": {"open"},
    "resolved": {"open"},
    "auto_resolved": {"open"},
}


class AnomalyTransitionConflictError(ValueError):
    """Raised on illegal state transition or optimistic/concurrent status mismatch (HTTP 409)."""


def build_dedup_key(
    source_domain: str,
    rule_code: str,
    entity_type: str,
    entity_id: str,
    period_label: str,
) -> str:
    raw = f"{source_domain}|{rule_code}|{entity_type}|{entity_id}|{period_label}"
    if len(raw) <= 64:
        return raw
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:64]


class AnomalyService:
    """Deterministic anomaly detection + SELECT FOR UPDATE Append-Only state transitions."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def detect_metric_anomalies(
        self,
        period_label: str,
        dimension_type: str = "hospital",
        dimension_id: str = "ALL",
        data_batch_version: Optional[str] = None,
        high_threshold_pct: Decimal = Decimal("20.00"),
        medium_threshold_pct: Decimal = Decimal("10.00"),
    ) -> List[Tuple[Hi31AnomalyEvent, bool]]:
        """Detect MoM anomalies on core ops metrics using frozen MetricSnapshotService.

        Skips INCOMPLETE/MISSING metrics for formal anomaly creation (never fabricates anomalies).
        """
        svc = MetricSnapshotService(self.db)
        # (metric_id, source_domain, rule_code, direction: "drop" | "spike")
        ops_rules = [
            ("hosp_medical_revenue", "operation", "MOM_REVENUE_DROP", "drop"),
            ("hosp_operating_balance", "operation", "MOM_BALANCE_DROP", "drop"),
            ("hosp_outpatient_visits", "operation", "MOM_VISITS_DROP", "drop"),
            ("hosp_discharges", "operation", "MOM_DISCHARGES_DROP", "drop"),
        ]
        drg_rules = [
            ("cost_avg_per_case", "drg", "MOM_DRG_AVG_COST_SPIKE", "spike"),
            ("drg_settled_balance", "drg", "MOM_DRG_BALANCE_DROP", "drop"),
        ]
        results: List[Tuple[Hi31AnomalyEvent, bool]] = []
        dept_id_int = int(dimension_id) if dimension_type == "department" else None
        prev_period = get_previous_period_label("month", period_label)

        def _evaluate_metric_rule(metric_id: str, domain: str, rule_code: str, direction: str, batch_arg: Optional[str]):
            try:
                comp = svc.compute_yoy_mom(
                    metric_id=metric_id,
                    period_type="month",
                    period_label=period_label,
                    dimension_type=dimension_type,
                    dimension_id=dimension_id,
                    data_batch_version=batch_arg,
                )
            except InvalidBatchVersionError:
                if domain == "drg" and batch_arg is None:
                    return  # DRG dataset absent in ops-only environments; skip cleanly
                raise
            if comp.get("status") != "ok":
                return
            cur = comp["current"]
            mom = comp["mom"]
            if cur["value_state"] not in (MetricValueState.VALID.value, MetricValueState.ZERO.value):
                return
            if not mom.get("supported") or mom.get("delta_pct") is None or mom.get("incomplete_warning"):
                return

            pct = Decimal(mom["delta_pct"])
            abs_pct = abs(pct)
            triggered = (pct <= -medium_threshold_pct) if direction == "drop" else (pct >= medium_threshold_pct)
            if not triggered:
                return

            severity = "high" if abs_pct >= high_threshold_pct else "medium"
            dkey = build_dedup_key(domain, rule_code, dimension_type, dimension_id, period_label)
            existing = self.db.query(Hi31AnomalyEvent).filter(Hi31AnomalyEvent.dedup_key == dkey).first()
            if existing is not None:
                results.append((existing, False))
                return

            prev_key = build_dedup_key(domain, rule_code, dimension_type, dimension_id, prev_period)
            prev_anom = self.db.query(Hi31AnomalyEvent).filter(Hi31AnomalyEvent.dedup_key == prev_key).first()
            consec = (prev_anom.consecutive_periods + 1) if prev_anom else 1
            parent_id = prev_anom.id if prev_anom else None

            evidence = {
                "metric_id": metric_id,
                "metric_name": comp["metric_name"],
                "source_caliber": comp["source_caliber"],
                "data_batch_version": comp["data_batch_version"],
                "current_value": cur["display_value"],
                "reference_period": mom["reference_period"],
                "reference_value": mom["reference_display"],
                "mom_delta_pct": mom["delta_pct_display"],
                "threshold_pct": str(high_threshold_pct if severity == "high" else medium_threshold_pct),
                "source_refs": [cur["snapshot_key"], mom["reference_snapshot_key"]],
            }
            now_utc = datetime.now(timezone.utc)
            row = Hi31AnomalyEvent(
                dedup_key=dkey,
                source_domain=domain,
                rule_code=rule_code,
                rule_version=ANOMALY_RULE_VERSION,
                severity=severity,
                entity_type=dimension_type,
                entity_id=dimension_id,
                department_id=dept_id_int,
                period_label=period_label,
                source_record_type="hi31_metric_snapshots",
                source_record_id=cur["snapshot_key"],
                parent_anomaly_id=parent_id,
                consecutive_periods=consec,
                status="open",
                evidence_json=json.dumps(evidence, ensure_ascii=False),
                audit_trail_json="[]",
                created_at=now_utc,
                updated_at=now_utc,
            )
            try:
                with self.db.begin_nested():
                    self.db.add(row)
                    self.db.flush()
                self.db.commit()
                self.db.refresh(row)
                results.append((row, True))
            except IntegrityError:
                self.db.rollback()
                again = self.db.query(Hi31AnomalyEvent).filter(Hi31AnomalyEvent.dedup_key == dkey).first()
                if again is not None:
                    results.append((again, False))
                else:
                    raise

        for mid, dom, rcode, direc in ops_rules:
            _evaluate_metric_rule(mid, dom, rcode, direc, data_batch_version)

        # DRG rules use default latest DRG batch unless caller did not force an ops-only batch
        for mid, dom, rcode, direc in drg_rules:
            _evaluate_metric_rule(mid, dom, rcode, direc, None)

        # Clinical compliance domain aggregation from hi3_compliance_alerts
        p_start, p_end = parse_period_bounds("month", period_label)
        dept_code_to_id = {d.code: d.id for d in self.db.query(Department).all()}
        cq = self.db.query(Hi3ComplianceAlert).filter(
            Hi3ComplianceAlert.review_status.in_(["pending_review", "confirmed_issue"]),
            Hi3ComplianceAlert.risk_level.in_(["high", "medium"]),
        )
        for alert in cq.all():
            created_d = alert.created_at.date() if alert.created_at else None
            if created_d and not (p_start <= created_d <= p_end):
                continue
            mapped_dept_id = dept_code_to_id.get(alert.department_code)
            if dept_id_int is not None and mapped_dept_id != dept_id_int:
                continue
            ent_type = "department" if mapped_dept_id is not None else "hospital"
            ent_id = str(mapped_dept_id) if mapped_dept_id is not None else "ALL"
            dkey = build_dedup_key("clinical_compliance", f"COMP_ALERT_{alert.id}", ent_type, ent_id, period_label)
            existing = self.db.query(Hi31AnomalyEvent).filter(Hi31AnomalyEvent.dedup_key == dkey).first()
            if existing is not None:
                results.append((existing, False))
                continue
            now_utc = datetime.now(timezone.utc)
            row = Hi31AnomalyEvent(
                dedup_key=dkey,
                source_domain="clinical_compliance",
                rule_code=f"COMPLIANCE_{alert.alert_type}",
                rule_version=ANOMALY_RULE_VERSION,
                severity=alert.risk_level,
                entity_type=ent_type,
                entity_id=ent_id,
                department_id=mapped_dept_id,
                period_label=period_label,
                source_record_type="hi3_compliance_alerts",
                source_record_id=str(alert.id),
                consecutive_periods=1,
                status="open",
                evidence_json=json.dumps(
                    {
                        "alert_id": alert.id,
                        "alert_code": alert.alert_code,
                        "alert_type": alert.alert_type,
                        "title": alert.title,
                        "basis_summary": alert.basis_summary,
                        "source_refs": [f"hi3_compliance_alerts:{alert.id}"],
                    },
                    ensure_ascii=False,
                ),
                audit_trail_json="[]",
                created_at=now_utc,
                updated_at=now_utc,
            )
            try:
                with self.db.begin_nested():
                    self.db.add(row)
                    self.db.flush()
                self.db.commit()
                self.db.refresh(row)
                results.append((row, True))
            except IntegrityError:
                self.db.rollback()
                again = self.db.query(Hi31AnomalyEvent).filter(Hi31AnomalyEvent.dedup_key == dkey).first()
                if again is not None:
                    results.append((again, False))
                else:
                    raise
        return results

    def list_anomalies(
        self,
        status: Optional[str] = None,
        severity: Optional[str] = None,
        source_domain: Optional[str] = None,
        period_label: Optional[str] = None,
        department_id: Optional[int] = None,
        limit: int = 100,
    ) -> List[Hi31AnomalyEvent]:
        q = self.db.query(Hi31AnomalyEvent)
        if status:
            q = q.filter(Hi31AnomalyEvent.status == status)
        if severity:
            q = q.filter(Hi31AnomalyEvent.severity == severity)
        if source_domain:
            q = q.filter(Hi31AnomalyEvent.source_domain == source_domain)
        if period_label:
            q = q.filter(Hi31AnomalyEvent.period_label == period_label)
        if department_id is not None:
            q = q.filter(Hi31AnomalyEvent.department_id == department_id)
        return q.order_by(Hi31AnomalyEvent.created_at.desc(), Hi31AnomalyEvent.id.desc()).limit(limit).all()

    def transition(
        self,
        anomaly_id: int,
        to_status: str,
        actor: str,
        reason: str = "",
        expected_status: Optional[str] = None,
        remediation_ref_id: Optional[str] = None,
    ) -> Hi31AnomalyEvent:
        """Atomically transition anomaly status with row lock (SELECT FOR UPDATE) and Append-Only audit trail."""
        q = self.db.query(Hi31AnomalyEvent).filter(Hi31AnomalyEvent.id == anomaly_id)
        # Use row-level lock on PostgreSQL (SQLite ignores FOR UPDATE)
        if self.db.bind is not None and self.db.bind.dialect.name == "postgresql":
            q = q.with_for_update()
        row = q.first()
        if row is None:
            raise KeyError(f"Anomaly event {anomaly_id} not found")

        if expected_status is not None and row.status != expected_status:
            raise AnomalyTransitionConflictError(
                f"Concurrent status conflict: expected '{expected_status}', actual '{row.status}'"
            )

        allowed = ALLOWED_TRANSITIONS.get(row.status, set())
        if to_status not in allowed:
            raise AnomalyTransitionConflictError(
                f"Illegal transition from '{row.status}' to '{to_status}'"
            )

        if to_status == "open" and not reason.strip():
            raise ValueError("重新打开异常事件必须填写 reopen_reason")

        prev_status = row.status
        now_utc = datetime.now(timezone.utc)
        trail = json.loads(row.audit_trail_json or "[]")
        entry = {
            "from_status": prev_status,
            "to_status": to_status,
            "actor": actor,
            "triggered_by": "system" if to_status == "auto_resolved" else "user",
            "reason": reason,
            "reopen_reason": reason if to_status == "open" else None,
            "auto_resolved_reason": reason if to_status == "auto_resolved" else None,
            "remediation_ref_id": remediation_ref_id,
            "at": now_utc.isoformat(),
        }
        trail.append(entry)  # Strictly Append-Only

        update_vals: Dict[str, Any] = {
            "status": to_status,
            "audit_trail_json": json.dumps(trail, ensure_ascii=False),
            "reviewed_by": actor,
            "updated_at": now_utc,
        }
        if reason:
            update_vals["review_note"] = reason
        if to_status in ("resolved", "auto_resolved"):
            update_vals["resolved_at"] = now_utc
        elif to_status == "open":
            update_vals["resolved_at"] = None

        # Atomic CAS update: prevents lost updates on both SQLite and PostgreSQL
        updated = (
            self.db.query(Hi31AnomalyEvent)
            .filter(Hi31AnomalyEvent.id == anomaly_id, Hi31AnomalyEvent.status == prev_status)
            .update(update_vals, synchronize_session=False)
        )
        if updated != 1:
            self.db.rollback()
            raise AnomalyTransitionConflictError(
                f"Concurrent status conflict: anomaly {anomaly_id} already transitioned from '{prev_status}'"
            )

        self.db.commit()
        self.db.expire_all()
        return self.db.query(Hi31AnomalyEvent).filter(Hi31AnomalyEvent.id == anomaly_id).first()
