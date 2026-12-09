"""HI 3.1 Stage 1: Unified MetricSnapshotService and YoY/MoM calculation engine."""

from __future__ import annotations

import calendar
import hashlib
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.tables import DailyOperationalRecord, DataBatch
from app.modules.drg_intelligence.models import (
    DrgIntelCase,
    DrgIntelCaseGrouping,
    DrgIntelClinicalProfile,
    DrgIntelExpenseCategory,
    DrgIntelExpenseItem,
    DrgIntelGroup,
    DrgIntelSettlement,
)
from app.modules.hi31.metric_spec import (
    CALC_RULE_VERSION,
    CrossCaliberError,
    FrozenMetricSpec,
    InvalidBatchVersionError,
    MetricValueState,
    SourceCaliber,
    UnsupportedMetricInStage1Error,
    assert_same_caliber,
    get_frozen_metric_spec,
    validate_calc_rule_version,
)
from app.modules.hi31.models import Hi31MetricSnapshot

SIX_PLACES = Decimal("0.000001")
TWO_PLACES = Decimal("0.01")
D_ZERO = Decimal("0")
D_HUNDRED = Decimal("100")

# Per-metric required fields on DailyOperationalRecord for caliber_ops_daily
OPS_REQUIRED_FIELDS: Dict[str, Tuple[str, ...]] = {
    "hosp_medical_revenue": ("medical_revenue",),
    "hosp_operating_balance": ("medical_revenue", "medical_expense"),
    "hosp_outpatient_visits": ("outpatient_visits",),
    "hosp_discharges": ("discharges",),
    "hosp_bed_occupancy_rate": ("occupied_bed_days", "open_bed_days"),
}


def _d(val: Any) -> Decimal:
    if isinstance(val, Decimal):
        return val
    return Decimal(str(val))


def q6(val: Optional[Decimal]) -> Optional[Decimal]:
    if val is None:
        return None
    return val.quantize(SIX_PLACES, rounding=ROUND_HALF_UP)


def q2(val: Optional[Decimal]) -> Optional[Decimal]:
    if val is None:
        return None
    return val.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def to_norm_str(val: Optional[Decimal]) -> Optional[str]:
    if val is None:
        return None
    return format(q6(val), "f")


def to_display_str(val: Optional[Decimal]) -> Optional[str]:
    if val is None:
        return None
    return format(q2(val), "f")


def parse_period_bounds(period_type: str, period_label: str) -> Tuple[date, date]:
    if period_type == "month":
        parts = period_label.split("-")
        if len(parts) != 2:
            raise ValueError(f"Invalid month period_label: {period_label}")
        y, m = int(parts[0]), int(parts[1])
        last_day = calendar.monthrange(y, m)[1]
        return date(y, m, 1), date(y, m, last_day)
    if period_type == "quarter":
        parts = period_label.split("-Q")
        if len(parts) != 2:
            raise ValueError(f"Invalid quarter period_label: {period_label}")
        y, q = int(parts[0]), int(parts[1])
        if q not in (1, 2, 3, 4):
            raise ValueError(f"Invalid quarter number in {period_label}")
        start_m = (q - 1) * 3 + 1
        end_m = start_m + 2
        return date(y, start_m, 1), date(y, end_m, calendar.monthrange(y, end_m)[1])
    if period_type == "year":
        y = int(period_label)
        return date(y, 1, 1), date(y, 12, 31)
    raise ValueError(f"Unsupported period_type for Stage 1: {period_type}")


def get_previous_period_label(period_type: str, period_label: str) -> str:
    """Return t-1 period_label for MoM / sequential comparison."""
    if period_type == "month":
        y, m = int(period_label[:4]), int(period_label[5:7])
        py, pm = (y - 1, 12) if m == 1 else (y, m - 1)
        return f"{py:04d}-{pm:02d}"
    if period_type == "quarter":
        y, q = int(period_label[:4]), int(period_label[6:])
        py, pq = (y - 1, 4) if q == 1 else (y, q - 1)
        return f"{py:04d}-Q{pq}"
    if period_type == "year":
        return f"{int(period_label) - 1:04d}"
    raise ValueError(f"Unsupported period_type: {period_type}")


def get_yoy_period_label(period_type: str, period_label: str) -> str:
    """Return t-12 (same period last year) period_label for YoY comparison."""
    if period_type == "month":
        y, m = int(period_label[:4]), int(period_label[5:7])
        return f"{y - 1:04d}-{m:02d}"
    if period_type == "quarter":
        y, q = int(period_label[:4]), int(period_label[6:])
        return f"{y - 1:04d}-Q{q}"
    if period_type == "year":
        return f"{int(period_label) - 1:04d}"
    raise ValueError(f"Unsupported period_type: {period_type}")


