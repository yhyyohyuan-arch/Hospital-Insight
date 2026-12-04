import React, { useEffect, useMemo, useState } from 'react';
import { Alert, Card, Col, Row, Segmented, Space, Spin, Statistic, Table, Tag, Typography } from 'antd';
import { EChartBox } from './EChartBox';
import { api } from '../services/api';
import { formatNum } from '../utils/format';

const { Text } = Typography;

interface CaseComparabilityPanelProps {
  month?: string;
  departmentId?: number;
  drgVersion?: string;
  drgCode?: string;
}

const COMP_COLORS: Record<string, string> = {
  directly_comparable: '#0a7e8c',
  preliminary_comparable: '#3b82f6',
  requires_risk_adjustment: '#cf1322',
  undetermined: '#d97706',
};

const COMP_TAG_COLORS: Record<string, string> = {
  directly_comparable: 'cyan',
  preliminary_comparable: 'blue',
  requires_risk_adjustment: 'red',
  undetermined: 'orange',
};

const HET_COLORS: Record<string, string> = {
  high: '#cf1322',
  medium: '#d97706',
  low: '#0a7e8c',
  insufficient_sample: '#64748b',
};

const HET_TAG_COLORS: Record<string, string> = {
  high: 'red',
  medium: 'orange',
  low: 'cyan',
  insufficient_sample: 'default',
};

