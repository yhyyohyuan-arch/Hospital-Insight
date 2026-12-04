import React, { useEffect, useMemo, useState } from 'react';
import { Alert, Button, Card, Col, Descriptions, Drawer, Row, Space, Spin, Statistic, Switch, Table, Tag, Typography } from 'antd';
import { EChartBox } from './EChartBox';
import { api } from '../services/api';
import { formatNum, negativeStyle } from '../utils/format';

const { Text } = Typography;

interface CaseCostVariancePanelProps {
  month?: string;
  departmentId?: number;
  drgVersion?: string;
  drgCode?: string;
}

export const CaseCostVariancePanel: React.FC<CaseCostVariancePanelProps> = ({
  month,
  departmentId,
  drgVersion,
  drgCode,
}) => {
  const [onlySufficient, setOnlySufficient] = useState(false);
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [selectedStratum, setSelectedStratum] = useState<any>(null);

  useEffect(() => {
    setLoading(true);
    api
      .get('/api/v1/drg-intel/cost-variance/overview', {
        params: {
          month,
          department_id: departmentId,
          drg_version: drgVersion,
          drg_code: drgCode,
          only_sufficient_sample: onlySufficient,
        },
      })
      .then((res) => setData(res.data))
      .finally(() => setLoading(false));
  }, [month, departmentId, drgVersion, drgCode, onlySufficient]);

  const catDiffBarOption = useMemo(() => {
    const items = selectedStratum?.category_contributions || [];
    return {
      tooltip: { trigger: 'axis' },
      grid: { left: 96, right: 28, top: 18, bottom: 32 },
      xAxis: { type: 'value', name: '均次差额(元)' },
      yAxis: { type: 'category', data: items.map((x: any) => x.category_name) },
      series: [
        {
          type: 'bar',
          barMaxWidth: 18,
          data: items.map((x: any) => ({
            value: x.avg_diff,
            itemStyle: {
              color: x.is_unclassified_bucket ? '#d97706' : x.avg_diff >= 0 ? '#cf1322' : '#0a7e8c',
              borderRadius: [0, 4, 4, 0],
            },
          })),
        },
      ],
    };
  }, [selectedStratum]);

  const scope = data?.scope_summary || {};

  return (
    <Spin spinning={loading}>
      <Space direction="vertical" size={14} style={{ width: '100%' }}>
        <Alert
          type="warning"
          showIcon
          message={`DRG 组内费用差异诊断与改进线索（Task 04.2.4 · ${data?.cost_variance_rule_version || 'demo_variance_v1.0'} · ${data?.policy_status || 'DEMO_ONLY'}）`}
          description={`${data?.policy_disclaimer || ''} ${data?.excluded_high_complexity_notice || ''}`}
        />

        {/* Scope Funnel KPIs */}
        <Row gutter={[12, 12]}>
          <Col xs={12} md={6}>
            <Card className="meditech-card" size="small">
              <Statistic
                title="纳入同层诊断可比病例"
                value={scope.included_comparable_cases ?? 0}
                suffix={<span style={{ fontSize: 12, color: '#6b8294' }}>/ {scope.total_scoped_cases ?? 0} 例</span>}
                valueStyle={{ color: '#0a7e8c' }}
              />
            </Card>
          </Col>
          <Col xs={12} md={6}>
            <Card className="meditech-card" size="small">
              <Statistic
                title="排除高复杂度（需风险调整）"
                value={scope.excluded_high_complexity_cases ?? 0}
                suffix="例"
                valueStyle={{ color: '#cf1322' }}
              />
            </Card>
          </Col>
          <Col xs={12} md={6}>
            <Card className="meditech-card" size="small">
              <Statistic
                title="排除未判定（未结算/缺失）"
                value={scope.excluded_undetermined_cases ?? 0}
                suffix="例"
                valueStyle={{ color: '#d97706' }}
              />
            </Card>
          </Col>
          <Col xs={12} md={6}>
            <Card className="meditech-card" size="small">
              <Statistic
                title="达标可比分层 (valid_n ≥ 5)"
                value={scope.sufficient_strata ?? 0}
                suffix={<span style={{ fontSize: 12, color: '#6b8294' }}>/ {scope.total_strata ?? 0} 层</span>}
              />
            </Card>
          </Col>
        </Row>

        {/* Strata Diagnostics Table */}
        <Card
          className="meditech-card"
          size="small"
          title="同 comparison_stratum_key 费用差异诊断列表（严禁跨分层混比）"
          extra={
            <Space size={8}>
              <Text type="secondary" style={{ fontSize: 12 }}>仅看样本 ≥ 5 例分层</Text>
              <Switch size="small" checked={onlySufficient} onChange={setOnlySufficient} />
            </Space>
          }
        >
          <div style={{ fontSize: 11, color: '#6b8294', marginBottom: 10 }}>
            {data?.methodology_notice}
          </div>
          <Table
            rowKey="comparison_stratum_key"
            size="small"
            scroll={{ x: 1180 }}
            pagination={{ pageSize: 10 }}
            dataSource={data?.strata_diagnostics || []}
            columns={[
              {
                title: '比较分层键 (comparison_stratum_key)',
                dataIndex: 'comparison_stratum_key',
                width: 245,
                render: (v: string) => <Text code style={{ fontSize: 11 }}>{v}</Text>,
              },
              { title: '科室', dataIndex: 'department_name', width: 82 },
              {
                title: '样本状态',
                width: 102,
                render: (_: any, r: any) =>
                  r.sample_sufficient ? (
                    <Tag color="cyan">{r.valid_sample_size} 例 (达标)</Tag>
                  ) : (
                    <Tag color="default">{r.valid_sample_size} 例 (不足)</Tag>
                  ),
              },
              {
                title: '均次费用(元)',
                align: 'right',
                width: 105,
                render: (_: any, r: any) => formatNum(r.cost_stats?.avg_cost, 2),
              },
              {
                title: '中位数 / P75',
                align: 'right',
                width: 148,
                render: (_: any, r: any) => `${formatNum(r.cost_stats?.median_cost, 0)} / ${formatNum(r.cost_stats?.p75_cost, 0)}`,
              },
              {
                title: '样本 CV',
                align: 'right',
                width: 84,
                render: (_: any, r: any) =>
                  r.cost_stats?.sample_cv_pct != null ? `${formatNum(r.cost_stats.sample_cv_pct, 2)}%` : '不可计算',
              },
              {
                title: 'P75+ vs 参考组差额(元)',
                align: 'right',
                width: 150,
                render: (_: any, r: any) =>
                  r.cost_stats?.upper_vs_ref_cost_diff != null ? (
                    <span className="tabular-nums" style={{ color: '#cf1322', fontWeight: 600 }}>
                      +{formatNum(r.cost_stats.upper_vs_ref_cost_diff, 2)}
                    </span>
                  ) : (
                    '—'
                  ),
              },
              {
                title: '偏高观察例',
                dataIndex: 'high_cost_observation_count',
                align: 'right',
                width: 92,
                render: (v: number) => <Tag color={v > 0 ? 'orange' : 'default'}>{v} 例</Tag>,
              },
              {
                title: '诊断详情',
                width: 92,
                align: 'center',
                render: (_: any, r: any) => (
                  <Button type="link" size="small" onClick={() => setSelectedStratum(r)}>
                    查看证据
                  </Button>
                ),
              },
            ]}
          />
        </Card>
      </Space>

      {/* Stratum Evidence Drawer */}
      <Drawer
        title={`同层费用差异证据链 · ${selectedStratum?.comparison_stratum_key || ''}`}
        open={!!selectedStratum}
        onClose={() => setSelectedStratum(null)}
        width={820}
      >
        {selectedStratum && (
          <Space direction="vertical" size="middle" style={{ width: '100%' }}>
            <Alert
              type="warning"
              showIcon
              message="医疗质量安全与非因果边界声明"
              description="本分层诊断仅基于 DEMO_ONLY 模拟数据的描述性统计；偏高费用不等同于浪费或医疗不合理，低费用不等同于高效率，任何核验均不得以牺牲医疗质量与临床安全为前提。"
            />

            <Descriptions bordered size="small" column={3}>
              <Descriptions.Item label="有效样本">{selectedStratum.valid_sample_size} 例</Descriptions.Item>
              <Descriptions.Item label="观察组 (cost > P75)">{selectedStratum.upper_group_count} 例</Descriptions.Item>
              <Descriptions.Item label="参考组 (cost ≤ P75)">{selectedStratum.reference_group_count} 例</Descriptions.Item>
              <Descriptions.Item label="均次费用">{formatNum(selectedStratum.cost_stats?.avg_cost, 2)} 元</Descriptions.Item>
              <Descriptions.Item label="样本标准差 / CV">
                {selectedStratum.cost_stats?.sample_stdev != null
                  ? `${formatNum(selectedStratum.cost_stats.sample_stdev, 2)} 元 / ${formatNum(selectedStratum.cost_stats.sample_cv_pct, 2)}%`
                  : '不可计算'}
              </Descriptions.Item>
              <Descriptions.Item label="8 类对账误差">
                <Tag color="green">{formatNum(selectedStratum.cost_stats?.reconciliation_diff_yuan, 2)} 元</Tag>
              </Descriptions.Item>
            </Descriptions>

            {selectedStratum.category_contributions?.length > 0 && (
              <Card size="small" title="8 大标准费用分类差异贡献（观察组均值 − 参考组均值，精确到分）">
                <EChartBox option={catDiffBarOption} height={240} />
              </Card>
            )}

            <Card size="small" title="一、客观统计事实 (objective_facts)">
              <Space direction="vertical" size={6}>
                {(selectedStratum.objective_facts || []).map((f: string, idx: number) => (
                  <div key={idx} style={{ fontSize: 12 }}>• {f}</div>
                ))}
              </Space>
            </Card>

            {selectedStratum.observed_associations?.length > 0 && (
              <Card size="small" title="二、观察到的关联 (observed_associations · 非因果)">
                <Space direction="vertical" size={6}>
                  {selectedStratum.observed_associations.map((a: string, idx: number) => (
                    <div key={idx} style={{ fontSize: 12 }}>• {a}</div>
                  ))}
                </Space>
              </Card>
            )}

            {selectedStratum.hypotheses_to_verify?.length > 0 && (
              <Card size="small" title="三、待人工核验假设 (hypotheses_to_verify)">
                {selectedStratum.hypotheses_to_verify.map((h: any, idx: number) => (
                  <div key={idx} style={{ fontSize: 12, lineHeight: 1.7 }}>
                    <div><strong>待核验假设：</strong>{h.hypothesis}</div>
                    <div><strong>证据基础：</strong>{h.evidence_basis}</div>
                    <div><strong>数据局限：</strong>{h.limitations}</div>
                    <div><strong>人工核验要求：</strong>{h.manual_review_requirement}</div>
                  </div>
                ))}
              </Card>
            )}

            {selectedStratum.high_cost_observation_cases?.length > 0 && (
              <Card size="small" title={`偏高费用统计观察病例（共 ${selectedStratum.high_cost_observation_cases.length} 例 · 规则阈值触发，非违规认定）`}>
                <Table
                  rowKey="case_id"
                  size="small"
                  pagination={false}
                  dataSource={selectedStratum.high_cost_observation_cases}
                  columns={[
                    { title: '病例 UID', dataIndex: 'case_uid', width: 135 },
                    { title: '住院日', dataIndex: 'los_days', align: 'right', width: 68 },
                    { title: '实际费用(元)', dataIndex: 'actual_total_cost', align: 'right', render: (v: number) => formatNum(v, 2) },
                    { title: '收支差额(元)', dataIndex: 'drg_balance', align: 'right', render: (v: number) => <span style={negativeStyle(v)}>{formatNum(v, 2)}</span> },
                    { title: '触发阈值原因', dataIndex: 'trigger_reasons', render: (arr: string[]) => arr.map((r) => <Tag key={r} color="orange">{r}</Tag>) },
                  ]}
                />
              </Card>
            )}
          </Space>
        )}
      </Drawer>
    </Spin>
  );
};
