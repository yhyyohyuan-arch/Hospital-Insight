"""HI 3.1 Stage 3: Deterministic Multi-Dimensional Attribution Engine (Bennet / Department / 8-Category)."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models.tables import Department
from app.modules.drg_intelligence.models import (
    DrgIntelCase,
    DrgIntelCaseGrouping,
    DrgIntelExpenseItem,
    DrgIntelGroup,
    DrgIntelSettlement,
)
from app.modules.hi31.metric_spec import MetricValueState, get_frozen_metric_spec
from app.modules.hi31.models import Hi31AttributionRun
from app.modules.hi31.snapshot_service import (
    D_HUNDRED,
    D_ZERO,
    MetricSnapshotService,
    parse_period_bounds,
    q2,
    q6,
    to_display_str,
    to_norm_str,
)

ALGO_VERSION = "attribution_v1.0_decimal"
CONSERVATION_TOL = Decimal("0.01")


def compute_bennet_drg_decomposition(
    base_groups: Dict[str, Tuple[int, Decimal]],
    target_groups: Dict[str, Tuple[int, Decimal]],
) -> Tuple[List[Dict[str, Any]], Decimal, Decimal, Decimal, Decimal]:
    """Pure Decimal Bennet symmetric decomposition with common-subset denominator + orthogonal new/disappeared groups.

    Args:
        base_groups: {drg_code: (case_count_0, total_cost_0)}
        target_groups: {drg_code: (case_count_1, total_cost_1)}

    Returns:
        (factors, base_total, target_total, expected_delta, independent_sum)
    """
    base_total = sum((v[1] for v in base_groups.values()), D_ZERO)
    target_total = sum((v[1] for v in target_groups.values()), D_ZERO)
    expected_delta = target_total - base_total

    common_keys = sorted(set(base_groups.keys()) & set(target_groups.keys()))
    new_keys = sorted(set(target_groups.keys()) - set(base_groups.keys()))
    gone_keys = sorted(set(base_groups.keys()) - set(target_groups.keys()))

    n_c0 = Decimal(sum(base_groups[k][0] for k in common_keys))
    n_c1 = Decimal(sum(target_groups[k][0] for k in common_keys))

    vol_eff = D_ZERO
    mix_eff = D_ZERO
    price_eff = D_ZERO

    if common_keys and n_c0 > D_ZERO and n_c1 > D_ZERO:
        c_bar0 = sum((base_groups[k][1] for k in common_keys), D_ZERO) / n_c0
        c_bar1 = sum((target_groups[k][1] for k in common_keys), D_ZERO) / n_c1
        vol_eff = (n_c1 - n_c0) * ((c_bar0 + c_bar1) / Decimal("2"))

        avg_n = (n_c0 + n_c1) / Decimal("2")
        for k in common_keys:
            n0, cost0 = Decimal(base_groups[k][0]), base_groups[k][1]
            n1, cost1 = Decimal(target_groups[k][0]), target_groups[k][1]
            s0, s1 = n0 / n_c0, n1 / n_c1
            c0, c1 = cost0 / n0, cost1 / n1
            mix_eff += avg_n * (s1 - s0) * ((c0 + c1) / Decimal("2"))
            price_eff += avg_n * ((s0 + s1) / Decimal("2")) * (c1 - c0)

    new_eff = sum((target_groups[k][1] for k in new_keys), D_ZERO)
    gone_eff = -sum((base_groups[k][1] for k in gone_keys), D_ZERO)

    raw_factors = [
        ("common_volume_effect", "共同病组病例量效应", "volume", vol_eff),
        ("common_mix_effect", "共同病组病例结构效应", "mix", mix_eff),
        ("common_price_effect", "共同病组组内次均费用效应", "price", price_eff),
        ("new_groups_effect", f"新增病组效应 ({len(new_keys)} 组)", "new_group", new_eff),
        ("disappeared_groups_effect", f"消失病组效应 ({len(gone_keys)} 组)", "disappeared_group", gone_eff),
    ]
    independent_sum = sum((f[3] for f in raw_factors), D_ZERO)

    factors: List[Dict[str, Any]] = []
    for fkey, label, etype, contrib in raw_factors:
        share = None
        if expected_delta != D_ZERO:
            share = to_display_str((contrib / expected_delta) * D_HUNDRED)
        factors.append({
            "factor_key": fkey,
            "label": label,
            "effect_type": etype,
            "contribution": to_norm_str(contrib),
            "contribution_display": to_display_str(contrib),
            "share_pct": share,
        })
    return factors, base_total, target_total, expected_delta, independent_sum


class AttributionService:
    """Deterministic Stage 3 Attribution Engine adhering to Stage 0.3 conservation & quality grades."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def run_attribution(
        self,
        metric_id: str,
        base_period: str,
        target_period: str,
        scope_type: str = "hospital",
        scope_id: str = "ALL",
        drill_dimension: str = "department",
        data_batch_version: Optional[str] = None,
    ) -> Hi31AttributionRun:
        spec = get_frozen_metric_spec(metric_id)
        if spec.attribution_eligibility in ("forbidden", "trend_only", "statistical_association_only"):
            raise ValueError(f"指标 '{metric_id}' 口径定义不支持多维归因 ({spec.attribution_eligibility})")

        snap_svc = MetricSnapshotService(self.db)
        base_snap, _ = snap_svc.generate_and_save_snapshot(
            metric_id=metric_id, period_type="month", period_label=base_period,
            dimension_type=scope_type, dimension_id=scope_id, data_batch_version=data_batch_version,
        )
        target_snap, _ = snap_svc.generate_and_save_snapshot(
            metric_id=metric_id, period_type="month", period_label=target_period,
            dimension_type=scope_type, dimension_id=scope_id, data_batch_version=data_batch_version,
        )

        refs = [
            {"period": base_period, "snapshot_key": base_snap.snapshot_key, "batch": base_snap.data_batch_version, "state": base_snap.value_state},
            {"period": target_period, "snapshot_key": target_snap.snapshot_key, "batch": target_snap.data_batch_version, "state": target_snap.value_state},
        ]

        # INCOMPLETE / MISSING / NULL_DENOM_ZERO inputs are strictly not_attributable
        bad_states = (MetricValueState.INCOMPLETE.value, MetricValueState.MISSING.value, MetricValueState.NULL_DENOM_ZERO.value)
        if base_snap.value_state in bad_states or target_snap.value_state in bad_states:
            return self._save_run(
                metric_id=metric_id,
                source_caliber=base_snap.source_caliber,
                base_period=base_period,
                target_period=target_period,
                scope_type=scope_type,
                scope_id=scope_id,
                drill_dimension=drill_dimension,
                base_val=Decimal(base_snap.metric_value) if base_snap.metric_value else None,
                target_val=Decimal(target_snap.metric_value) if target_snap.metric_value else None,
                total_delta=None,
                residual=None,
                attr_status="not_attributable",
                quality_grade="not_attributable",
                cons_status="passed",
                refs=refs,
                factors=[],
                validation={"reason": "输入快照存在 INCOMPLETE/MISSING/NULL_DENOM_ZERO，禁止作为正式归因输入"},
                validation_error=None,
            )

        base_val = Decimal(base_snap.metric_value)
        target_val = Decimal(target_snap.metric_value)
        expected_delta = target_val - base_val

        if drill_dimension == "department":
            if scope_type != "hospital":
                raise ValueError("按科室下钻归因仅支持全院范围 (scope_type='hospital')")
            if spec.additive_rule not in ("additive_sum_department", "additive_sum_department_or_drg"):
                raise ValueError(f"指标 '{metric_id}' 非科室可加性指标 ({spec.additive_rule})，禁止按科室直接累加")
            factors, ind_sum = self._drill_department_additive(
                snap_svc, metric_id, base_period, target_period, base_snap.data_batch_version, expected_delta
            )
        elif drill_dimension == "drg_group" and metric_id == "cost_total_actual":
            factors, ind_sum = self._drill_drg_bennet(
                base_period, target_period, scope_type, scope_id, base_snap.data_batch_version
            )
        elif drill_dimension == "expense_category" and metric_id in ("cost_total_actual", "cost_avg_per_case"):
            factors, ind_sum = self._drill_expense_categories(
                metric_id, base_period, target_period, scope_type, scope_id, base_snap.data_batch_version, expected_delta
            )
        else:
            raise ValueError(f"不支持的归因下钻组合: metric_id={metric_id}, drill_dimension={drill_dimension}")

        residual = expected_delta - ind_sum
        abs_err = abs(residual)
        cons_passed = abs_err <= CONSERVATION_TOL

        # Stage 0.3 legal (attribution_status, quality_grade) & total_delta == 0 priority branch
        if not cons_passed:
            attr_status, q_grade, cons_status = "failed", "not_attributable", "failed"
            q_ratio = None
            val_err = f"守恒校验失败：abs_error={to_norm_str(abs_err)} > {CONSERVATION_TOL}"
        elif expected_delta == D_ZERO:
            attr_status, q_grade, cons_status = "completed", "high_quality", "passed"
            q_ratio = "0.00"
            val_err = None
        else:
            ratio_pct = (abs_err / abs(expected_delta)) * D_HUNDRED
            q_ratio = to_display_str(ratio_pct)
            if ratio_pct <= Decimal("5.00"):
                attr_status, q_grade, cons_status = "completed", "high_quality", "passed"
            else:
                attr_status, q_grade, cons_status = "partial_attribution", "partial_attribution", "passed"
            val_err = None

        return self._save_run(
            metric_id=metric_id,
            source_caliber=base_snap.source_caliber,
            base_period=base_period,
            target_period=target_period,
            scope_type=scope_type,
            scope_id=scope_id,
            drill_dimension=drill_dimension,
            base_val=base_val,
            target_val=target_val,
            total_delta=expected_delta,
            residual=residual,
            attr_status=attr_status,
            quality_grade=q_grade,
            cons_status=cons_status,
            refs=refs,
            factors=factors,
            validation={
                "independent_sum": to_norm_str(ind_sum),
                "expected_delta": to_norm_str(expected_delta),
                "abs_error": to_norm_str(abs_err),
                "quality_ratio_pct": q_ratio,
            },
            validation_error=val_err,
        )

    def _drill_department_additive(
        self,
        snap_svc: MetricSnapshotService,
        metric_id: str,
        base_period: str,
        target_period: str,
        batch_version: str,
        expected_delta: Decimal,
    ) -> Tuple[List[Dict[str, Any]], Decimal]:
        depts = self.db.query(Department).order_by(Department.id.asc()).all()
        factors: List[Dict[str, Any]] = []
        ind_sum = D_ZERO
        for d in depts:
            s0, _ = snap_svc.generate_and_save_snapshot(
                metric_id=metric_id, period_type="month", period_label=base_period,
                dimension_type="department", dimension_id=str(d.id), data_batch_version=batch_version,
            )
            s1, _ = snap_svc.generate_and_save_snapshot(
                metric_id=metric_id, period_type="month", period_label=target_period,
                dimension_type="department", dimension_id=str(d.id), data_batch_version=batch_version,
            )
            v0 = Decimal(s0.metric_value) if s0.metric_value is not None else D_ZERO
            v1 = Decimal(s1.metric_value) if s1.metric_value is not None else D_ZERO
            delta = v1 - v0
            if v0 == D_ZERO and v1 == D_ZERO:
                continue
            ind_sum += delta
            share = to_display_str((delta / expected_delta) * D_HUNDRED) if expected_delta != D_ZERO else None
            factors.append({
                "factor_key": f"dept_{d.id}",
                "label": d.name,
                "effect_type": "additive_department",
                "contribution": to_norm_str(delta),
                "contribution_display": to_display_str(delta),
                "share_pct": share,
            })
        factors.sort(key=lambda x: abs(Decimal(x["contribution"])), reverse=True)
        return factors, ind_sum

    def _load_drg_group_totals(
        self, period_label: str, scope_type: str, scope_id: str, batch_label: str
    ) -> Dict[str, Tuple[int, Decimal]]:
        src, ver = batch_label.split(":", 1)
        p_start, p_end = parse_period_bounds("month", period_label)
        q = (
            self.db.query(DrgIntelCase.id, DrgIntelGroup.drg_code)
            .join(DrgIntelCaseGrouping, DrgIntelCaseGrouping.case_id == DrgIntelCase.id)
            .join(DrgIntelGroup, DrgIntelGroup.id == DrgIntelCaseGrouping.drg_group_id)
            .filter(
                DrgIntelCase.source_dataset == src,
                DrgIntelCase.data_version == ver,
                DrgIntelCase.discharge_date >= p_start,
                DrgIntelCase.discharge_date <= p_end,
                DrgIntelCaseGrouping.is_current == True,  # noqa: E712
            )
        )
        if scope_type == "department":
            q = q.filter(DrgIntelCase.department_id == int(scope_id))
        case_group = {cid: gcode for cid, gcode in q.all()}
        if not case_group:
            return {}
        items = (
            self.db.query(DrgIntelExpenseItem)
            .filter(
                DrgIntelExpenseItem.case_id.in_(list(case_group.keys())),
                DrgIntelExpenseItem.source_dataset == src,
                DrgIntelExpenseItem.data_version == ver,
            )
            .all()
        )
        by_group_cost: Dict[str, Decimal] = {}
        by_group_cases: Dict[str, set[int]] = {}
        for item in items:
            g = case_group[item.case_id]
            by_group_cost[g] = by_group_cost.get(g, D_ZERO) + Decimal(str(item.raw_amount))
            by_group_cases.setdefault(g, set()).add(item.case_id)
        return {g: (len(cids), by_group_cost[g]) for g, cids in by_group_cases.items() if len(cids) > 0}

    def _drill_drg_bennet(
        self, base_period: str, target_period: str, scope_type: str, scope_id: str, batch_label: str
    ) -> Tuple[List[Dict[str, Any]], Decimal]:
        g0 = self._load_drg_group_totals(base_period, scope_type, scope_id, batch_label)
        g1 = self._load_drg_group_totals(target_period, scope_type, scope_id, batch_label)
        factors, _, _, _, ind_sum = compute_bennet_drg_decomposition(g0, g1)
        return factors, ind_sum

    def _load_category_costs(
        self, period_label: str, scope_type: str, scope_id: str, batch_label: str
    ) -> Tuple[int, Dict[str, Decimal]]:
        src, ver = batch_label.split(":", 1)
        p_start, p_end = parse_period_bounds("month", period_label)
        q = self.db.query(DrgIntelCase.id).filter(
            DrgIntelCase.source_dataset == src,
            DrgIntelCase.data_version == ver,
            DrgIntelCase.discharge_date >= p_start,
            DrgIntelCase.discharge_date <= p_end,
        )
        if scope_type == "department":
            q = q.filter(DrgIntelCase.department_id == int(scope_id))
        cids = [r[0] for r in q.all()]
        if not cids:
            return 0, {}
        valid_case_cnt = (
            self.db.query(DrgIntelSettlement)
            .filter(
                DrgIntelSettlement.case_id.in_(cids),
                DrgIntelSettlement.source_dataset == src,
                DrgIntelSettlement.data_version == ver,
                DrgIntelSettlement.actual_total_cost.isnot(None),
            )
            .count()
        )
        items = (
            self.db.query(DrgIntelExpenseItem)
            .filter(
                DrgIntelExpenseItem.case_id.in_(cids),
                DrgIntelExpenseItem.source_dataset == src,
                DrgIntelExpenseItem.data_version == ver,
            )
            .all()
        )
        cat_sums: Dict[str, Decimal] = {}
        for i in items:
            cat_sums[i.standard_category] = cat_sums.get(i.standard_category, D_ZERO) + Decimal(str(i.raw_amount))
        return valid_case_cnt, cat_sums

    def _drill_expense_categories(
        self,
        metric_id: str,
        base_period: str,
        target_period: str,
        scope_type: str,
        scope_id: str,
        batch_label: str,
        expected_delta: Decimal,
    ) -> Tuple[List[Dict[str, Any]], Decimal]:
        n0, c0 = self._load_category_costs(base_period, scope_type, scope_id, batch_label)
        n1, c1 = self._load_category_costs(target_period, scope_type, scope_id, batch_label)
        all_cats = sorted(set(c0.keys()) | set(c1.keys()))
        factors: List[Dict[str, Any]] = []
        ind_sum = D_ZERO
        for cat in all_cats:
            v0 = c0.get(cat, D_ZERO)
            v1 = c1.get(cat, D_ZERO)
            if metric_id == "cost_avg_per_case":
                v0 = (v0 / Decimal(n0)) if n0 > 0 else D_ZERO
                v1 = (v1 / Decimal(n1)) if n1 > 0 else D_ZERO
            delta = v1 - v0
            ind_sum += delta
            share = to_display_str((delta / expected_delta) * D_HUNDRED) if expected_delta != D_ZERO else None
            factors.append({
                "factor_key": f"cat_{cat}",
                "label": cat,
                "effect_type": "expense_category",
                "contribution": to_norm_str(delta),
                "contribution_display": to_display_str(delta),
                "share_pct": share,
            })
        factors.sort(key=lambda x: abs(Decimal(x["contribution"])), reverse=True)
        return factors, ind_sum

    def _save_run(
        self,
        metric_id: str,
        source_caliber: str,
        base_period: str,
        target_period: str,
        scope_type: str,
        scope_id: str,
        drill_dimension: str,
        base_val: Optional[Decimal],
        target_val: Optional[Decimal],
        total_delta: Optional[Decimal],
        residual: Optional[Decimal],
        attr_status: str,
        quality_grade: str,
        cons_status: str,
        refs: List[Dict[str, Any]],
        factors: List[Dict[str, Any]],
        validation: Dict[str, Any],
        validation_error: Optional[str],
    ) -> Hi31AttributionRun:
        now_utc = datetime.now(timezone.utc)
        row = Hi31AttributionRun(
            run_code=f"ATTR-{uuid.uuid4().hex[:12].upper()}",
            metric_id=metric_id,
            source_caliber=source_caliber,
            algorithm_version=ALGO_VERSION,
            base_period=base_period,
            target_period=target_period,
            scope_type=scope_type,
            scope_id=scope_id,
            drill_dimension=drill_dimension,
            base_value=to_norm_str(base_val),
            target_value=to_norm_str(target_val),
            total_delta=to_norm_str(total_delta),
            residual_value=to_norm_str(residual),
            attribution_status=attr_status,
            quality_grade=quality_grade,
            conservation_status=cons_status,
            input_snapshot_refs_json=json.dumps(refs, ensure_ascii=False),
            factors_json=json.dumps(factors, ensure_ascii=False),
            validation_result_json=json.dumps(validation, ensure_ascii=False),
            validation_error=validation_error,
            created_at=now_utc,
            updated_at=now_utc,
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row
