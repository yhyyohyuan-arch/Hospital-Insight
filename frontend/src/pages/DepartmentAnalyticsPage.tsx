import React, { useEffect, useMemo, useState } from 'react';
import {
  AlertOutlined,
  BarChartOutlined,
  FileTextOutlined,
  RightOutlined,
  TeamOutlined,
} from '@ant-design/icons';
import {
  Alert,
  Breadcrumb,
  Button,
  Card,
  Col,
  Descriptions,
  Drawer,
  List,
  Row,
  Select,
  Space,
  Spin,
  Statistic,
  Table,
  Tabs,
  Tag,
  Typography,
} from 'antd';
import { EChartBox } from '../components/EChartBox';
import { useAuth } from '../context/AuthContext';
import { api } from '../services/api';
import { formatMoney, formatNum, formatPct, negativeStyle } from '../utils/format';

const { Title, Text } = Typography;

const MONTHS_OPTIONS = [
  '2026-11', '2026-10', '2026-09', '2026-08', '2026-07', '2026-06',
  '2026-05', '2026-04', '2026-03', '2026-02', '2026-01', '2025-12',
];

export const DepartmentAnalyticsPage: React.FC = () => {
  const { user, moneyUnit } = useAuth();
  const [month, setMonth] = useState<string>('2026-11');
  const [panorama, setPanorama] = useState<any>(null);
  const [selectedDeptId, setSelectedDeptId] = useState<number | null>(null);
  const [detail, setDetail] = useState<any>(null);
  const [loadingPanorama, setLoadingPanorama] = useState(false);
  const [loadingDetail, setLoadingDetail] = useState(false);

  // Drill-down drawers: DRG Group -> Single Case
  const [groupDrawer, setGroupDrawer] = useState<any>(null);
  const [caseDrawer, setCaseDrawer] = useState<any>(null);
  const [drillLoading, setDrillLoading] = useState(false);

  useEffect(() => {
    setLoadingPanorama(true);
    api
      .get('/api/v1/departments/analytics/panorama', { params: { month } })
      .then((res) => {
        setPanorama(res.data);
        const list = res.data.departments || [];
        if (list.length > 0) {
          setSelectedDeptId((prev) => {
            if (prev && list.some((d: any) => d.department_id === prev)) return prev;
            const preferred = list.find((d: any) => d.department_name === '外二科') || list[0];
            return preferred.department_id;
          });
        }
      })
      .finally(() => setLoadingPanorama(false));
  }, [month]);

  useEffect(() => {
    if (!selectedDeptId) return;
    setLoadingDetail(true);
    api
      .get(`/api/v1/departments/analytics/${selectedDeptId}/detail`, { params: { month } })
      .then((res) => setDetail(res.data))
      .finally(() => setLoadingDetail(false));
  }, [selectedDeptId, month]);

  const openDrgGroup = async (drgCode: string) => {
    setDrillLoading(true);
    try {
      const res = await api.get(`/api/v1/drg/groups/${drgCode}/compare`, {
        params: { department_id: selectedDeptId ?? undefined },
      });
      setGroupDrawer(res.data);
    } finally {
      setDrillLoading(false);
    }
  };

  const openCaseDetail = async (caseNo: string) => {
    setDrillLoading(true);
    try {
      const res = await api.get(`/api/v1/drg/cases/${caseNo}`);
      setCaseDrawer(res.data);
    } finally {
      setDrillLoading(false);
    }
  };

  const trendOption = useMemo(() => {
    const t = detail?.monthly_trend || [];
    const scale = moneyUnit === 'wan' ? 10000 : 1;
    const unit = moneyUnit === 'wan' ? '万元' : '元';
    return {
      tooltip: { trigger: 'axis' },
      legend: { data: ['医疗收入', '医疗支出', '耗材支出'], bottom: 0, icon: 'circle' },
      grid: { left: 62, right: 24, top: 36, bottom: 42 },
      xAxis: { type: 'category', data: t.map((x: any) => x.month) },
      yAxis: { type: 'value', name: unit, splitLine: { lineStyle: { type: 'dashed', color: '#edf3f7' } } },
      series: [
        {
          name: '医疗收入',
          type: 'line',
          smooth: true,
          itemStyle: { color: '#0a7e8c' },
          data: t.map((x: any) => +(x.medical_revenue / scale).toFixed(2)),
        },
        {
          name: '医疗支出',
          type: 'line',
          smooth: true,
          itemStyle: { color: '#3b82f6' },
          data: t.map((x: any) => +(x.medical_expense / scale).toFixed(2)),
        },
        {
          name: '耗材支出',
          type: 'bar',
          barMaxWidth: 20,
          itemStyle: { color: 'rgba(245, 158, 11, 0.78)', borderRadius: [4, 4, 0, 0] },
          data: t.map((x: any) => +(x.consumables_expense / scale).toFixed(2)),
        },
      ],
    };
  }, [detail, moneyUnit]);

  const feePieOption = useMemo(() => {
    const items = detail?.expense_decomposition || [];
    return {
      tooltip: { trigger: 'item', formatter: '{b}: {c}元 ({d}%)' },
      legend: { bottom: 0, type: 'scroll' },
      series: [
        {
          type: 'pie',
          radius: ['42%', '68%'],
          center: ['50%', '44%'],
          data: items.map((x: any) => ({ name: x.category, value: x.total_amount })),
        },
      ],
    };
  }, [detail]);

  const ov = detail?.overview || {};

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      {/* Header Bar */}
      <Card className="meditech-card" styles={{ body: { padding: '16px 20px' } }}>
        <Row justify="space-between" align="middle" gutter={[12, 12]}>
          <Col>
            <Space direction="vertical" size={2}>
              <Title level={4} style={{ margin: 0, color: '#0f2537' }}>
                <TeamOutlined style={{ color: '#0a7e8c', marginRight: 8 }} />
                科室经营分析中心（问题发生在哪里？）
              </Title>
              <Text type="secondary" style={{ fontSize: 12 }}>
                分析路径：全院驾驶舱 <RightOutlined style={{ fontSize: 10 }} /> 科室经营全景 <RightOutlined style={{ fontSize: 10 }} /> 收支与费用拆解 <RightOutlined style={{ fontSize: 10 }} /> 科室 DRG 病组 <RightOutlined style={{ fontSize: 10 }} /> 单病例追溯
              </Text>
            </Space>
          </Col>
          <Col>
            <Space wrap>
              <Text type="secondary" style={{ fontSize: 12 }}>统计月份：</Text>
              <Select
                value={month}
                onChange={setMonth}
                style={{ width: 126 }}
                options={MONTHS_OPTIONS.map((m) => ({ label: m, value: m }))}
              />
              {panorama && (
                <Tag style={{ borderRadius: 20, background: '#e6f6f8', color: '#0a7e8c', border: 'none' }}>
                  覆盖 {panorama.department_count} 科室 · 待关注 {panorama.attention_department_count} 科
                </Tag>
              )}
            </Space>
          </Col>
        </Row>
      </Card>

      {/* 1. Department Panorama Table (Sortable) */}
      <Card
        className="meditech-card"
        size="small"
        title={
          <Space>
            <BarChartOutlined style={{ color: '#0a7e8c' }} />
            <span>一、科室经营全景（支持按收入 / 支出 / 收支差额 / 出院人数 / CMI 排序，点击任意科室进入深度剖析）</span>
          </Space>
        }
      >
        <Spin spinning={loadingPanorama}>
          <Table
            rowKey="department_id"
            size="small"
            scroll={{ x: 1120 }}
            pagination={false}
            dataSource={panorama?.departments || []}
            rowClassName={(r: any) => (r.department_id === selectedDeptId ? 'ant-table-row-selected' : '')}
            onRow={(r: any) => ({
              onClick: () => setSelectedDeptId(r.department_id),
              style: { cursor: 'pointer' },
            })}
            columns={[
              {
                title: '科室名称',
                dataIndex: 'department_name',
                fixed: 'left',
                width: 126,
                render: (v, r: any) => (
                  <Space size={4}>
                    <strong style={{ color: r.department_id === selectedDeptId ? '#0a7e8c' : '#0f2537' }}>{v}</strong>
                    {r.status === 'suspect' && <Tag color="magenta" style={{ margin: 0 }}>存疑</Tag>}
                    {r.status === 'attention' && <Tag color="orange" style={{ margin: 0 }}>关注</Tag>}
                  </Space>
                ),
              },
              {
                title: '属性',
                dataIndex: 'category',
                width: 92,
                render: (v) => (
                  <Tag style={{ border: 'none', borderRadius: 12, background: v.includes('住院') ? '#e6f6f8' : '#f1f5f9', color: v.includes('住院') ? '#0a7e8c' : '#64748b' }}>
                    {v.includes('住院') ? '住院/DRG' : '纯门急诊'}
                  </Tag>
                ),
              },
              {
                title: `医疗收入(${moneyUnit === 'wan' ? '万元' : '元'})`,
                dataIndex: 'medical_revenue',
                align: 'right',
                sorter: (a: any, b: any) => a.medical_revenue - b.medical_revenue,
                render: (v, r: any) => (
                  <div>
                    <div className="tabular-nums">{formatMoney(v, moneyUnit, false)}</div>
                    <div style={{ fontSize: 11, ...negativeStyle(r.revenue_mom_pct) }}>{formatPct(r.revenue_mom_pct)}</div>
                  </div>
                ),
              },
              {
                title: `医疗支出(${moneyUnit === 'wan' ? '万元' : '元'})`,
                dataIndex: 'medical_expense',
                align: 'right',
                sorter: (a: any, b: any) => a.medical_expense - b.medical_expense,
                render: (v, r: any) => (
                  <div>
                    <div className="tabular-nums">{formatMoney(v, moneyUnit, false)}</div>
                    <div style={{ fontSize: 11, ...negativeStyle(r.expense_mom_pct) }}>{formatPct(r.expense_mom_pct)}</div>
                  </div>
                ),
              },
              {
                title: `收支差额(${moneyUnit === 'wan' ? '万元' : '元'})`,
                dataIndex: 'net_surplus',
                align: 'right',
                defaultSortOrder: 'ascend',
                sorter: (a: any, b: any) => a.net_surplus - b.net_surplus,
                render: (v) => <span className="tabular-nums" style={negativeStyle(v)}>{formatMoney(v, moneyUnit, false)}</span>,
              },
              {
                title: '出院人数',
                dataIndex: 'discharges',
                align: 'right',
                sorter: (a: any, b: any) => a.discharges - b.discharges,
                render: (v) => <span className="tabular-nums">{formatNum(v, 2)}</span>,
              },
              {
                title: '平均住院日',
                dataIndex: 'avg_los',
                align: 'right',
                sorter: (a: any, b: any) => (a.avg_los || 0) - (b.avg_los || 0),
                render: (v) => (v != null ? `${formatNum(v, 2)} 天` : '—'),
              },
              {
                title: 'CMI',
                dataIndex: 'cmi',
                align: 'right',
                sorter: (a: any, b: any) => (a.cmi || 0) - (b.cmi || 0),
                render: (v) => (v != null ? formatNum(v, 2) : '—'),
              },
              {
                title: 'DRG病组数',
                dataIndex: 'drg_group_count',
                align: 'right',
                sorter: (a: any, b: any) => a.drg_group_count - b.drg_group_count,
                render: (v) => (v > 0 ? `${v} 组` : '—'),
              },
              {
                title: 'DRG累计盈亏(元)',
                dataIndex: 'drg_profit_loss',
                align: 'right',
                sorter: (a: any, b: any) => (a.drg_profit_loss || 0) - (b.drg_profit_loss || 0),
                render: (v) => (v != null ? <span className="tabular-nums" style={negativeStyle(v)}>{formatNum(v, 2)}</span> : '—'),
              },
              {
                title: '操作',
                width: 82,
                align: 'center',
                render: (_, r: any) => (
                  <Button
                    type={r.department_id === selectedDeptId ? 'primary' : 'link'}
                    size="small"
                    onClick={(e) => {
                      e.stopPropagation();
                      setSelectedDeptId(r.department_id);
                    }}
                  >
                    {r.department_id === selectedDeptId ? '当前选中' : '剖析'}
                  </Button>
                ),
              },
            ]}
          />
        </Spin>
      </Card>

      {/* Deep Analysis Workbench for Selected Department */}
      <Spin spinning={loadingDetail}>
        {detail && (
          <Card
            className="meditech-card"
            title={
              <Space wrap>
                <span style={{ fontSize: 16, fontWeight: 700, color: '#0f2537' }}>
                  当前剖析科室：{detail.department.name}
                </span>
                <Tag color="cyan">{detail.department.category}</Tag>
                <Tag>统计周期：{detail.month}</Tag>
                {user?.role === 'dept_director' && <Tag color="orange">科主任行级隔离模式</Tag>}
              </Space>
            }
          >
            <Row gutter={[12, 12]} style={{ marginBottom: 16 }}>
              <Col xs={12} md={4}>
                <Card size="small" style={{ background: '#f8fbfc' }}>
                  <Statistic
                    title={`医疗收入(${moneyUnit === 'wan' ? '万' : '元'})`}
                    value={formatMoney(ov.medical_revenue, moneyUnit, false)}
                    suffix={<span style={{ fontSize: 12, ...negativeStyle(ov.revenue_mom_pct) }}>{formatPct(ov.revenue_mom_pct)}</span>}
                  />
                </Card>
              </Col>
              <Col xs={12} md={4}>
                <Card size="small" style={{ background: '#f8fbfc' }}>
                  <Statistic
                    title={`医疗支出(${moneyUnit === 'wan' ? '万' : '元'})`}
                    value={formatMoney(ov.medical_expense, moneyUnit, false)}
                    suffix={<span style={{ fontSize: 12, ...negativeStyle(ov.expense_mom_pct) }}>{formatPct(ov.expense_mom_pct)}</span>}
                  />
                </Card>
              </Col>
              <Col xs={12} md={4}>
                <Card size="small" style={{ background: '#f8fbfc' }}>
                  <Statistic
                    title={`收支差额(${moneyUnit === 'wan' ? '万' : '元'})`}
                    value={formatMoney(ov.net_surplus, moneyUnit, false)}
                    valueStyle={negativeStyle(ov.net_surplus)}
                  />
                </Card>
              </Col>
              <Col xs={12} md={4}>
                <Card size="small" style={{ background: '#f8fbfc' }}>
                  <Statistic title="出院人数" value={formatNum(ov.discharges, 2)} suffix="人" />
                </Card>
              </Col>
              <Col xs={12} md={4}>
                <Card size="small" style={{ background: '#f8fbfc' }}>
                  <Statistic title="平均住院日" value={ov.avg_los != null ? formatNum(ov.avg_los, 2) : '—'} suffix={ov.avg_los != null ? '天' : ''} />
                </Card>
              </Col>
              <Col xs={12} md={4}>
                <Card size="small" style={{ background: '#f8fbfc' }}>
                  <Statistic title="CMI / DRG组" value={ov.cmi != null ? `${formatNum(ov.cmi, 2)} / ${ov.drg_group_count}组` : '纯门急诊'} />
                </Card>
              </Col>
            </Row>

            <Tabs
              items={[
                {
                  key: 'rev_exp',
                  label: '二、收支变化与费用拆解',
                  children: (
                    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
                      <Row gutter={[16, 16]}>
                        <Col xs={24} lg={14}>
                          <Card title="近 6 个月收入、支出与耗材趋势" size="small">
                            <EChartBox option={trendOption} height={290} />
                          </Card>
                        </Col>
                        <Col xs={24} lg={10}>
                          <Card title="住院费用大类结构分布" size="small">
                            {detail.expense_decomposition.length > 0 ? (
                              <EChartBox option={feePieOption} height={290} />
                            ) : (
                              <Alert type="info" message="本科室为纯门急诊科室，无住院费用明细清单。" />
                            )}
                          </Card>
                        </Col>
                      </Row>

                      {detail.expense_decomposition.length > 0 && (
                        <Card title="费用大类变化拆解表（当月 vs 上月）" size="small">
                          <Table
                            rowKey="category"
                            size="small"
                            pagination={false}
                            dataSource={detail.expense_decomposition}
                            columns={[
                              { title: '标准费用大类', dataIndex: 'category', render: (v) => <strong>{v}</strong> },
                              { title: '累计总额(元)', dataIndex: 'total_amount', align: 'right', render: (v) => formatNum(v, 2) },
                              { title: '占比(%)', dataIndex: 'ratio_pct', align: 'right', render: (v) => `${formatNum(v, 2)}%` },
                              { title: `上月(${detail.prev_month})`, dataIndex: 'prev_month_amount', align: 'right', render: (v) => formatNum(v, 2) },
                              { title: `本月(${detail.month})`, dataIndex: 'curr_month_amount', align: 'right', render: (v) => formatNum(v, 2) },
                              {
                                title: '环比差额(元)',
                                dataIndex: 'mom_diff',
                                align: 'right',
                                render: (v) => <span style={negativeStyle(v)}>{formatNum(v, 2)}</span>,
                              },
                              {
                                title: '环比变动',
                                dataIndex: 'mom_pct',
                                align: 'right',
                                render: (v) => <span style={negativeStyle(v)}>{formatPct(v)}</span>,
                              },
                            ]}
                          />
                        </Card>
                      )}
                    </Space>
                  ),
                },
                {
                  key: 'drg',
                  label: `三、科室 DRG 病组分析 (${detail.drg_groups.length})`,
                  children: (
                    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
                      <Alert type="info" showIcon message={detail.drg_complexity_notice} />
                      {detail.drg_groups.length > 0 ? (
                        <Table
                          rowKey="drg_code"
                          size="small"
                          scroll={{ x: 920 }}
                          pagination={false}
                          dataSource={detail.drg_groups}
                          columns={[
                            { title: 'DRG 病组', dataIndex: 'drg_code', width: 95, render: (v) => <strong>{v}</strong> },
                            { title: '病组名称', dataIndex: 'drg_name' },
                            { title: '病例数', dataIndex: 'case_count', align: 'right', width: 75 },
                            { title: '收支情况', dataIndex: 'status', width: 85, render: (v) => <Tag color={v === '关注' ? 'red' : 'green'}>{v}</Tag> },
                            { title: 'DRG拨付(元)', dataIndex: 'drg_payable', align: 'right', render: (v) => formatNum(v, 2) },
                            { title: '实际费用(元)', dataIndex: 'total_cost', align: 'right', render: (v) => formatNum(v, 2) },
                            {
                              title: '病组盈亏(元)',
                              dataIndex: 'profit_loss',
                              align: 'right',
                              render: (v) => <span style={negativeStyle(v)}>{formatNum(v, 2)}</span>,
                            },
                            {
                              title: '费用极差 / CV',
                              align: 'right',
                              render: (_, r: any) => `${formatNum(r.cost_spread, 2)} / ${formatNum(r.cost_cv_pct, 2)}%`,
                            },
                            {
                              title: '深度下钻',
                              width: 110,
                              render: (_, r: any) => (
                                <Button type="link" size="small" onClick={() => openDrgGroup(r.drg_code)}>
                                  病组与病例明细
                                </Button>
                              ),
                            },
                          ]}
                        />
                      ) : (
                        <Alert type="warning" message="本科室为纯门急诊科室，不涉及 DRG 住院病组。" />
                      )}
                    </Space>
                  ),
                },
                {
                  key: 'anomalies',
                  label: (
                    <Space size={4}>
                      <AlertOutlined />
                      <span>四、科室异常发现 ({detail.anomalies.length})</span>
                    </Space>
                  ),
                  children: detail.anomalies.length > 0 ? (
                    <List
                      dataSource={detail.anomalies}
                      renderItem={(a: any) => (
                        <List.Item>
                          <Card size="small" style={{ width: '100%', borderLeft: `4px solid ${a.severity === 'anomaly' ? '#cf1322' : a.severity === 'suspect' ? '#d946ef' : '#d97706'}` }}>
                            <Space direction="vertical" size={4} style={{ width: '100%' }}>
                              <Space wrap>
                                <Tag color={a.severity === 'anomaly' ? 'red' : a.severity === 'suspect' ? 'magenta' : 'orange'}>{a.type}</Tag>
                                <strong>{a.title}</strong>
                              </Space>
                              <div><Text type="secondary">数据依据：</Text>{a.evidence}</div>
                              <div><Text type="secondary">统计周期：</Text>{a.period} &nbsp;|&nbsp; <Text type="secondary">规则阈值：</Text>{a.threshold}</div>
                              <div><Text type="secondary">待核查方向：</Text><span style={{ color: '#0a7e8c' }}>{a.verify_direction}</span></div>
                            </Space>
                          </Card>
                        </List.Item>
                      )}
                    />
                  ) : (
                    <Alert type="success" showIcon message="本科室本期未触发确定性规则异常。" />
                  ),
                },
                {
                  key: 'report',
                  label: (
                    <Space size={4}>
                      <FileTextOutlined />
                      <span>五、科室经营分析报告汇总</span>
                    </Space>
                  ),
                  children: (
                    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
                      <Alert type="info" showIcon message={detail.export_roadmap_notice} />
                      <List
                        bordered
                        dataSource={detail.report_sections}
                        renderItem={(sec: any) => (
                          <List.Item>
                            <List.Item.Meta
                              title={<strong>{sec.index}. {sec.title}</strong>}
                              description={<div style={{ color: '#2b4456', lineHeight: 1.7 }}>{sec.content}</div>}
                            />
                          </List.Item>
                        )}
                      />
                    </Space>
                  ),
                },
              ]}
            />
          </Card>
        )}
      </Spin>

      {/* DRG Group Drill-Down Drawer */}
      <Drawer
        title={
          <Space direction="vertical" size={2}>
            <Breadcrumb
              items={[
                { title: '科室经营分析中心' },
                { title: detail?.department?.name || '' },
                { title: <strong>{groupDrawer?.drg_code || ''}</strong> },
              ]}
            />
            <span>病组病例盈亏分布与离散费用拆解</span>
          </Space>
        }
        open={!!groupDrawer}
        onClose={() => setGroupDrawer(null)}
        width={780}
      >
        <Spin spinning={drillLoading}>
          {groupDrawer && (
            <Space direction="vertical" size="middle" style={{ width: '100%' }}>
              <Card title={`完整病案号清单（共 ${groupDrawer.case_count} 例，点击任意病案号追溯单病例明细）`} size="small">
                <Space wrap size={[6, 8]}>
                  {(groupDrawer.cases || []).map((c: any) => (
                    <Tag
                      key={c.case_no}
                      color={c.profit_loss < 0 ? 'red' : 'cyan'}
                      style={{ cursor: 'pointer', borderRadius: 12, padding: '2px 8px' }}
                      onClick={() => openCaseDetail(c.case_no)}
                    >
                      {c.case_no} ({formatNum(c.profit_loss, 2)}元)
                    </Tag>
                  ))}
                </Space>
              </Card>
              <Card title="离散度较高费用项目" size="small">
                <Table
                  rowKey={(r: any) => `${r.standard_category}-${r.sub_category}`}
                  size="small"
                  pagination={false}
                  dataSource={groupDrawer.discrete_items || []}
                  columns={[
                    { title: '标准大类', dataIndex: 'standard_category' },
                    { title: '细分项', dataIndex: 'sub_category' },
                    { title: '均值(元)', dataIndex: 'mean_amount', align: 'right', render: (v) => formatNum(v, 2) },
                    { title: '极差(元)', dataIndex: 'spread', align: 'right', render: (v) => <span style={{ color: '#cf1322', fontWeight: 600 }}>{formatNum(v, 2)}</span> },
                    { title: 'CV', dataIndex: 'cv_pct', align: 'right', render: (v) => `${formatNum(v, 2)}%` },
                  ]}
                />
              </Card>
            </Space>
          )}
        </Spin>
      </Drawer>

      {/* Single Case Detail Drawer */}
      <Drawer
        title={`单病例费用明细追溯 · ${caseDrawer?.case?.case_no || ''}`}
        open={!!caseDrawer}
        onClose={() => setCaseDrawer(null)}
        width={780}
      >
        <Spin spinning={drillLoading}>
          {caseDrawer && (
            <Space direction="vertical" size="middle" style={{ width: '100%' }}>
              <Descriptions bordered size="small" column={3}>
                <Descriptions.Item label="病案号">{caseDrawer.case.case_no}</Descriptions.Item>
                <Descriptions.Item label="科室">{caseDrawer.case.department_name}</Descriptions.Item>
                <Descriptions.Item label="住院医师">{caseDrawer.case.physician_name}</Descriptions.Item>
                <Descriptions.Item label="主诊断" span={2}>{caseDrawer.case.main_diag_code} {caseDrawer.case.main_diag_name}</Descriptions.Item>
                <Descriptions.Item label="住院日">{caseDrawer.case.los_days} 天</Descriptions.Item>
                <Descriptions.Item label="总费用">{formatNum(caseDrawer.case.total_cost, 2)} 元</Descriptions.Item>
                <Descriptions.Item label="DRG拨付">{formatNum(caseDrawer.case.drg_payable, 2)} 元</Descriptions.Item>
                <Descriptions.Item label="个人盈亏">
                  <span style={negativeStyle(caseDrawer.case.profit_loss)}>{formatNum(caseDrawer.case.profit_loss, 2)} 元</span>
                </Descriptions.Item>
              </Descriptions>
              <Table
                rowKey="id"
                size="small"
                pagination={{ pageSize: 10 }}
                dataSource={caseDrawer.fee_items || []}
                columns={[
                  { title: '财务科目', dataIndex: 'financial_subject', width: 100 },
                  { title: '项目名称', dataIndex: 'item_name' },
                  { title: '单价(元)', dataIndex: 'unit_price', align: 'right', render: (v) => formatNum(v, 2) },
                  { title: '数量', dataIndex: 'quantity', align: 'right', render: (v) => formatNum(v, 2) },
                  { title: '金额(元)', dataIndex: 'amount', align: 'right', render: (v) => formatNum(v, 2) },
                ]}
              />
            </Space>
          )}
        </Spin>
      </Drawer>
    </Space>
  );
};