export const CaseComparabilityPanel: React.FC<CaseComparabilityPanelProps> = ({
  month,
  departmentId,
  drgVersion,
  drgCode,
}) => {
  const [compFilter, setCompFilter] = useState<string>('all');
  const [hetFilter, setHetFilter] = useState<string>('all');
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    setLoading(true);
    api
      .get('/api/v1/drg-intel/comparability/overview', {
        params: {
          month,
          department_id: departmentId,
          drg_version: drgVersion,
          drg_code: drgCode,
          comparability_status: compFilter === 'all' ? undefined : compFilter,
          heterogeneity_level: hetFilter === 'all' ? undefined : hetFilter,
        },
      })
      .then((res) => setData(res.data))
      .finally(() => setLoading(false));
  }, [month, departmentId, drgVersion, drgCode, compFilter, hetFilter]);

  const compPieOption = useMemo(() => {
    const items = data?.comparability_summary?.distribution || [];
    return {
      tooltip: { trigger: 'item', formatter: '{b}: {c} 例 ({d}%)' },
      legend: { bottom: 0, icon: 'circle' },
      series: [
        {
          type: 'pie',
          radius: ['44%', '70%'],
          center: ['50%', '42%'],
          data: items
            .filter((x: any) => x.count > 0)
            .map((x: any) => ({
              name: x.label,
              value: x.count,
              itemStyle: { color: COMP_COLORS[x.status] || '#94a3b8' },
            })),
        },
      ],
    };
  }, [data]);

  const hetBarOption = useMemo(() => {
    const items = data?.heterogeneity_summary?.distribution || [];
    return {
      tooltip: { trigger: 'axis' },
      grid: { left: 48, right: 20, top: 20, bottom: 32 },
      xAxis: { type: 'category', data: items.map((x: any) => x.label) },
      yAxis: { type: 'value', name: 'DRG 组数' },
      series: [
        {
          type: 'bar',
          barMaxWidth: 32,
          data: items.map((x: any) => ({
            value: x.count,
            itemStyle: { color: HET_COLORS[x.level] || '#94a3b8', borderRadius: [4, 4, 0, 0] },
          })),
        },
      ],
    };
  }, [data]);

  const compSum = data?.comparability_summary || {};
  const hetSum = data?.heterogeneity_summary || {};

  return (
    <Spin spinning={loading}>
      <Space direction="vertical" size={14} style={{ width: '100%' }}>
        <Alert
          type="warning"
          showIcon
          message={`病例可比性与 DRG 组内异质性分析（Task 04.2.3 · ${data?.comparability_rule_version || 'demo_comparability_v1.0'} · ${data?.policy_status || 'DEMO_ONLY'}）`}
          description={`${data?.policy_disclaimer || ''} ${data?.boundary_notice || ''}`}
        />

        {/* Section A: Case-level Comparability */}
        <Card
          className="meditech-card"
          size="small"
          title="一、病例级可比性判定（逐病例计算，不因病组异质性否定低复杂度同层比较资格）"
          extra={
            <Segmented
              size="small"
              value={compFilter}
              onChange={(v) => setCompFilter(v as string)}
              options={[
                { label: '全部状态', value: 'all' },
                { label: '可直接比较', value: 'directly_comparable' },
                { label: '初步直接比较', value: 'preliminary_comparable' },
                { label: '需要风险调整', value: 'requires_risk_adjustment' },
                { label: '暂时无法判断', value: 'undetermined' },
              ]}
            />
          }
        >
          <Row gutter={[12, 12]}>
            {[
              { key: 'directly_comparable', title: '可直接比较（低复杂度同组）', color: COMP_COLORS.directly_comparable, count: compSum.directly_comparable ?? 0 },
              { key: 'preliminary_comparable', title: '初步直接比较（中复杂度同结构）', color: COMP_COLORS.preliminary_comparable, count: compSum.preliminary_comparable ?? 0 },
              { key: 'requires_risk_adjustment', title: '需要风险调整（高复杂度）', color: COMP_COLORS.requires_risk_adjustment, count: compSum.requires_risk_adjustment ?? 0 },
              { key: 'undetermined', title: '暂时无法判断（未结算/缺失）', color: COMP_COLORS.undetermined, count: compSum.undetermined ?? 0 },
            ].map((item) => {
              const pct = compSum.total > 0 ? ((item.count / compSum.total) * 100).toFixed(2) : '0.00';
              return (
                <Col xs={12} md={6} key={item.key}>
                  <Card size="small" style={{ background: '#f7fafc', border: '1px solid #e6eff4' }}>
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
        </Card>

        {/* Charts: Case Comparability vs Group Heterogeneity */}
        <Row gutter={[14, 14]}>
          <Col xs={24} lg={12}>
            <Card className="meditech-card" size="small" title="病例级可比性状态构成">
              <EChartBox option={compPieOption} height={240} />
            </Card>
          </Col>
          <Col xs={24} lg={12}>
            <Card
              className="meditech-card"
              size="small"
              title={`DRG 组级异质性分布（共 ${hetSum.total_groups ?? 0} 组）`}
              extra={
                <Segmented
                  size="small"
                  value={hetFilter}
                  onChange={(v) => setHetFilter(v as string)}
                  options={[
                    { label: '全部', value: 'all' },
                    { label: '高', value: 'high' },
                    { label: '中', value: 'medium' },
                    { label: '低', value: 'low' },
                    { label: '样本不足', value: 'insufficient_sample' },
                  ]}
                />
              }
            >
              <EChartBox option={hetBarOption} height={240} />
            </Card>
          </Col>
        </Row>

        {/* Section B: DRG Group-level Heterogeneity Table */}
        <Card className="meditech-card" size="small" title="二、DRG 组级异质性与有效复杂程度构成（分母排除未判定病例）">
          <Alert
            type="info"
            showIcon
            style={{ marginBottom: 10 }}
            message="统计口径说明：病例明细按照当前可比性状态筛选；DRG 组异质性按照当前月份、科室及 DRG 范围内的全部病例计算，不受病例可比性状态筛选影响。"
          />
          <Table
            rowKey="drg_group_id"
            size="small"
            scroll={{ x: 1080 }}
            pagination={{ pageSize: 8 }}
            dataSource={data?.group_heterogeneity || []}
            columns={[
              { title: 'DRG 编码', dataIndex: 'drg_code', width: 90, render: (v: string) => <Tag color="cyan">{v}</Tag> },
              { title: '病组名称', dataIndex: 'drg_name', width: 200 },
              { title: '科室', dataIndex: 'department_name', width: 86 },
              { title: '有效样本', dataIndex: 'valid_sample_size', align: 'right', width: 80 },
              { title: '高(%)', align: 'right', width: 92, render: (_: any, r: any) => `${r.high_count} (${r.high_pct != null ? formatNum(r.high_pct, 1) : '—'}%)` },
              { title: '中(%)', align: 'right', width: 92, render: (_: any, r: any) => `${r.medium_count} (${r.medium_pct != null ? formatNum(r.medium_pct, 1) : '—'}%)` },
              { title: '低(%)', align: 'right', width: 92, render: (_: any, r: any) => `${r.low_count} (${r.low_pct != null ? formatNum(r.low_pct, 1) : '—'}%)` },
              { title: '未判定', dataIndex: 'undetermined_count', align: 'right', width: 68 },
              {
                title: '异质性等级',
                dataIndex: 'heterogeneity_level',
                width: 108,
                render: (v: string, r: any) => <Tag color={HET_TAG_COLORS[v] || 'default'}>{r.heterogeneity_label}</Tag>,
              },
              { title: '判定依据', dataIndex: 'heterogeneity_basis' },
            ]}
          />
        </Card>

        {/* Section C: Case-level Comparability Details */}
        <Card className="meditech-card" size="small" title={`三、病例级可比性明细与分层键（共 ${data?.cases?.length || 0} 例）`}>
          <Table
            rowKey="case_id"
            size="small"
            scroll={{ x: 1180 }}
            pagination={{ pageSize: 10 }}
            dataSource={data?.cases || []}
            columns={[
              { title: '病例 UID', dataIndex: 'case_uid', width: 132 },
              { title: '科室', dataIndex: 'department_name', width: 84 },
              { title: 'DRG 编码', dataIndex: 'drg_code', width: 84 },
              { title: '结算状态', dataIndex: 'settlement_status', width: 105 },
              { title: '复杂程度', dataIndex: 'complexity_tier', width: 95 },
              {
                title: '可比性状态',
                dataIndex: 'comparability_status',
                width: 168,
                render: (v: string, r: any) => <Tag color={COMP_TAG_COLORS[v] || 'default'}>{r.comparability_label}</Tag>,
              },
              {
                title: '比较分层键 (comparison_stratum_key)',
                dataIndex: 'comparison_stratum_key',
                width: 240,
                render: (v: string | null) => (v ? <Text code style={{ fontSize: 11 }}>{v}</Text> : <Tag color="orange">无分层键</Tag>),
              },
              { title: '可比性判定原因', dataIndex: 'comparability_reason' },
            ]}
          />
        </Card>
      </Space>
    </Spin>
  );
};
