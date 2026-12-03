import statistics
from typing import Optional, Sequence

CALC_RULE_VERSION = "calc_v1.0"


def calc_drg_balance(
    drg_payable: Optional[float],
    actual_total_cost: Optional[float],
) -> Optional[float]:
    """
    DRG 收支差额 = DRG 拨付金额 - 病例实际医疗费用。
    任一项缺失时返回 None（严禁将缺失当作 0）。
    注：此口径为 DRG 管理分析收支差额，不等同于医院完整财务利润。
    """
    if drg_payable is None or actual_total_cost is None:
        return None
    return round(drg_payable - actual_total_cost, 2)


def calc_surplus_ratio_pct(
    drg_payable: Optional[float],
    actual_total_cost: Optional[float],
) -> Optional[float]:
    """
    结余比 = (DRG 拨付金额 - 实际医疗费用) / DRG 拨付金额 × 100%。
    当拨付金额缺失或等于 0 时，返回 None（不可计算），严禁返回 0.0。
    """
    if drg_payable is None or actual_total_cost is None or drg_payable == 0:
        return None
    return round(((drg_payable - actual_total_cost) / drg_payable) * 100.0, 2)


def calc_mean(values: Sequence[float]) -> Optional[float]:
    if not values:
        return None
    return round(sum(values) / len(values), 2)


def calc_stdev(values: Sequence[float]) -> Optional[float]:
    if len(values) < 2:
        return None
    return round(statistics.pstdev(values), 2)


def calc_cv_pct(values: Sequence[float]) -> Optional[float]:
    if len(values) < 2:
        return None
    mean_v = sum(values) / len(values)
    if mean_v == 0:
        return None
    return round((statistics.pstdev(values) / mean_v) * 100.0, 2)


def calc_completeness_pct(complete_count: int, total_count: int) -> Optional[float]:
    if total_count <= 0:
        return None
    return round((complete_count / total_count) * 100.0, 2)
