import React, { useEffect, useMemo, useState } from 'react';
import { Alert, Card, Col, Row, Segmented, Space, Spin, Statistic, Table, Tag, Typography } from 'antd';
import { EChartBox } from './EChartBox';
import { api } from '../services/api';
import { formatNum } from '../utils/format';

const { Text } = Typography;

interface CaseComplexityPanelProps {
  month?: string;
  departmentId?: number;
  drgVersion?: string;
  drgCode?: string;
}

const TIER_COLORS: Record<string, string> = {
  high: '#cf1322',
  medium: '#3b82f6',
  low: '#0a7e8c',
  undetermined: '#d97706',
};

const TIER_TAG_COLORS: Record<string, string> = {
  high: 'red',
  medium: 'blue',
  low: 'cyan',
  undetermined: 'orange',
};

export const CaseComplexityPanel: React.FC<CaseComplexityPanelProps> = ({
  month,
  departmentId,
  drgVersion,
  drgCode,
}) => {
  const [tierFilter, setTierFilter] = useState<string>('all');
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    setLoading(true);
    api
      .get('/api/v1/drg-intel/complexity/overview', {
        params: {
          month,
          department_id: departmentId,
          drg_version: drgVersion,
          drg_code: drgCode,
          complexity_tier: tierFilter === 'all' ? undefined : tierFilter,
        },
      })
      .then((res) => setData(res.data))
      .finally(() => setLoading(false));
  }, [month, departmentId, drgVersion, drgCode, tierFilter]);

  const tierPieOption = useMemo(() => {
    const items = data?.tier_summary?.distribution || [];
    return {
      tooltip: { trigger: 'item', formatter: '{b}: {c} 例 ({d}%)' },
      legend: { bottom: 0, icon: 'circle' },
      series: [
        {
          type: 'pie',
          radius: ['45%', '70%'],
          center: ['50%', '43%'],
          data: items
            .filter((x: any) => x.count > 0)
            .map((x: any) => ({
              name: x.label,
              value: x.count,
              itemStyle: { color: TIER_COLORS[x.tier] || '#94a3b8' },
            })),
        },
      ],
    };
  }, [data]);

  const deptStackOption = useMemo(() => {
    const depts = data?.department_distribution || [];
    return {
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
      legend: { bottom: 0, icon: 'circle' },
      grid: { left: 48, right: 20, top: 20, bottom: 38 },
      xAxis: { type: 'category', data: depts.map((d: any) => d.department_name) },
      yAxis: { type: 'value', name: '病例数' },
      series: [
        { name: '高复杂度特征', type: 'bar', stack: 'tier', itemStyle: { color: TIER_COLORS.high }, data: depts.map((d: any) => d.high) },
        { name: '中复杂度特征', type: 'bar', stack: 'tier', itemStyle: { color: TIER_COLORS.medium }, data: depts.map((d: any) => d.medium) },
        { name: '低复杂度特征', type: 'bar', stack: 'tier', itemStyle: { color: TIER_COLORS.low }, data: depts.map((d: any) => d.low) },
        { name: '无法判断', type: 'bar', stack: 'tier', itemStyle: { color: TIER_COLORS.undetermined }, data: depts.map((d: any) => d.undetermined) },
      ],
    };
  }, [data]);

  const summary = data?.tier_summary || {};
  const anomalies = data?.anomaly_distribution || [];

  return (
    <Spin spinning={loading}>
      <Space direction="vertical" size={14} style={{ width: '100%' }}>
        <Alert
          type="warning"
          showIcon
          message={`${data?.business_name || '病例复杂程度特征分层（演示规则）'} · ${data?.complexity_rule_version || 'demo_complexity_v1.1'} · ${data?.policy_status || 'DEMO_ONLY'}`}
          description="本模块为基于模拟数据的确定性特征归类，不构成临床风险评分，也不代表已经完成风险调整。不得把复杂程度高直接解释为医疗质量差、医疗行为异常或不合理收费。"
        />

        {/* Tier Filter + KPIs */}
        <Row justify="space-between" align="middle" gutter={[8, 8]}>
          <Col>
            <Space wrap size={6}>
              <Text type="secondary" style={{ fontSize: 12 }}>按特征分层筛选：</Text>
              <Segmented
                size="small"
                value={tierFilter}
                onChange={(v) => setTierFilter(v as string)}
                options={[
                  { label: '全部层级', value: 'all' },
                  { label: '高复杂度特征', value: 'high' },
                  { label: '中复杂度特征', value: 'medium' },
                  { label: '低复杂度特征', value: 'low' },
                  { label: '无法判断', value: 'undetermined' },
                ]}
              />
            </Space>
          </Col>
          <Col>
            <Tag color="default">规则版本：{data?.complexity_rule_version || 'demo_complexity_v1.1'}</Tag>
          </Col>
        </Row>

        <Row gutter={[12, 12]}>
          {[
            { key: 'high', title: '高复杂度特征', color: TIER_COLORS.high, count: summary.high ?? 0 },
            { key: 'medium', title: '中复杂度特征', color: TIER_COLORS.medium, count: summary.medium ?? 0 },
            { key: 'low', title: '低复杂度特征', color: TIER_COLORS.low, count: summary.low ?? 0 },
            { key: 'undetermined', title: '无法判断（缺失/异常）', color: TIER_COLORS.undetermined, count: summary.undetermined ?? 0 },
          ].map((item) => {
            const pct = summary.total > 0 ? ((item.count / summary.total) * 100).toFixed(2) : '0.00';
            return (
              <Col xs={12} md={6} key={item.key}>
                <Card className="meditech-card" size="small">
                  <Statistic
                    title={item.title}
                    value={item.count}
                    suffix={<span style={{ fontSize: 12, color: '#6b8294' }}>例 ({pct}%)</span>}
                    valueStyle={{ color: item.color }}
                  />
                </Card>
              </Col>
            );
          })}
        </Row>

        {/* Charts */}
        <Row gutter={[14, 14]}>
          <Col xs={24} lg={9}>
            <Card className="meditech-card" size="small" title="四级特征分层构成">
              <EChartBox option={tierPieOption} height={240} />
            </Card>
          </Col>
          <Col xs={24} lg={15}>
            <Card className="meditech-card" size="small" title="各科室特征分层分布">
              <EChartBox option={deptStackOption} height={240} />
            </Card>
          </Col>
        </Row>

        {/* Data Anomaly Summary */}
        <Card className="meditech-card" size="small" title="数据缺失与异常原因分布">
          {anomalies.length > 0 ? (
            <Space wrap size={8}>
              {anomalies.map((a: any) => (
                <Tag key={a.reason} color="orange">
                  {a.reason}：{a.count} 例（{a.ratio_pct != null ? `${formatNum(a.ratio_pct, 2)}%` : '—'}）
                </Tag>
              ))}
            </Space>
          ) : (
            <Text type="secondary" style={{ fontSize: 12 }}>当前筛选范围内无缺失或异常枚举记录。</Text>
          )}
        </Card>

        {/* DRG Group Distribution */}
        <Card className="meditech-card" size="small" title={`各 DRG 病组复杂程度特征构成（${data?.group_distribution?.length || 0} 组）`}>
          <Table
            rowKey="drg_group_id"
            size="small"
            pagination={{ pageSize: 8 }}
            dataSource={data?.group_distribution || []}
            columns={[
              { title: 'DRG 编码', dataIndex: 'drg_code', width: 95, render: (v: string) => <Tag color="cyan">{v}</Tag> },
              { title: '病组名称', dataIndex: 'drg_name', width: 220 },
              { title: '科室', dataIndex: 'department_name', width: 92 },
              { title: '病例总数', dataIndex: 'total', align: 'right', width: 82 },
              { title: '高复杂度', dataIndex: 'high', align: 'right', width: 82 },
              { title: '中复杂度', dataIndex: 'medium', align: 'right', width: 82 },
              { title: '低复杂度', dataIndex: 'low', align: 'right', width: 82 },
              {
                title: '无法判断',
                dataIndex: 'undetermined',
                align: 'right',
                width: 86,
                render: (v: number) => <Tag color={v > 0 ? 'orange' : 'default'}>{v}</Tag>,
              },
            ]}
          />
        </Card>

        {/* Case-level Detail & Basis */}
        <Card className="meditech-card" size="small" title={`病例特征分层明细与依据（共 ${data?.cases?.length || 0} 例）`}>
          <Table
            rowKey="case_id"
            size="small"
            scroll={{ x: 1020 }}
            pagination={{ pageSize: 10 }}
            dataSource={data?.cases || []}
            columns={[
              { title: '病例 UID', dataIndex: 'case_uid', width: 135 },
              { title: '月份', dataIndex: 'month_key', width: 82 },
              { title: '科室', dataIndex: 'department_name', width: 88 },
              { title: 'DRG 编码', dataIndex: 'drg_code', width: 86 },
              { title: '并发症等级', dataIndex: 'complication_level', width: 98, render: (v: string | null) => v || <Tag color="orange">缺失</Tag> },
              { title: '手术复杂程度', dataIndex: 'surgery_complexity', width: 102, render: (v: string | null) => v || <Tag color="orange">缺失</Tag> },
              {
                title: '特征分层结果',
                dataIndex: 'complexity_tier',
                width: 118,
                render: (v: string, r: any) => <Tag color={TIER_TAG_COLORS[v] || 'default'}>{r.complexity_tier_label}</Tag>,
              },
              { title: '分层依据', dataIndex: 'complexity_basis' },
              {
                title: '异常原因',
                dataIndex: 'data_anomaly_reason',
                width: 180,
                render: (v: string | null) => (v ? <Tag color="orange">{v}</Tag> : '—'),
              },
            ]}
          />
        </Card>
      </Space>
    </Spin>
  );
};