def build_snapshot_key(
    metric_id: str,
    metric_def_version: str,
    source_caliber: str,
    period_type: str,
    period_label: str,
    dimension_type: str,
    dimension_id: str,
    data_batch_version: str,
    calc_rule_version: str,
) -> str:
    raw = "|".join([
        metric_id,
        metric_def_version,
        source_caliber,
        period_type,
        period_label,
        dimension_type,
        dimension_id,
        data_batch_version,
        calc_rule_version,
    ])
    if len(raw) <= 128:
        return raw
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
    prefix = f"{metric_id}|{period_label}|{dimension_id}|"
    return f"{prefix[:103]}#{digest}"


def compute_period_delta(
    current_val: Optional[Decimal],
    reference_val: Optional[Decimal],
) -> Tuple[Optional[Decimal], Optional[Decimal]]:
    """Pure Decimal delta & delta_pct: (V_t - V_ref) / abs(V_ref) * 100.

    Returns (delta_q6, delta_pct_q6). If either value is None, delta is None.
    If reference_val == 0 or either is None, delta_pct is None (never inf/NaN).
    """
    if current_val is None or reference_val is None:
        return None, None
    delta = q6(current_val - reference_val)
    if reference_val == D_ZERO:
        return delta, None
    pct = q6(((current_val - reference_val) / abs(reference_val)) * D_HUNDRED)
    return delta, pct


@dataclass(frozen=True)
class ComputedMetric:
    numerator: Optional[Decimal]
    denominator: Optional[Decimal]
    metric_value: Optional[Decimal]
    value_state: MetricValueState
    incomplete_reason: Optional[str] = None


