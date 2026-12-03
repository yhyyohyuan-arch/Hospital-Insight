from decimal import Decimal, ROUND_HALF_UP
from typing import Iterable, Optional, Sequence, Union

CALC_RULE_VERSION = "calc_v1.1_decimal"
TWO_PLACES = Decimal("0.01")
ZERO = Decimal("0.00")

NumericInput = Union[Decimal, int, float, str, None]


def to_decimal(val: NumericInput) -> Optional[Decimal]:
    """Convert numeric input to quantized Decimal(0.01) using ROUND_HALF_UP; preserve None."""
    if val is None:
        return None
    if isinstance(val, Decimal):
        return val.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
    return Decimal(str(val)).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def sum_money(values: Iterable[NumericInput]) -> Decimal:
    """Exact Decimal summation for monetary amounts (never uses float accumulation)."""
    total = ZERO
    for v in values:
        d = to_decimal(v)
        if d is not None:
            total += d
    return total.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def calc_drg_balance(
    drg_payable: NumericInput,
    actual_total_cost: NumericInput,
) -> Optional[Decimal]:
    """
    DRG 收支差额 = DRG 拨付金额 - 病例实际医疗费用（纯 Decimal 精确计算）。
    任一项缺失时返回 None（严禁将缺失当作 0）。
    注：此口径为 DRG 管理分析收支差额，不等同于医院完整财务利润。
    """
    p = to_decimal(drg_payable)
    c = to_decimal(actual_total_cost)
    if p is None or c is None:
        return None
    return (p - c).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def calc_surplus_ratio_pct(
    drg_payable: NumericInput,
    actual_total_cost: NumericInput,
) -> Optional[float]:
    """
    结余比 = (DRG 拨付金额 - 实际医疗费用) / DRG 拨付金额 × 100%。
    当拨付金额缺失或等于 0 时，返回 None（不可计算），严禁返回 0.0。
    """
    p = to_decimal(drg_payable)
    c = to_decimal(actual_total_cost)
    if p is None or c is None or p == ZERO:
        return None
    ratio = ((p - c) / p) * Decimal("100")
    return float(ratio.quantize(TWO_PLACES, rounding=ROUND_HALF_UP))


def calc_mean(values: Sequence[NumericInput]) -> Optional[Decimal]:
    dec_vals = [to_decimal(v) for v in values if v is not None]
    if not dec_vals:
        return None
    total = sum(dec_vals, ZERO)
    return (total / Decimal(len(dec_vals))).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def calc_stdev(values: Sequence[NumericInput]) -> Optional[Decimal]:
    dec_vals = [to_decimal(v) for v in values if v is not None]
    if len(dec_vals) < 2:
        return None
    n = Decimal(len(dec_vals))
    mean_v = sum(dec_vals, ZERO) / n
    variance = sum((v - mean_v) ** 2 for v in dec_vals) / n
    return variance.sqrt().quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def calc_cv_pct(values: Sequence[NumericInput]) -> Optional[float]:
    dec_vals = [to_decimal(v) for v in values if v is not None]
    if len(dec_vals) < 2:
        return None
    n = Decimal(len(dec_vals))
    mean_v = sum(dec_vals, ZERO) / n
    if mean_v == ZERO:
        return None
    variance = sum((v - mean_v) ** 2 for v in dec_vals) / n
    cv = (variance.sqrt() / mean_v) * Decimal("100")
    return float(cv.quantize(TWO_PLACES, rounding=ROUND_HALF_UP))


def calc_completeness_pct(complete_count: int, total_count: int) -> Optional[float]:
    if total_count <= 0:
        return None
    pct = (Decimal(complete_count) / Decimal(total_count)) * Decimal("100")
    return float(pct.quantize(TWO_PLACES, rounding=ROUND_HALF_UP))
