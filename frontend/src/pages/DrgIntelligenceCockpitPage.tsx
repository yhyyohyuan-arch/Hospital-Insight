import React, { useEffect, useMemo, useState } from 'react';
import {
  AlertOutlined,
  FundProjectionScreenOutlined,
  InfoCircleOutlined,
  RadarChartOutlined,
  RightOutlined,
} from '@ant-design/icons';
import {
  Alert,
  Breadcrumb,
  Button,
  Card,
  Col,
  Descriptions,
  Drawer,
  Row,
  Segmented,
  Select,
  Space,
  Spin,
  Statistic,
  Table,
  Tabs,
  Tag,
  Tooltip,
  Typography,
} from 'antd';
import { CaseComparabilityPanel } from '../components/CaseComparabilityPanel';
import { CaseComplexityPanel } from '../components/CaseComplexityPanel';
import { CaseCostVariancePanel } from '../components/CaseCostVariancePanel';
import { CaseStructurePanel } from '../components/CaseStructurePanel';
import { EChartBox } from '../components/EChartBox';
import { OpportunitiesPanel } from '../components/OpportunitiesPanel';
import { useAuth } from '../context/AuthContext';
import { api } from '../services/api';
import { formatMoney, formatNum, formatPct, negativeStyle } from '../utils/format';

const { Title, Text } = Typography;