class MetricSnapshotService:
    """Unified Stage 1 metric computation, idempotent snapshot persistence, and YoY/MoM service."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def _resolve_caliber(self, spec: FrozenMetricSpec, source_caliber: Optional[str]) -> SourceCaliber:
        if source_caliber is None:
            return spec.source_caliber
        try:
            cal = SourceCaliber(source_caliber)
        except ValueError as exc:
            raise CrossCaliberError(f"Unknown source_caliber: {source_caliber}") from exc
        if cal not in spec.allowed_calibers:
            raise CrossCaliberError(
                f"Metric '{spec.metric_id}' does not allow source_caliber='{cal.value}'; "
                f"allowed={[c.value for c in spec.allowed_calibers]}"
            )
        return cal

    def _resolve_ops_batch(self, data_batch_version: Optional[str]) -> Tuple[int, str]:
        """Resolve data_batch_version to (DataBatch.id, DataBatch.batch_code).

        Never silently falls back to all batches when an unknown batch is specified.
        """
        if data_batch_version is None or data_batch_version == "latest":
            ops_batch_ids = self.db.query(DailyOperationalRecord.batch_id).distinct()
            batch = (
                self.db.query(DataBatch)
                .filter(DataBatch.id.in_(ops_batch_ids))
                .order_by(DataBatch.created_at.desc(), DataBatch.id.desc())
                .first()
            )
            if batch is None:
                batch = (
                    self.db.query(DataBatch)
                    .order_by(DataBatch.created_at.desc(), DataBatch.id.desc())
                    .first()
                )
            if batch is None:
                raise InvalidBatchVersionError("不存在可用的经营日报数据批次 (data_batches 为空)")
            return batch.id, batch.batch_code

        batch = self.db.query(DataBatch).filter(DataBatch.batch_code == data_batch_version).first()
        if batch is None:
            raise InvalidBatchVersionError(f"无法识别或不存在的经营日报数据批次: '{data_batch_version}'")
        return batch.id, batch.batch_code

    def _resolve_drg_batch(self, data_batch_version: Optional[str]) -> Tuple[str, str, str]:
        """Resolve DRG batch to (source_dataset, data_version, canonical_batch_label).

        DRG tables (drg_intel_cases) use (source_dataset, data_version) rather than DataBatch.id.
        Canonical label format: '<source_dataset>:<data_version>'.
        """
        if data_batch_version is None or data_batch_version == "latest":
            row = (
                self.db.query(DrgIntelCase.source_dataset, DrgIntelCase.data_version)
                .order_by(DrgIntelCase.created_at.desc(), DrgIntelCase.id.desc())
                .first()
            )
            if row is None:
                raise InvalidBatchVersionError("不存在可用的 DRG 数据批次 (drg_intel_cases 为空)")
            src, ver = row[0], row[1]
            return src, ver, f"{src}:{ver}"

        if ":" in data_batch_version:
            src, ver = data_batch_version.split(":", 1)
            row = (
                self.db.query(DrgIntelCase.source_dataset, DrgIntelCase.data_version)
                .filter(DrgIntelCase.source_dataset == src, DrgIntelCase.data_version == ver)
                .first()
            )
            if row is None:
                raise InvalidBatchVersionError(f"无法识别或不存在的 DRG 数据批次: '{data_batch_version}'")
            return row[0], row[1], f"{row[0]}:{row[1]}"

        # Allow matching by exact source_dataset or data_version only if unambiguous
        matches = (
            self.db.query(DrgIntelCase.source_dataset, DrgIntelCase.data_version)
            .filter(
                (DrgIntelCase.source_dataset == data_batch_version)
                | (DrgIntelCase.data_version == data_batch_version)
            )
            .distinct()
            .all()
        )
        if not matches:
            raise InvalidBatchVersionError(f"无法识别或不存在的 DRG 数据批次: '{data_batch_version}'")
        if len(matches) > 1:
            raise InvalidBatchVersionError(
                f"DRG 批次标识 '{data_batch_version}' 匹配多个数据集，请使用 '<source_dataset>:<data_version>' 精确指定"
            )
        src, ver = matches[0][0], matches[0][1]
        return src, ver, f"{src}:{ver}"

    def compute_metric(
        self,
        metric_id: str,
        period_type: str,
        period_label: str,
        dimension_type: str = "hospital",
        dimension_id: str = "ALL",
        source_caliber: Optional[str] = None,
        data_batch_version: Optional[str] = None,
        calc_rule_version: str = CALC_RULE_VERSION,
    ) -> Tuple[FrozenMetricSpec, SourceCaliber, str, date, date, ComputedMetric]:
        validate_calc_rule_version(calc_rule_version)
        spec = get_frozen_metric_spec(metric_id)
        if not spec.stage1_computable:
            raise UnsupportedMetricInStage1Error(
                metric_id=metric_id,
                reason=spec.stage1_unsupported_reason or "Not supported in Stage 1",
            )
        cal = self._resolve_caliber(spec, source_caliber)
        p_start, p_end = parse_period_bounds(period_type, period_label)

        if cal == SourceCaliber.CALIBER_OPS_DAILY:
            batch_id, resolved_batch = self._resolve_ops_batch(data_batch_version)
            computed = self._compute_ops_daily(spec, batch_id, p_start, p_end, dimension_type, dimension_id)
        elif cal == SourceCaliber.CALIBER_DRG_SETTLEMENT:
            src, ver, resolved_batch = self._resolve_drg_batch(data_batch_version)
            computed = self._compute_drg_settlement(spec, src, ver, p_start, p_end, dimension_type, dimension_id)
        else:
            raise UnsupportedMetricInStage1Error(metric_id, f"Caliber '{cal.value}' is not supported in Stage 1")
        return spec, cal, resolved_batch, p_start, p_end, computed

    def _compute_ops_daily(
        self,
        spec: FrozenMetricSpec,
        batch_id: int,
        p_start: date,
        p_end: date,
        dimension_type: str,
        dimension_id: str,
    ) -> ComputedMetric:
        """Strictly reads ONLY daily_operational_records filtered by batch_id."""
        q = self.db.query(DailyOperationalRecord).filter(
            DailyOperationalRecord.batch_id == batch_id,
            DailyOperationalRecord.record_date >= p_start,
            DailyOperationalRecord.record_date <= p_end,
        )
        if dimension_type == "department":
            q = q.filter(DailyOperationalRecord.department_id == int(dimension_id))
        elif dimension_type != "hospital":
            raise ValueError(f"Unsupported dimension_type for caliber_ops_daily: {dimension_type}")

        rows: List[DailyOperationalRecord] = q.all()
        if not rows:
            return ComputedMetric(None, None, None, MetricValueState.MISSING)

        mid = spec.metric_id
        reasons: List[str] = []

        # 1. Period day coverage check
        expected_days = (p_end - p_start).days + 1
        covered_days = len({r.record_date for r in rows})
        if covered_days < expected_days:
            reasons.append(f"周期天数不完整：覆盖 {covered_days}/{expected_days} 天")

        # 2. Per-metric required field NULL check
        # Priority: records exist + any/all required fields NULL -> INCOMPLETE (NEVER MISSING)
        req_fields = OPS_REQUIRED_FIELDS.get(mid, ())
        all_null_required = False
        for field_name in req_fields:
            null_cnt = sum(1 for r in rows if getattr(r, field_name) is None)
            if null_cnt == len(rows):
                all_null_required = True
                reasons.append(f"必需字段 {field_name} 全部缺失（{null_cnt}/{len(rows)} 条记录为 NULL）")
            elif null_cnt > 0:
                reasons.append(f"必需字段 {field_name} 存在缺失（{null_cnt}/{len(rows)} 条记录为 NULL）")

        is_incomplete = len(reasons) > 0
        incomplete_reason = "；".join(reasons) if reasons else None

        if all_null_required:
            return ComputedMetric(None, None, None, MetricValueState.INCOMPLETE, incomplete_reason)

        if mid == "hosp_medical_revenue":
            vals = [_d(r.medical_revenue) for r in rows if r.medical_revenue is not None]
            total = q6(sum(vals, D_ZERO))
            return ComputedMetric(total, Decimal("1"), total, self._classify_scalar(total, is_incomplete), incomplete_reason)

        if mid == "hosp_operating_balance":
            rev_vals = [_d(r.medical_revenue) for r in rows if r.medical_revenue is not None]
            exp_vals = [_d(r.medical_expense) for r in rows if r.medical_expense is not None]
            total = q6(sum(rev_vals, D_ZERO) - sum(exp_vals, D_ZERO))
            return ComputedMetric(total, Decimal("1"), total, self._classify_scalar(total, is_incomplete), incomplete_reason)

        if mid == "hosp_outpatient_visits":
            vals = [_d(r.outpatient_visits) for r in rows if r.outpatient_visits is not None]
            total = q6(sum(vals, D_ZERO))
            return ComputedMetric(total, Decimal("1"), total, self._classify_scalar(total, is_incomplete), incomplete_reason)

        if mid == "hosp_discharges":
            vals = [_d(r.discharges) for r in rows if r.discharges is not None]
            total = q6(sum(vals, D_ZERO))
            return ComputedMetric(total, Decimal("1"), total, self._classify_scalar(total, is_incomplete), incomplete_reason)

        if mid == "hosp_bed_occupancy_rate":
            occ_vals = [_d(r.occupied_bed_days) for r in rows if r.occupied_bed_days is not None]
            open_vals = [_d(r.open_bed_days) for r in rows if r.open_bed_days is not None]
            num = q6(sum(occ_vals, D_ZERO))
            den = q6(sum(open_vals, D_ZERO))
            # Priority: INCOMPLETE beats NULL_DENOM_ZERO when data is incomplete
            if den == D_ZERO:
                if is_incomplete:
                    return ComputedMetric(num, den, None, MetricValueState.INCOMPLETE, incomplete_reason)
                return ComputedMetric(num, den, None, MetricValueState.NULL_DENOM_ZERO, None)
            val = q6((num / den) * D_HUNDRED)
            return ComputedMetric(num, den, val, self._classify_scalar(val, is_incomplete), incomplete_reason)

        raise UnsupportedMetricInStage1Error(mid, "Not implemented for caliber_ops_daily")

    def _compute_drg_settlement(
        self,
        spec: FrozenMetricSpec,
        source_dataset: str,
        data_version: str,
        p_start: date,
        p_end: date,
        dimension_type: str,
        dimension_id: str,
    ) -> ComputedMetric:
        """Strictly reads ONLY drg_intel_* tables filtered by (source_dataset, data_version)."""
        mid = spec.metric_id

        # Strict dimension validation for cost_category_share_pct: never return 100% for non-category dimensions
        if mid == "cost_category_share_pct":
            if dimension_type != "expense_category":
                raise ValueError(
                    f"指标 cost_category_share_pct 仅支持 dimension_type='expense_category'，"
                    f"不支持 '{dimension_type}'（禁止返回 total_cost/total_cost=100%）"
                )
            cat_row = (
                self.db.query(DrgIntelExpenseCategory)
                .filter(
                    (DrgIntelExpenseCategory.level1_name == dimension_id)
                    | (DrgIntelExpenseCategory.code == dimension_id)
                )
                .first()
            )
            if cat_row is None:
                raise ValueError(f"未知的费用类别: '{dimension_id}'")
            target_category_name = cat_row.level1_name
        else:
            target_category_name = dimension_id

        q = self.db.query(DrgIntelCase).filter(
            DrgIntelCase.source_dataset == source_dataset,
            DrgIntelCase.data_version == data_version,
            DrgIntelCase.discharge_date >= p_start,
            DrgIntelCase.discharge_date <= p_end,
        )
        if dimension_type == "department":
            q = q.filter(DrgIntelCase.department_id == int(dimension_id))
        elif dimension_type == "drg_group":
            q = (
                q.join(DrgIntelCaseGrouping, DrgIntelCaseGrouping.case_id == DrgIntelCase.id)
                .join(DrgIntelGroup, DrgIntelGroup.id == DrgIntelCaseGrouping.drg_group_id)
                .filter(DrgIntelCaseGrouping.is_current == True, DrgIntelGroup.drg_code == dimension_id)  # noqa: E712
            )
        elif dimension_type not in ("hospital", "expense_category"):
            raise ValueError(f"Unsupported dimension_type for caliber_drg_settlement: {dimension_type}")

        cases: List[DrgIntelCase] = q.all()
        if not cases:
            return ComputedMetric(None, None, None, MetricValueState.MISSING)

        case_ids = [c.id for c in cases]

        if mid in ("hosp_discharges", "dept_case_volume"):
            cnt = Decimal(len(set(case_ids)))
            return ComputedMetric(cnt, Decimal("1"), q6(cnt), self._classify_scalar(cnt, False))

        if mid == "hosp_avg_los":
            invalid_los = [c for c in cases if c.los_days is None or c.los_days < 0]
            valid_cases = [c for c in cases if c.los_days is not None and c.los_days >= 0]
            if not valid_cases:
                return ComputedMetric(
                    None, Decimal("0"), None, MetricValueState.INCOMPLETE,
                    f"C1 阻断：{len(cases)}/{len(cases)} 例住院日缺失或异常",
                )
            is_inc = len(invalid_los) > 0
            reason = f"C1 阻断：{len(invalid_los)}/{len(cases)} 例住院日缺失或异常" if is_inc else None
            num = q6(sum((_d(c.los_days) for c in valid_cases), D_ZERO))
            den = Decimal(len(valid_cases))
            val = q6(num / den)
            return ComputedMetric(num, den, val, self._classify_scalar(val, is_inc), reason)

        if mid == "cost_total_actual":
            if dimension_type == "expense_category":
                cat_row = (
                    self.db.query(DrgIntelExpenseCategory)
                    .filter(
                        (DrgIntelExpenseCategory.level1_name == dimension_id)
                        | (DrgIntelExpenseCategory.code == dimension_id)
                    )
                    .first()
                )
                if cat_row is None:
                    raise ValueError(f"未知的费用类别: '{dimension_id}'")
                target_category_name = cat_row.level1_name

            other_cat_ids = {
                c.id
                for c in self.db.query(DrgIntelExpenseCategory)
                .filter(DrgIntelExpenseCategory.is_unclassified_bucket == True)  # noqa: E712
                .all()
            }
            # Batch-isolated child query on DrgIntelExpenseItem(source_dataset, data_version)
            all_batch_items = (
                self.db.query(DrgIntelExpenseItem)
                .filter(
                    DrgIntelExpenseItem.case_id.in_(case_ids),
                    DrgIntelExpenseItem.source_dataset == source_dataset,
                    DrgIntelExpenseItem.data_version == data_version,
                )
                .all()
            )
            if not all_batch_items:
                return ComputedMetric(
                    None, None, None, MetricValueState.INCOMPLETE,
                    f"C1 阻断：{len(case_ids)} 例病例均缺失对应批次费用明细",
                )
            unmapped_cnt = sum(1 for i in all_batch_items if i.is_unclassified and i.category_id not in other_cat_ids)
            is_inc = unmapped_cnt > 0
            reason = f"C1 阻断：存在 {unmapped_cnt} 条未映射费用明细（非 CAT_OTHER）" if is_inc else None

            if dimension_type == "expense_category":
                items = [i for i in all_batch_items if i.standard_category == target_category_name]
            else:
                items = all_batch_items
            total = q6(sum((_d(i.raw_amount) for i in items), D_ZERO))
            return ComputedMetric(total, Decimal("1"), total, self._classify_scalar(total, is_inc), reason)

        if mid == "cost_avg_per_case":
            # Batch-isolated child query on DrgIntelSettlement(source_dataset, data_version)
            settlements = (
                self.db.query(DrgIntelSettlement)
                .filter(
                    DrgIntelSettlement.case_id.in_(case_ids),
                    DrgIntelSettlement.source_dataset == source_dataset,
                    DrgIntelSettlement.data_version == data_version,
                )
                .all()
            )
            valid_settlements = [s for s in settlements if s.actual_total_cost is not None]
            if not valid_settlements:
                return ComputedMetric(
                    None, Decimal("0"), None, MetricValueState.INCOMPLETE,
                    f"C1 阻断：{len(case_ids)}/{len(case_ids)} 例缺失实际总费用结算记录",
                )
            missing_cnt = len(case_ids) - len(valid_settlements)
            is_inc = missing_cnt > 0
            reason = f"C1 阻断：{missing_cnt}/{len(case_ids)} 例缺失实际总费用结算记录" if is_inc else None
            num = q6(sum((_d(s.actual_total_cost) for s in valid_settlements), D_ZERO))
            den = Decimal(len(valid_settlements))
            val = q6(num / den)
            return ComputedMetric(num, den, val, self._classify_scalar(val, is_inc), reason)

        if mid == "cost_category_share_pct":
            other_cat_ids = {
                c.id
                for c in self.db.query(DrgIntelExpenseCategory)
                .filter(DrgIntelExpenseCategory.is_unclassified_bucket == True)  # noqa: E712
                .all()
            }
            all_items = (
                self.db.query(DrgIntelExpenseItem)
                .filter(
                    DrgIntelExpenseItem.case_id.in_(case_ids),
                    DrgIntelExpenseItem.source_dataset == source_dataset,
                    DrgIntelExpenseItem.data_version == data_version,
                )
                .all()
            )
            if not all_items:
                return ComputedMetric(
                    None, None, None, MetricValueState.INCOMPLETE,
                    f"C1 阻断：{len(case_ids)} 例病例均缺失对应批次费用明细",
                )
            unmapped_cnt = sum(1 for i in all_items if i.is_unclassified and i.category_id not in other_cat_ids)
            is_inc = unmapped_cnt > 0
            reason = f"C1 阻断：存在 {unmapped_cnt} 条未映射费用明细（非 CAT_OTHER）" if is_inc else None
            total_cost = q6(sum((_d(i.raw_amount) for i in all_items), D_ZERO))
            if total_cost == D_ZERO:
                if is_inc:
                    return ComputedMetric(D_ZERO, total_cost, None, MetricValueState.INCOMPLETE, reason)
                return ComputedMetric(D_ZERO, total_cost, None, MetricValueState.NULL_DENOM_ZERO, None)
            cat_amt = q6(sum((_d(i.raw_amount) for i in all_items if i.standard_category == target_category_name), D_ZERO))
            val = q6((cat_amt / total_cost) * D_HUNDRED)
            return ComputedMetric(cat_amt, total_cost, val, self._classify_scalar(val, is_inc), reason)

        if mid == "drg_settled_balance":
            settlements = (
                self.db.query(DrgIntelSettlement)
                .filter(
                    DrgIntelSettlement.case_id.in_(case_ids),
                    DrgIntelSettlement.source_dataset == source_dataset,
                    DrgIntelSettlement.data_version == data_version,
                )
                .all()
            )
            valid_settled = [
                s for s in settlements
                if s.settlement_status == "settled" and s.drg_payable is not None and s.actual_total_cost is not None
            ]
            if not valid_settled:
                return ComputedMetric(
                    None, Decimal("0"), None, MetricValueState.INCOMPLETE,
                    f"C1 阻断：{len(case_ids)}/{len(case_ids)} 例未结算或缺失拨付/实际费用",
                )
            blocked_cnt = len(case_ids) - len(valid_settled)
            is_inc = blocked_cnt > 0
            reason = f"C1 阻断：{blocked_cnt}/{len(case_ids)} 例未结算或缺失拨付/实际费用" if is_inc else None
            total = q6(sum((_d(s.drg_payable) - _d(s.actual_total_cost) for s in valid_settled), D_ZERO))
            return ComputedMetric(total, Decimal(len(valid_settled)), total, self._classify_scalar(total, is_inc), reason)

        if mid == "drg_high_complexity_ratio_pct":
            # Note: DrgIntelClinicalProfile has no batch columns; scoped strictly by FK case_id -> DrgIntelCase.id
            profiles = (
                self.db.query(DrgIntelClinicalProfile)
                .filter(DrgIntelClinicalProfile.case_id.in_(case_ids))
                .all()
            )
            high_cnt = 0
            known_cnt = 0
            for p in profiles:
                tier = (p.severity_tier or "").strip().lower()
                if tier in ("high", "medium", "low"):
                    known_cnt += 1
                    if tier == "high":
                        high_cnt += 1
            if known_cnt == 0:
                return ComputedMetric(
                    D_ZERO, D_ZERO, None, MetricValueState.INCOMPLETE,
                    f"C1 阻断：{len(case_ids)}/{len(case_ids)} 例缺失有效复杂度分层",
                )
            undetermined_cnt = len(case_ids) - known_cnt
            is_inc = undetermined_cnt > 0
            reason = f"C1 阻断：{undetermined_cnt}/{len(case_ids)} 例缺失有效复杂度分层" if is_inc else None
            num = Decimal(high_cnt)
            den = Decimal(known_cnt)
            val = q6((num / den) * D_HUNDRED)
            return ComputedMetric(num, den, val, self._classify_scalar(val, is_inc), reason)

        if mid == "drg_data_quality_blocker_groups":
            # Note: DrgIntelCaseGrouping has no batch columns; scoped by FK case_id -> DrgIntelCase.id
            groupings = (
                self.db.query(DrgIntelCaseGrouping, DrgIntelGroup)
                .join(DrgIntelGroup, DrgIntelGroup.id == DrgIntelCaseGrouping.drg_group_id)
                .filter(DrgIntelCaseGrouping.case_id.in_(case_ids), DrgIntelCaseGrouping.is_current == True)  # noqa: E712
                .all()
            )
            case_to_group = {g.case_id: (grp.drg_version, grp.drg_code) for g, grp in groupings}
            settlements_map = {
                s.case_id: s
                for s in self.db.query(DrgIntelSettlement)
                .filter(
                    DrgIntelSettlement.case_id.in_(case_ids),
                    DrgIntelSettlement.source_dataset == source_dataset,
                    DrgIntelSettlement.data_version == data_version,
                )
                .all()
            }
            other_cat_ids = {
                c.id
                for c in self.db.query(DrgIntelExpenseCategory)
                .filter(DrgIntelExpenseCategory.is_unclassified_bucket == True)  # noqa: E712
                .all()
            }
            unmapped_cases = {
                i.case_id
                for i in self.db.query(DrgIntelExpenseItem)
                .filter(
                    DrgIntelExpenseItem.case_id.in_(case_ids),
                    DrgIntelExpenseItem.source_dataset == source_dataset,
                    DrgIntelExpenseItem.data_version == data_version,
                    DrgIntelExpenseItem.is_unclassified == True,  # noqa: E712
                )
                .all()
                if i.category_id not in other_cat_ids
            }
            blocked_groups = set()
            for cid in case_ids:
                gkey = case_to_group.get(cid)
                if not gkey:
                    continue
                s = settlements_map.get(cid)
                if s is None or s.actual_total_cost is None or s.drg_payable is None or cid in unmapped_cases:
                    blocked_groups.add(gkey)
            cnt = Decimal(len(blocked_groups))
            state = MetricValueState.ZERO if cnt == D_ZERO else MetricValueState.VALID
            return ComputedMetric(cnt, Decimal(len(set(case_to_group.values()))), q6(cnt), state)

        raise UnsupportedMetricInStage1Error(mid, "Not implemented for caliber_drg_settlement")

    @staticmethod
    def _classify_scalar(value: Decimal, is_incomplete: bool) -> MetricValueState:
        if is_incomplete:
            return MetricValueState.INCOMPLETE
        if value == D_ZERO:
            return MetricValueState.ZERO
        return MetricValueState.VALID

    def generate_and_save_snapshot(
        self,
        metric_id: str,
        period_type: str,
        period_label: str,
        dimension_type: str = "hospital",
        dimension_id: str = "ALL",
        source_caliber: Optional[str] = None,
        data_batch_version: Optional[str] = None,
        calc_rule_version: str = CALC_RULE_VERSION,
        period_timezone: str = "Asia/Shanghai",
        data_cutoff_at: Optional[datetime] = None,
    ) -> Tuple[Hi31MetricSnapshot, bool]:
        """Compute and idempotently persist a metric snapshot.

        Returns (snapshot, created). Never silently overwrites an existing snapshot.
        Handles concurrent duplicate inserts via nested savepoint + IntegrityError recovery.
        """
        validate_calc_rule_version(calc_rule_version)
        spec, cal, resolved_batch, p_start, p_end, computed = self.compute_metric(
            metric_id=metric_id,
            period_type=period_type,
            period_label=period_label,
            dimension_type=dimension_type,
            dimension_id=dimension_id,
            source_caliber=source_caliber,
            data_batch_version=data_batch_version,
            calc_rule_version=calc_rule_version,
        )
        skey = build_snapshot_key(
            metric_id=spec.metric_id,
            metric_def_version=spec.metric_def_version,
            source_caliber=cal.value,
            period_type=period_type,
            period_label=period_label,
            dimension_type=dimension_type,
            dimension_id=dimension_id,
            data_batch_version=resolved_batch,
            calc_rule_version=calc_rule_version,
        )

        existing = (
            self.db.query(Hi31MetricSnapshot)
            .filter(Hi31MetricSnapshot.snapshot_key == skey)
            .first()
        )
        if existing is not None:
            return existing, False

        cutoff = data_cutoff_at or datetime.now(timezone.utc)
        now_utc = datetime.now(timezone.utc)
        row = Hi31MetricSnapshot(
            snapshot_key=skey,
            metric_id=spec.metric_id,
            metric_def_version=spec.metric_def_version,
            source_caliber=cal.value,
            period_type=period_type,
            period_label=period_label,
            period_start=p_start,
            period_end=p_end,
            period_timezone=period_timezone,
            data_batch_version=resolved_batch,
            calc_rule_version=calc_rule_version,
            dimension_type=dimension_type,
            dimension_id=dimension_id,
            numerator=to_norm_str(computed.numerator),
            denominator=to_norm_str(computed.denominator),
            metric_value=to_norm_str(computed.metric_value),
            value_state=computed.value_state.value,
            incomplete_reason=computed.incomplete_reason,
            data_cutoff_at=cutoff,
            demo_only=True,
            created_at=now_utc,
            updated_at=now_utc,
        )
        try:
            with self.db.begin_nested():
                self.db.add(row)
                self.db.flush()
            self.db.commit()
            self.db.refresh(row)
            return row, True
        except IntegrityError:
            self.db.rollback()
            existing_after = (
                self.db.query(Hi31MetricSnapshot)
                .filter(Hi31MetricSnapshot.snapshot_key == skey)
                .first()
            )
            if existing_after is not None:
                return existing_after, False
            raise

    def query_snapshots(
        self,
        metric_id: Optional[str] = None,
        source_caliber: Optional[str] = None,
        period_type: Optional[str] = None,
        period_label: Optional[str] = None,
        dimension_type: Optional[str] = None,
        dimension_id: Optional[str] = None,
        data_batch_version: Optional[str] = None,
        limit: int = 100,
    ) -> List[Hi31MetricSnapshot]:
        q = self.db.query(Hi31MetricSnapshot)
        if metric_id:
            q = q.filter(Hi31MetricSnapshot.metric_id == metric_id)
        if source_caliber:
            q = q.filter(Hi31MetricSnapshot.source_caliber == source_caliber)
        if period_type:
            q = q.filter(Hi31MetricSnapshot.period_type == period_type)
        if period_label:
            q = q.filter(Hi31MetricSnapshot.period_label == period_label)
        if dimension_type:
            q = q.filter(Hi31MetricSnapshot.dimension_type == dimension_type)
        if dimension_id:
            q = q.filter(Hi31MetricSnapshot.dimension_id == dimension_id)
        if data_batch_version:
            q = q.filter(Hi31MetricSnapshot.data_batch_version == data_batch_version)
        return q.order_by(Hi31MetricSnapshot.period_start.desc(), Hi31MetricSnapshot.id.desc()).limit(limit).all()

    def _get_or_compute_snapshot(
        self,
        metric_id: str,
        period_type: str,
        period_label: str,
        dimension_type: str,
        dimension_id: str,
        source_caliber: Optional[str],
        data_batch_version: Optional[str],
        calc_rule_version: str,
    ) -> Hi31MetricSnapshot:
        snap, _ = self.generate_and_save_snapshot(
            metric_id=metric_id,
            period_type=period_type,
            period_label=period_label,
            dimension_type=dimension_type,
            dimension_id=dimension_id,
            source_caliber=source_caliber,
            data_batch_version=data_batch_version,
            calc_rule_version=calc_rule_version,
        )
        return snap

    def compute_yoy_mom(
        self,
        metric_id: str,
        period_type: str,
        period_label: str,
        dimension_type: str = "hospital",
        dimension_id: str = "ALL",
        source_caliber: Optional[str] = None,
        data_batch_version: Optional[str] = None,
        calc_rule_version: str = CALC_RULE_VERSION,
    ) -> Dict[str, Any]:
        validate_calc_rule_version(calc_rule_version)
        spec = get_frozen_metric_spec(metric_id)
        if not spec.stage1_computable:
            return {
                "status": "unsupported_in_stage1",
                "metric_id": spec.metric_id,
                "metric_name": spec.metric_name,
                "metric_def_version": spec.metric_def_version,
                "source_caliber": spec.source_caliber.value,
                "is_supported": spec.is_supported,
                "reason": spec.stage1_unsupported_reason,
                "demo_only": True,
            }

        cur_snap = self._get_or_compute_snapshot(
            metric_id=metric_id,
            period_type=period_type,
            period_label=period_label,
            dimension_type=dimension_type,
            dimension_id=dimension_id,
            source_caliber=source_caliber,
            data_batch_version=data_batch_version,
            calc_rule_version=calc_rule_version,
        )
        cur_val = Decimal(cur_snap.metric_value) if cur_snap.metric_value is not None else None

        def _build_comp(supported: bool, ref_period_label: str) -> Dict[str, Any]:
            if not supported:
                return {
                    "supported": False,
                    "reference_period": ref_period_label,
                    "reason": f"指标 {spec.metric_id} 口径定义不支持该比较方式",
                }
            ref_snap = self._get_or_compute_snapshot(
                metric_id=metric_id,
                period_type=period_type,
                period_label=ref_period_label,
                dimension_type=dimension_type,
                dimension_id=dimension_id,
                source_caliber=cur_snap.source_caliber,
                data_batch_version=cur_snap.data_batch_version,
                calc_rule_version=calc_rule_version,
            )
            assert_same_caliber(cur_snap.source_caliber, ref_snap.source_caliber)
            ref_val = Decimal(ref_snap.metric_value) if ref_snap.metric_value is not None else None
            delta, delta_pct = compute_period_delta(cur_val, ref_val)
            incomplete_warn = (
                cur_snap.value_state == MetricValueState.INCOMPLETE.value
                or ref_snap.value_state == MetricValueState.INCOMPLETE.value
            )
            return {
                "supported": True,
                "reference_period": ref_period_label,
                "reference_snapshot_key": ref_snap.snapshot_key,
                "reference_value": to_norm_str(ref_val),
                "reference_display": to_display_str(ref_val),
                "reference_value_state": ref_snap.value_state,
                "reference_incomplete_reason": ref_snap.incomplete_reason,
                "delta": to_norm_str(delta),
                "delta_display": to_display_str(delta),
                "delta_pct": to_norm_str(delta_pct),
                "delta_pct_display": to_display_str(delta_pct),
                "incomplete_warning": incomplete_warn,
            }

        mom_block = _build_comp(spec.supports_mom, get_previous_period_label(period_type, period_label))
        yoy_block = _build_comp(spec.supports_yoy, get_yoy_period_label(period_type, period_label))
        is_cur_incomplete = cur_snap.value_state == MetricValueState.INCOMPLETE.value

        return {
            "status": "ok",
            "metric_id": spec.metric_id,
            "metric_name": spec.metric_name,
            "unit": spec.unit,
            "metric_def_version": cur_snap.metric_def_version,
            "calc_rule_version": cur_snap.calc_rule_version,
            "source_caliber": cur_snap.source_caliber,
            "data_batch_version": cur_snap.data_batch_version,
            "period_type": cur_snap.period_type,
            "period_label": cur_snap.period_label,
            "dimension_type": cur_snap.dimension_type,
            "dimension_id": cur_snap.dimension_id,
            "data_cutoff_at": cur_snap.data_cutoff_at.isoformat(),
            "current": {
                "snapshot_key": cur_snap.snapshot_key,
                "value": cur_snap.metric_value,
                "display_value": to_display_str(cur_val),
                "numerator": cur_snap.numerator,
                "denominator": cur_snap.denominator,
                "value_state": cur_snap.value_state,
                "incomplete_reason": cur_snap.incomplete_reason,
                "incomplete_warning": is_cur_incomplete,
                "ranking_eligible": not is_cur_incomplete and cur_val is not None,
                "attribution_eligible": (
                    not is_cur_incomplete
                    and cur_val is not None
                    and spec.attribution_eligibility not in ("forbidden", "trend_only", "statistical_association_only")
                ),
            },
            "mom": mom_block,
            "yoy": yoy_block,
            "demo_only": True,
        }
