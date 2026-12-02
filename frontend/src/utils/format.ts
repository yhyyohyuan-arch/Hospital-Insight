export type MoneyUnitMode = 'wan' | 'yuan';

export function formatNum(val: number | null | undefined, decimals = 2): string {
  if (val === null || val === undefined || Number.isNaN(val)) return '暂无数据';
  return val.toLocaleString('zh-CN', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

export function formatMoney(
  yuanVal: number | null | undefined,
  mode: MoneyUnitMode = 'wan',
  withUnit = true
): string {
  if (yuanVal === null || yuanVal === undefined || Number.isNaN(yuanVal)) return '暂无数据';
  const scaled = mode === 'wan' ? yuanVal / 10000 : yuanVal;
  const formatted = formatNum(scaled, 2);
  if (!withUnit) return formatted;
  return mode === 'wan' ? `${formatted} 万元` : `${formatted} 元`;
}

export function formatPct(val: number | null | undefined): string {
  if (val === null || val === undefined || Number.isNaN(val)) return '暂无数据';
  const sign = val > 0 ? '+' : '';
  return `${sign}${val.toFixed(2)}%`;
}

export function negativeStyle(val: number | null | undefined): React.CSSProperties {
  if (val !== null && val !== undefined && val < 0) {
    return { color: '#cf1322', fontWeight: 600 };
  }
  return {};
}

export const STATUS_META: Record<string, { label: string; color: string }> = {
  normal: { label: '正常', color: 'success' },
  attention: { label: '关注', color: 'warning' },
  anomaly: { label: '异常', color: 'error' },
  suspect: { label: '数据存疑', color: 'magenta' },
};