export const DrgIntelligenceCockpitPage: React.FC = () => {
  const { user, moneyUnit } = useAuth();
  const [departments, setDepartments] = useState<any[]>([]);
  const [month, setMonth] = useState<string | undefined>(undefined);
  const [departmentId, setDepartmentId] = useState<number | undefined>(
    user?.role === 'dept_director' && user.department_id ? user.department_id : undefined
  );
  const [drgVersion, setDrgVersion] = useState<string | undefined>('CHS-DRG 2.0');
  const [drgCodeFilter, setDrgCodeFilter] = useState<string | undefined>(undefined);
  const [sortBy, setSortBy] = useState<string>('priority_score');

  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);

  // Group Detail Drawer (Task 04.1) + Single Case Quick Peek (Task 04.0 foundation API)
  const [groupDetail, setGroupDetail] = useState<any>(null);
  const [groupLoading, setGroupLoading] = useState(false);
  const [casePeek, setCasePeek] = useState<any>(null);

  useEffect(() => {
    api.get('/api/v1/system/departments').then((res) =>
      setDepartments(res.data.filter((d: any) => d.has_drg))
    );
  }, []);

  useEffect(() => {
    setLoading(true);
    api
      .get('/api/v1/drg-intel/cockpit/overview', {
        params: {
          month,
          department_id: departmentId,
          drg_version: drgVersion,
          drg_code: drgCodeFilter,
          sort_by: sortBy,
        },
      })
      .then((res) => setData(res.data))
      .finally(() => setLoading(false));
  }, [month, departmentId, drgVersion, drgCodeFilter, sortBy]);

  const openGroupDetail = async (code: string) => {
    setGroupLoading(true);
    try {
      const res = await api.get(`/api/v1/drg-intel/cockpit/groups/${code}`, {
        params: { month, department_id: departmentId },
      });
      setGroupDetail(res.data);
    } finally {
      setGroupLoading(false);
    }
  };

  const openCasePeek = async (caseUid: string) => {
    const res = await api.get(`/api/v1/drg-intel/foundation/cases/${caseUid}`);
    setCasePeek(res.data);
  };

  const outcomePieOption = useMemo(() => {
    const dist = (data?.outcome_distribution || []).filter((x: any) => x.count > 0);
    const colorMap: Record<string, string> = {
      盈利: '#0a7e8c',
      亏损: '#cf1322',
      持平: '#64748b',
      无法判断: '#d97706',
    };
    return {
      tooltip: { trigger: 'item', formatter: '{b}: {c} 个病组 ({d}%)' },
      legend: { bottom: 0, icon: 'circle' },
      series: [
        {
          type: 'pie',
          radius: ['46%', '72%'],
          center: ['50%', '44%'],
          label: { formatter: '{b}\n{c}组' },
          data: dist.map((x: any) => ({
            name: x.status,
            value: x.count,
            itemStyle: { color: colorMap[x.status] || '#94a3b8' },
          })),
        },
      ],
    };
  }, [data]);

  const trendOption = useMemo(() => {
    const list = data?.monthly_trend || [];
    const scale = moneyUnit === 'wan' ? 10000 : 1;
    const unit = moneyUnit === 'wan' ? '万元' : '元';
    return {
      tooltip: { trigger: 'axis' },
      legend: { data: ['DRG 拨付', '实际医疗费用', '结余比(%)'], bottom: 0, icon: 'circle' },
      grid: { left: 64, right: 54, top: 36, bottom: 42 },
      xAxis: { type: 'category', data: list.map((x: any) => x.month) },
      yAxis: [
        { type: 'value', name: unit, splitLine: { lineStyle: { type: 'dashed', color: '#edf3f7' } } },
        { type: 'value', name: '%', splitLine: { show: false } },
      ],
      series: [
        {
          name: 'DRG 拨付',
          type: 'bar',
          barMaxWidth: 18,
          itemStyle: { color: 'rgba(10, 126, 140, 0.82)', borderRadius: [4, 4, 0, 0] },
          data: list.map((x: any) => (x.drg_payable != null ? +(x.drg_payable / scale).toFixed(2) : null)),
        },
        {
          name: '实际医疗费用',
          type: 'bar',
          barMaxWidth: 18,
          itemStyle: { color: 'rgba(59, 130, 246, 0.72)', borderRadius: [4, 4, 0, 0] },
          data: list.map((x: any) => (x.actual_cost != null ? +(x.actual_cost / scale).toFixed(2) : null)),
        },
        {
          name: '结余比(%)',
          type: 'line',
          yAxisIndex: 1,
          smooth: true,
          lineStyle: { width: 2.5, color: '#d97706' },
          itemStyle: { color: '#d97706' },
          data: list.map((x: any) => x.surplus_ratio_pct),
        },
      ],
    };
  }, [data, moneyUnit]);

  const groupExpBarOption = useMemo(() => {
    const items = (groupDetail?.expense_breakdown || []).filter((x: any) => x.total_amount > 0);
    return {
      tooltip: { trigger: 'axis' },
      grid: { left: 96, right: 28, top: 16, bottom: 32 },
      xAxis: { type: 'value', name: '金额(元)' },
      yAxis: { type: 'category', data: items.map((x: any) => x.level1_name) },
      series: [
        {
          type: 'bar',
          barMaxWidth: 18,
          data: items.map((x: any) => ({
            value: x.total_amount,
            itemStyle: { color: x.is_unclassified_bucket ? '#d97706' : '#0a7e8c', borderRadius: [0, 4, 4, 0] },
          })),
        },
      ],
    };
  }, [groupDetail]);

  const kpis = data?.kpis || {};
  const highlights = data?.focus_highlights || {};
  const caseDist = data?.case_outcome_distribution || {};

  const tierColor = (tier: string) => {
    if (tier === '优先关注') return 'red';
    if (tier === '持续观察') return 'orange';
    if (tier === '平稳运行') return 'cyan';
    return 'default';
  };

  return (
    <Spin spinning={loading}>
      <Space direction="vertical" size={16} style={{ width: '100%' }}>
        {/* 1. Top Filter Bar & DEMO Policy Disclaimer */}
        <Card className="meditech-card" styles={{ body: { padding: '16px 20px' } }}>
          <Row justify="space-between" align="middle" gutter={[12, 12]}>
            <Col xs={24} xl={10}>
              <Space direction="vertical" size={3}>
                <Space wrap size={8}>
                  <Title level={4} style={{ margin: 0, color: '#0f2537' }}>
                    <RadarChartOutlined style={{ color: '#0a7e8c', marginRight: 8 }} />
                    DRG 运营驾驶舱 · DRG Intelligence
                  </Title>
                  <Tag style={{ borderRadius: 20, background: '#fff7e6', color: '#d46b08', border: '1px solid #ffd591' }}>
                    {data?.grouping_scheme || 'CHS-DRG 2.0'} · DEMO_ONLY
                  </Tag>
                </Space>
                <Text type="secondary" style={{ fontSize: 12 }}>
                  基于 600 例 Decimal 精确底座 · 多维综合管理优先级排行（自动规避小样本与低完整率病组误排前列）
                </Text>
              </Space>
            </Col>
            <Col xs={24} xl={14} style={{ display: 'flex', justifyContent: 'flex-end', flexWrap: 'wrap', gap: 8 }}>
              <Select
                allowClear
                placeholder="全部月份 (6个月)"
                style={{ width: 150 }}
                value={month}
                onChange={setMonth}
                options={(data?.months_available || []).map((m: string) => ({ label: m, value: m }))}
              />
              <Select
                allowClear={user?.role !== 'dept_director'}
                disabled={user?.role === 'dept_director'}
                placeholder="全部住院科室 (9科)"
                style={{ width: 168 }}
                value={departmentId}
                onChange={(v) => {
                  setDepartmentId(v);
                  setDrgCodeFilter(undefined);
                }}
                options={departments.map((d) => ({ label: d.name, value: d.id }))}
              />
              <Select
                allowClear
                placeholder="DRG 版本"
                style={{ width: 136 }}
                value={drgVersion}
                onChange={setDrgVersion}
                options={[{ label: 'CHS-DRG 2.0', value: 'CHS-DRG 2.0' }]}
              />
              <Select
                allowClear
                showSearch
                placeholder="按病组代码筛选"
                style={{ width: 160 }}
                value={drgCodeFilter}
                onChange={setDrgCodeFilter}
                options={(data?.group_ranking || []).map((g: any) => ({
                  label: `${g.drg_code} · ${g.department_name}`,
                  value: g.drg_code,
                }))}
              />
            </Col>
          </Row>

          {data?.policy_disclaimer && (
            <Alert
              type="warning"
              showIcon
              style={{ marginTop: 12, borderRadius: 10 }}
              message={`演示政策边界声明：${data.policy_disclaimer}（${kpis.caliber_notice || ''}）`}
            />
          )}
        </Card>

        {/* 2. Core Economic KPIs */}
        <Row gutter={[14, 14]}>
          <Col xs={12} md={4}>
            <Card className="meditech-card" size="small">
              <Statistic
                title="病例总数 / 可结算"
                value={kpis.case_count ?? 0}
                suffix={<span style={{ fontSize: 12, color: '#6b8294' }}>/ {kpis.settled_case_count ?? 0}例</span>}
              />
              <div style={{ fontSize: 11, color: '#6b8294', marginTop: 4 }}>
                完整率：{kpis.data_completeness_pct != null ? `${formatNum(kpis.data_completeness_pct, 2)}%` : '—'}
              </div>
            </Card>
          </Col>
          <Col xs={12} md={5}>
            <Card className="meditech-card" size="small">
              <Statistic
                title={`DRG 拨付总额(${moneyUnit === 'wan' ? '万元' : '元'})`}
                value={kpis.drg_payable_total != null ? formatMoney(kpis.drg_payable_total, moneyUnit, false) : '不可计算'}
              />
              <div style={{ fontSize: 11, color: '#6b8294', marginTop: 4 }}>
                缺拨付 {kpis.missing_payable_count ?? 0} 例 · 零拨付 {kpis.zero_payable_count ?? 0} 例
              </div>
            </Card>
          </Col>
          <Col xs={12} md={5}>
            <Card className="meditech-card" size="small">
              <Statistic
                title={`可结算实际费用(${moneyUnit === 'wan' ? '万元' : '元'})`}
                value={kpis.actual_total_cost_settled != null ? formatMoney(kpis.actual_total_cost_settled, moneyUnit, false) : '不可计算'}
              />
              <div style={{ fontSize: 11, color: '#6b8294', marginTop: 4 }}>
                全部 {formatMoney(kpis.actual_total_cost_all, moneyUnit, true)} · 不可结算 {formatMoney(kpis.actual_total_cost_unsettled, moneyUnit, true)}
              </div>
            </Card>
          </Col>
          <Col xs={12} md={5}>
            <Card className="meditech-card" size="small">
              <Statistic
                title={`DRG 收支差额(${moneyUnit === 'wan' ? '万元' : '元'})`}
                value={kpis.drg_balance != null ? formatMoney(kpis.drg_balance, moneyUnit, false) : '不可计算'}
                valueStyle={negativeStyle(kpis.drg_balance)}
              />
              <div style={{ fontSize: 11, color: '#6b8294', marginTop: 4 }}>管理分析口径（非完整财务利润）</div>
            </Card>
          </Col>
          <Col xs={24} md={5}>
            <Card className="meditech-card" size="small">
              <Statistic
                title="综合结余比"
                value={kpis.surplus_ratio_pct != null ? `${formatNum(kpis.surplus_ratio_pct, 2)}%` : '不可计算'}
                valueStyle={negativeStyle(kpis.surplus_ratio_pct)}
              />
              <div style={{ fontSize: 11, color: '#6b8294', marginTop: 4 }}>拨付缺失或为 0 时标示不可计算</div>
            </Card>
          </Col>
        </Row>

        {/* 3. Outcome Distribution (Group-Level + Case-Level) + Monthly Trend Charts */}
        <Row gutter={[16, 16]}>
          <Col xs={24} lg={9}>
            <Card className="meditech-card" title="盈亏分布（病组级 + 病例级双口径）" size="small">
              <EChartBox option={outcomePieOption} height={224} />
              <div
                style={{
                  marginTop: 8,
                  padding: '8px 10px',
                  borderRadius: 8,
                  background: '#f7fafc',
                  border: '1px solid #e6eff4',
                }}
              >
                <div style={{ fontSize: 11, color: '#6b8294', marginBottom: 6 }}>
                  病例级盈亏分布（共 {caseDist.total ?? kpis.case_count ?? 0} 例，缺/零拨付计为无法判断）：
                </div>
                <Space wrap size={6}>
                  <Tag color="cyan" style={{ margin: 0 }}>盈利 {caseDist.profitable ?? 0} 例</Tag>
                  <Tag color="red" style={{ margin: 0 }}>亏损 {caseDist.loss ?? 0} 例</Tag>
                  <Tag color="default" style={{ margin: 0 }}>持平 {caseDist.break_even ?? 0} 例</Tag>
                  <Tag color="orange" style={{ margin: 0 }}>无法判断 {caseDist.undetermined ?? 0} 例</Tag>
                </Space>
              </div>
            </Card>
          </Col>
          <Col xs={24} lg={15}>
            <Card className="meditech-card" title="DRG 病组月度经营趋势（拨付 vs 实际费用 vs 结余比）" size="small">
              <EChartBox option={trendOption} height={290} />
            </Card>
          </Col>
        </Row>

        {/* 4. 5-Angle Focus Highlights (4 Business Perspectives + Independent Data Quality) */}
        <Row gutter={[14, 14]}>
          {[
            { key: 'highest_pressure', title: '经营承压最大病组', color: '#cf1322', list: highlights.highest_pressure || [], metric: (g: any) => `${formatNum(g.drg_balance_settled ?? g.drg_balance, 2)} 元` },
            { key: 'deteriorating', title: '近期持续恶化病组', color: '#d97706', list: highlights.deteriorating || [], metric: (g: any) => `环比 ${formatPct(g.recent_trend_delta_pct)}` },
            { key: 'high_volume_pressure', title: '病例量大且承压病组', color: '#0a7e8c', list: highlights.high_volume_pressure || [], metric: (g: any) => `${g.case_count} 例 / ${formatNum(g.drg_balance_settled ?? g.drg_balance, 2)}元` },
            { key: 'high_dispersion', title: '费用离散度高病组 (CV)', color: '#6366f1', list: highlights.high_dispersion || [], metric: (g: any) => `CV ${formatNum(g.cost_cv_pct, 2)}%` },
          ].map((block) => (
            <Col xs={24} sm={12} xl={6} key={block.key}>
              <Card
                className="meditech-card"
                size="small"
                title={
                  <Space size={6}>
                    <AlertOutlined style={{ color: block.color }} />
                    <span style={{ fontSize: 13 }}>{block.title}</span>
                  </Space>
                }
                style={{ height: '100%' }}
              >
                {block.list.length > 0 ? (
                  <Space direction="vertical" size={8} style={{ width: '100%' }}>
                    {block.list.map((g: any) => (
                      <Tooltip
                        key={g.drg_code}
                        title={
                          <div style={{ fontSize: 11, lineHeight: 1.5 }}>
                            <div><strong>触发规则：</strong>{g.trigger_rule}</div>
                            <div><strong>观察指标：</strong>{g.observed_metric} = {g.observed_value}</div>
                            <div><strong>比较基准：</strong>{g.comparison_baseline}</div>
                            <div><strong>样本量：</strong>{g.sample_size} 例 · <strong>来源：</strong>{g.data_source}</div>
                            <div><strong>证据边界：</strong>{g.evidence_limitation}</div>
                          </div>
                        }
                      >
                        <div
                          onClick={() => openGroupDetail(g.drg_code)}
                          style={{
                            padding: '8px 10px',
                            borderRadius: 8,
                            background: '#f7fafc',
                            border: '1px solid #e6eff4',
                            cursor: 'pointer',
                          }}
                        >
                          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                            <strong>{g.drg_code} · {g.department_name}</strong>
                            <span className="tabular-nums" style={{ fontWeight: 600, fontSize: 12, color: block.color }}>
                              {block.metric(g)}
                            </span>
                          </div>
                          <div style={{ fontSize: 11, color: '#6b8294', marginTop: 2 }}>
                            {g.drg_name}（样本 {g.sample_size ?? g.case_count} 例 · 完整率 {formatNum(g.data_completeness_pct, 0)}%）
                          </div>
                          <div style={{ fontSize: 10, color: '#8c9eb0', marginTop: 2 }}>
                            <InfoCircleOutlined /> 规则：{g.trigger_rule}
                          </div>
                        </div>
                      </Tooltip>
                    ))}
                  </Space>
                ) : (
                  <Text type="secondary" style={{ fontSize: 12 }}>当前筛选范围内无触发项（仅纳入样本 ≥ 5 且完整率 ≥ 70% 病组）。</Text>
                )}
              </Card>
            </Col>
          ))}
        </Row>

        {/* 4.5 Independent Data Quality Focus Card (ISS-01) */}
        <Card
          className="meditech-card"
          size="small"
          title={
            <Space size={6}>
              <InfoCircleOutlined style={{ color: '#d97706' }} />
              <span style={{ fontSize: 13 }}>数据质量重点关注（与经营压力独立分离）</span>
              <Tag color="orange" style={{ margin: 0, fontSize: 11 }}>不将数据缺失认定为经营亏损 / 不将零拨付认定为违规</Tag>
            </Space>
          }
        >
          {(highlights.data_quality || []).length > 0 ? (
            <Row gutter={[12, 12]}>
              {(highlights.data_quality || []).map((g: any) => (
                <Col xs={24} md={12} xl={8} key={`dq-${g.drg_code}`}>
                  <div
                    onClick={() => openGroupDetail(g.drg_code)}
                    style={{
                      padding: '10px 12px',
                      borderRadius: 8,
                      background: '#fffbf0',
                      border: '1px solid #fde68a',
                      cursor: 'pointer',
                      height: '100%',
                    }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <strong>{g.drg_code} · {g.department_name}</strong>
                      <Tag color={g.priority_level === '高' ? 'red' : 'orange'} style={{ margin: 0 }}>
                        完整率 {formatNum(g.data_completeness_pct, 0)}%
                      </Tag>
                    </div>
                    <div style={{ fontSize: 12, color: '#92400e', fontWeight: 500, marginTop: 4 }}>
                      观测值：{g.observed_value}
                    </div>
                    <div style={{ fontSize: 11, color: '#6b8294', marginTop: 3 }}>
                      触发规则：{g.trigger_rule}（样本 {g.sample_size} 例）
                    </div>
                    <div style={{ fontSize: 11, color: '#8c9eb0', marginTop: 2 }}>
                      证据边界：{g.evidence_limitation}
                    </div>
                  </div>
                </Col>
              ))}
            </Row>
          ) : (
            <Text type="secondary" style={{ fontSize: 12 }}>当前筛选范围内无数据质量缺口病组（完整率均为 100% 且无质量无法评价病例）。</Text>
          )}
        </Card>

        {/* 5. Multi-Dimensional Ranking Table & Department × DRG Cross Table */}
        <Card className="meditech-card" size="small">
          <Tabs
            items={[
              {
                key: 'ranking',
                label: `多维度病组经营排行 (${data?.group_ranking?.length || 0})`,
                children: (
                  <Space direction="vertical" size={12} style={{ width: '100%' }}>
                    <Row justify="space-between" align="middle" gutter={[8, 8]}>
                      <Col>
                        <Space wrap size={6}>
                          <Text type="secondary" style={{ fontSize: 12 }}>排序维度：</Text>
                          <Segmented
                            size="small"
                            value={sortBy}
                            onChange={(v) => setSortBy(v as string)}
                            options={[
                              { label: '综合优先级', value: 'priority_score' },
                              { label: '收支差额', value: 'drg_balance' },
                              { label: '亏损病例比', value: 'loss_case_ratio' },
                              { label: '病例数量', value: 'case_count' },
                              { label: '离散度 CV', value: 'cost_cv_pct' },
                              { label: '近期趋势', value: 'trend_delta' },
                            ]}
                          />
                        </Space>
                      </Col>
                      <Col>
                        <Tooltip title={data?.ranking_methodology_notice}>
                          <Text type="secondary" style={{ fontSize: 12, cursor: 'help' }}>
                            <InfoCircleOutlined /> 优先级排序规则说明
                          </Text>
                        </Tooltip>
                      </Col>
                    </Row>

                    <Table
                      rowKey="drg_group_id"
                      size="small"
                      scroll={{ x: 1180 }}
                      pagination={{ pageSize: 12 }}
                      dataSource={data?.group_ranking || []}
                      columns={[
                        {
                          title: '病组代码',
                          dataIndex: 'drg_code',
                          fixed: 'left',
                          width: 96,
                          render: (v) => (
                            <Button type="link" size="small" style={{ padding: 0, fontWeight: 700 }} onClick={() => openGroupDetail(v)}>
                              {v}
                            </Button>
                          ),
                        },
                        { title: '病组名称', dataIndex: 'drg_name', width: 210 },
                        { title: '所属科室', dataIndex: 'department_name', width: 92 },
                        {
                          title: '管理优先级',
                          width: 118,
                          render: (_, r: any) => (
                            <Space size={4}>
                              <Tag color={tierColor(r.priority_tier)} style={{ margin: 0 }}>{r.priority_tier}</Tag>
                              <Text type="secondary" style={{ fontSize: 11 }}>{formatNum(r.priority_score, 1)}</Text>
                            </Space>
                          ),
                        },
                        { title: '病例(可结/未结)', align: 'right', width: 108, render: (_, r: any) => `${r.case_count} (${r.settled_case_count}/${r.unsettled_case_count ?? 0})` },
                        {
                          title: '亏损例比',
                          dataIndex: 'loss_case_ratio_pct',
                          align: 'right',
                          width: 84,
                          render: (v) => (v != null ? `${formatNum(v, 2)}%` : '—'),
                        },
                        {
                          title: '可结算费用(元)',
                          dataIndex: 'actual_total_cost_settled',
                          align: 'right',
                          width: 116,
                          render: (v) => (v != null ? formatNum(v, 2) : '—'),
                        },
                        {
                          title: '全部病例费用(元)',
                          dataIndex: 'actual_total_cost_all',
                          align: 'right',
                          width: 122,
                          render: (v) => (v != null ? formatNum(v, 2) : '—'),
                        },
                        {
                          title: '可结算收支差额(元)',
                          dataIndex: 'drg_balance_settled',
                          align: 'right',
                          width: 132,
                          render: (v) => (v != null ? <span className="tabular-nums" style={negativeStyle(v)}>{formatNum(v, 2)}</span> : '不可计算'),
                        },
                        {
                          title: '结余比',
                          dataIndex: 'surplus_ratio_pct',
                          align: 'right',
                          width: 86,
                          render: (v) => (v != null ? <span className="tabular-nums" style={negativeStyle(v)}>{formatNum(v, 2)}%</span> : '不可计算'),
                        },
                        {
                          title: '费用 CV',
                          dataIndex: 'cost_cv_pct',
                          align: 'right',
                          width: 82,
                          render: (v) => (v != null ? `${formatNum(v, 2)}%` : '—'),
                        },
                        {
                          title: '近期趋势',
                          dataIndex: 'recent_trend_delta_pct',
                          align: 'right',
                          width: 96,
                          render: (v, r: any) => (
                            <span style={negativeStyle(v)}>
                              {v != null ? formatPct(v) : '—'}
                              {r.is_deteriorating ? ' ↓' : ''}
                            </span>
                          ),
                        },
                        {
                          title: '完整率',
                          dataIndex: 'data_completeness_pct',
                          align: 'right',
                          width: 78,
                          render: (v) => (v != null ? `${formatNum(v, 0)}%` : '—'),
                        },
                        {
                          title: '详情',
                          width: 76,
                          align: 'center',
                          render: (_, r: any) => (
                            <Button type="link" size="small" onClick={() => openGroupDetail(r.drg_code)}>
                              进入 <RightOutlined style={{ fontSize: 10 }} />
                            </Button>
                          ),
                        },
                      ]}
                    />
                  </Space>
                ),
              },
              {
                key: 'cross',
                label: `科室 × DRG 交叉分析 (${data?.department_cross?.length || 0})`,
                children: (
                  <Table
                    rowKey="department_id"
                    size="small"
                    pagination={false}
                    scroll={{ x: 900 }}
                    dataSource={data?.department_cross || []}
                    columns={[
                      { title: '住院科室', dataIndex: 'department_name', render: (v) => <strong>{v}</strong> },
                      { title: 'DRG 病组数', dataIndex: 'drg_group_count', align: 'right' },
                      { title: '亏损病组', dataIndex: 'loss_group_count', align: 'right', render: (v) => <Tag color={v > 0 ? 'red' : 'green'}>{v} 组</Tag> },
                      { title: '优先关注组', dataIndex: 'priority_group_count', align: 'right' },
                      { title: '病例(可结/未结)', align: 'right', render: (_, r: any) => `${r.case_count} (${r.settled_case_count}/${r.unsettled_case_count ?? 0})` },
                      { title: '可结算拨付(元)', dataIndex: 'drg_payable_settled', align: 'right', render: (v) => (v != null ? formatNum(v, 2) : '—') },
                      { title: '可结算费用(元)', dataIndex: 'actual_total_cost_settled', align: 'right', render: (v) => (v != null ? formatNum(v, 2) : '—') },
                      { title: '全部病例费用(元)', dataIndex: 'actual_total_cost_all', align: 'right', render: (v) => (v != null ? formatNum(v, 2) : '—') },
                      {
                        title: '可结算收支差额(元)',
                        dataIndex: 'drg_balance_settled',
                        align: 'right',
                        render: (v) => (v != null ? <span style={negativeStyle(v)}>{formatNum(v, 2)}</span> : '不可计算'),
                      },
                      {
                        title: '结余比',
                        dataIndex: 'surplus_ratio_pct',
                        align: 'right',
                        render: (v) => (v != null ? <span style={negativeStyle(v)}>{formatNum(v, 2)}%</span> : '不可计算'),
                      },
                      {
                        title: '数据完整率',
                        dataIndex: 'data_completeness_pct',
                        align: 'right',
                        render: (v) => (v != null ? `${formatNum(v, 2)}%` : '—'),
                      },
                    ]}
                  />
                ),
              },
              {
                key: 'case-structure',
                label: '病例结构全景 (Task 04.2.1)',
                children: (
                  <CaseStructurePanel
                    month={month}
                    departmentId={departmentId}
                    drgVersion={drgVersion}
                    drgCode={drgCodeFilter}
                  />
                ),
              },
              {
                key: 'case-complexity',
                label: '复杂程度特征分层 (Task 04.2.2)',
                children: (
                  <CaseComplexityPanel
                    month={month}
                    departmentId={departmentId}
                    drgVersion={drgVersion}
                    drgCode={drgCodeFilter}
                  />
                ),
              },
              {
                key: 'case-comparability',
                label: '病例可比性与异质性 (Task 04.2.3)',
                children: (
                  <CaseComparabilityPanel
                    month={month}
                    departmentId={departmentId}
                    drgVersion={drgVersion}
                    drgCode={drgCodeFilter}
                  />
                ),
              },
              {
                key: 'case-cost-variance',
                label: '费用差异诊断 (Task 04.2.4)',
                children: (
                  <CaseCostVariancePanel
                    month={month}
                    departmentId={departmentId}
                    drgVersion={drgVersion}
                    drgCode={drgCodeFilter}
                  />
                ),
              },
              {
                key: 'opportunities',
                label: '经营改善机会识别 (Task 04.2.5)',
                children: (
                  <OpportunitiesPanel
                    month={month}
                    departmentId={departmentId}
                    drgVersion={drgVersion}
                    drgCode={drgCodeFilter}
                  />
                ),
              },
            ]}
          />
        </Card>
      </Space>

      {/* Group Detail Drawer (Task 04.1) */}
      <Drawer
        title={
          <Space direction="vertical" size={2}>
            <Breadcrumb
              items={[
                { title: 'DRG 运营驾驶舱' },
                { title: groupDetail?.group?.department_name || '' },
                { title: <strong>{groupDetail?.group?.drg_code || ''}</strong> },
              ]}
            />
            <span>DRG 病组详情 · {groupDetail?.group?.drg_name || ''}</span>
          </Space>
        }
        open={!!groupDetail}
        onClose={() => setGroupDetail(null)}
        width={840}
      >
        <Spin spinning={groupLoading}>
          {groupDetail && (
            <Space direction="vertical" size="middle" style={{ width: '100%' }}>
              <Alert type="warning" showIcon message={`${groupDetail.grouping_scheme} (${groupDetail.policy_status})：${groupDetail.policy_disclaimer}`} />

              <Descriptions bordered size="small" column={3}>
                <Descriptions.Item label="DRG 编码">{groupDetail.group.drg_code}</Descriptions.Item>
                <Descriptions.Item label="所属科室">{groupDetail.group.department_name}</Descriptions.Item>
                <Descriptions.Item label="分组版本">{groupDetail.group.drg_version}</Descriptions.Item>
                <Descriptions.Item label="病例数 / 可结算">{groupDetail.summary.case_count} / {groupDetail.summary.settled_case_count} 例</Descriptions.Item>
                <Descriptions.Item label="基准权重 / 均住">{groupDetail.group.base_weight} / {formatNum(groupDetail.summary.avg_los, 2)} 天</Descriptions.Item>
                <Descriptions.Item label="数据完整率">{formatNum(groupDetail.summary.data_completeness_pct, 2)}%</Descriptions.Item>
                <Descriptions.Item label="可结算拨付总额">{groupDetail.summary.drg_payable_settled != null ? `${formatNum(groupDetail.summary.drg_payable_settled, 2)} 元` : '不可计算'}</Descriptions.Item>
                <Descriptions.Item label="可结算实际费用">{groupDetail.summary.actual_total_cost_settled != null ? `${formatNum(groupDetail.summary.actual_total_cost_settled, 2)} 元` : '不可计算'}</Descriptions.Item>
                <Descriptions.Item label="全部病例费用">{formatNum(groupDetail.summary.actual_total_cost_all, 2)} 元（未结算 {formatNum(groupDetail.summary.actual_total_cost_unsettled, 2)} 元）</Descriptions.Item>
                <Descriptions.Item label="可结算收支差额" span={3}>
                  <span style={negativeStyle(groupDetail.summary.drg_balance_settled)}>
                    {groupDetail.summary.drg_balance_settled != null ? `${formatNum(groupDetail.summary.drg_balance_settled, 2)} 元` : '不可计算'}
                  </span>
                </Descriptions.Item>
              </Descriptions>

              <Card title="8 大标准费用分类构成（Decimal 精确回算，保留未分类项）" size="small">
                <EChartBox option={groupExpBarOption} height={240} />
              </Card>

              <Card title={`病组病例清单（共 ${groupDetail.cases.length} 例，点击病例编号查看基础明细）`} size="small">
                <Table
                  rowKey="case_uid"
                  size="small"
                  scroll={{ x: 760 }}
                  pagination={{ pageSize: 8 }}
                  dataSource={groupDetail.cases}
                  columns={[
                    {
                      title: '病例 UID',
                      dataIndex: 'case_uid',
                      render: (v) => (
                        <Button type="link" size="small" style={{ padding: 0 }} onClick={() => openCasePeek(v)}>
                          {v}
                        </Button>
                      ),
                    },
                    { title: '月份', dataIndex: 'month_key', width: 82 },
                    { title: '复杂度', dataIndex: 'severity_tier', width: 72, render: (v) => v || <Tag>缺失</Tag> },
                    { title: '住院日', dataIndex: 'los_days', align: 'right', width: 64 },
                    { title: '拨付(元)', dataIndex: 'drg_payable', align: 'right', render: (v) => (v != null ? formatNum(v, 2) : <Tag color="orange">缺失</Tag>) },
                    { title: '实际费用(元)', dataIndex: 'actual_total_cost', align: 'right', render: (v) => formatNum(v, 2) },
                    {
                      title: '收支差额(元)',
                      dataIndex: 'drg_balance',
                      align: 'right',
                      render: (v) => (v != null ? <span style={negativeStyle(v)}>{formatNum(v, 2)}</span> : '不可计算'),
                    },
                    { title: '医疗质量状态', dataIndex: 'quality_eval_status', width: 120, render: (v) => <Tag color={v === '无法评价' ? 'default' : 'blue'}>{v}</Tag> },
                  ]}
                />
              </Card>

              <Alert
                type="info"
                showIcon
                icon={<FundProjectionScreenOutlined />}
                message={`下一层入口预留 · ${groupDetail.next_stage_reserved.title}`}
                description={groupDetail.next_stage_reserved.notice}
              />
            </Space>
          )}
        </Spin>
      </Drawer>

      {/* Quick Case Foundation Peek Drawer */}
      <Drawer
        title={`病例基础明细 · ${casePeek?.case?.case_uid || ''}`}
        open={!!casePeek}
        onClose={() => setCasePeek(null)}
        width={720}
      >
        {casePeek && (
          <Space direction="vertical" size="middle" style={{ width: '100%' }}>
            <Descriptions bordered size="small" column={2}>
              <Descriptions.Item label="病例 UID">{casePeek.case.case_uid}</Descriptions.Item>
              <Descriptions.Item label="科室 / 病组">{casePeek.case.department_name} / {casePeek.grouping.drg_code}</Descriptions.Item>
              <Descriptions.Item label="实际费用 / 明细回算">{formatNum(casePeek.settlement.actual_total_cost, 2)} / {formatNum(casePeek.expense_items_sum, 2)} 元</Descriptions.Item>
              <Descriptions.Item label="结余比">{casePeek.settlement.surplus_ratio_pct != null ? `${formatNum(casePeek.settlement.surplus_ratio_pct, 2)}%` : '不可计算'}</Descriptions.Item>
              <Descriptions.Item label="临床复杂度">{casePeek.clinical_profile.complication_level || '缺失'} / {casePeek.clinical_profile.surgery_complexity || '缺失'}</Descriptions.Item>
              <Descriptions.Item label="医疗质量状态">{casePeek.clinical_profile.quality_eval_status}</Descriptions.Item>
            </Descriptions>
            <Table
              rowKey="id"
              size="small"
              pagination={{ pageSize: 10 }}
              dataSource={casePeek.expense_items || []}
              columns={[
                { title: '一级标准分类', dataIndex: 'standard_category', render: (v, r: any) => <Tag color={r.is_unclassified ? 'orange' : 'cyan'}>{v}</Tag> },
                { title: '原始项目名称', dataIndex: 'raw_item_name' },
                { title: '原始金额(元)', dataIndex: 'raw_amount', align: 'right', render: (v) => formatNum(v, 2) },
                { title: '规则版本', dataIndex: 'classification_rule_version', width: 115 },
              ]}
            />
          </Space>
        )}
      </Drawer>
    </Spin>
  );
};
