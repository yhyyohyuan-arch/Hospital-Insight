import React, { useEffect, useMemo, useState } from 'react';
import {
  AlertOutlined,
  ArrowRightOutlined,
  CheckCircleOutlined,
  FundProjectionScreenOutlined,
  InfoCircleOutlined,
  RightOutlined,
  SafetyCertificateOutlined,
  WarningOutlined,
} from '@ant-design/icons';
import {
  Alert,
  Breadcrumb,
  Button,
  Card,
  Col,
  DatePicker,
  Descriptions,
  Drawer,
  Row,
  Segmented,
  Select,
  Space,
  Spin,
  Table,
  Tag,
  Typography,
} from 'antd';
import dayjs, { Dayjs } from 'dayjs';
import { useNavigate } from 'react-router-dom';
import { EChartBox } from '../components/EChartBox';
import { useAuth } from '../context/AuthContext';
import { api } from '../services/api';
import { formatMoney, formatNum, formatPct, negativeStyle, STATUS_META } from '../utils/format';

const { Title, Text } = Typography;

const SectionHeader: React.FC<{ badge: string; title: string; subtitle?: string; extra?: React.ReactNode }> = ({
  badge,
  title,
  subtitle,
  extra,
}) => (
  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8, marginBottom: 10 }}>
    <Space size={10} align="center">
      <span
        style={{
          display: 'inline-flex',
          alignItems: 'center',
          justifyContent: 'center',
          padding: '2px 9px',
          borderRadius: 20,
          background: '#e6f6f8',
          color: '#0a7e8c',
          fontWeight: 700,
          fontSize: 12,
          whiteSpace: 'nowrap',
          flexShrink: 0,
        }}
      >
        {badge}
      </span>
      <span style={{ fontSize: 16, fontWeight: 700, color: '#0f2537' }}>{title}</span>
      {subtitle && <Text type="secondary" style={{ fontSize: 12 }}>{subtitle}</Text>}
    </Space>
    {extra}
  </div>
);

export const OverviewPage: React.FC = () => {
  const { user, moneyUnit } = useAuth();
  const navigate = useNavigate();

  const [period, setPeriod] = useState<'day' | 'week' | 'month' | 'year'>('month');
  const [anchorDate, setAnchorDate] = useState<Dayjs>(dayjs('2026-11-30'));
  const [departmentId, setDepartmentId] = useState<number | undefined>(
    user?.role === 'dept_director' && user.department_id ? user.department_id : undefined
  );
  const [departments, setDepartments] = useState<any[]>([]);
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);

  // Provenance Drawer
  const [selectedCard, setSelectedCard] = useState<any>(null);

  // 4-Level Drill-Down State: Hospital -> Department -> DRG Group -> Single Case
  const [deptDrill, setDeptDrill] = useState<{ dept: any; drgOverview: any } | null>(null);
  const [groupDrill, setGroupDrill] = useState<{ drgCode: string; data: any; fromDept?: string } | null>(null);
  const [caseDrill, setCaseDrill] = useState<{ caseNo: string; detail: any; audit: any; fromGroup?: string } | null>(null);
  const [drillLoading, setDrillLoading] = useState(false);

  useEffect(() => {
    api.get('/api/v1/system/departments').then((res) => setDepartments(res.data));
  }, []);

  useEffect(() => {
    setLoading(true);
    api
      .get('/api/v1/dashboard/overview', {
        params: {
          period,
          anchor_date: anchorDate.format('YYYY-MM-DD'),
          department_id: departmentId,
        },
      })
      .then((res) => setData(res.data))
      .finally(() => setLoading(false));
  }, [period, anchorDate, departmentId]);

  // Drill-down handlers
  const openDeptDrill = async (deptRow: any) => {
    setDrillLoading(true);
    try {
      const res = await api.get('/api/v1/drg/overview', { params: { department_id: deptRow.department_id } });
      setDeptDrill({ dept: deptRow, drgOverview: res.data });
    } finally {
      setDrillLoading(false);
    }
  };

  const openGroupDrill = async (drgCode: string, fromDeptName?: string, scopedDeptId?: number) => {
    setDrillLoading(true);
    try {
      const res = await api.get(`/api/v1/drg/groups/${drgCode}/compare`, {
        params: { department_id: scopedDeptId ?? departmentId },
      });
      setGroupDrill({ drgCode, data: res.data, fromDept: fromDeptName });
    } finally {
      setDrillLoading(false);
    }
  };

  const openCaseDrill = async (caseNo: string, fromGroupCode?: string) => {
    setDrillLoading(true);
    try {
      const [detailRes, auditRes] = await Promise.all([
        api.get(`/api/v1/drg/cases/${caseNo}`),
        api.get(`/api/v1/insurance-audit/cases/${caseNo}`),
      ]);
      setCaseDrill({ caseNo, detail: detailRes.data, audit: auditRes.data, fromGroup: fromGroupCode });
    } finally {
      setDrillLoading(false);
    }
  };

  const handleFocusDrill = (item: any) => {
    if (item.drilldown_type === 'data_center') {
      navigate('/data-center');
    } else if (item.drilldown_type === 'indicator') {
      const matched = (data?.cards || []).find((c: any) => c.code === item.drilldown_target);
      if (matched) setSelectedCard(matched);
    } else if (item.drilldown_type === 'drg_group' && item.drilldown_target) {
      openGroupDrill(item.drilldown_target);
    } else if (item.drilldown_type === 'department' && item.drilldown_target) {
      const deptRow = (data?.department_breakdown || []).find((d: any) => d.department_id === item.drilldown_target);
      if (deptRow) openDeptDrill(deptRow);
    }
  };

  const financeTrendOption = useMemo(() => {
    if (!data?.trend) return {};
    const labels = data.trend.map((t: any) => t.label);
    const scale = moneyUnit === 'wan' ? 10000 : 1;
    const unitLabel = moneyUnit === 'wan' ? '万元' : '元';
    return {
      tooltip: { trigger: 'axis', backgroundColor: '#ffffff', borderColor: '#e6eff4', textStyle: { color: '#0f2537' } },
      legend: { data: ['医疗收入', '医疗支出', '耗材支出'], bottom: 0, icon: 'circle', itemWidth: 8, itemHeight: 8 },
      grid: { left: 64, right: 24, top: 38, bottom: 42 },
      xAxis: { type: 'category', data: labels, axisLine: { lineStyle: { color: '#d9e5ec' } }, axisLabel: { color: '#5c7486' } },
      yAxis: { type: 'value', name: unitLabel, nameTextStyle: { color: '#5c7486' }, splitLine: { lineStyle: { color: '#edf3f7', type: 'dashed' } }, axisLabel: { color: '#5c7486' } },
      series: [
        {
          name: '医疗收入',
          type: 'line',
          smooth: true,
          symbolSize: 6,
          lineStyle: { width: 2.5, color: '#0a7e8c' },
          itemStyle: { color: '#0a7e8c' },
          areaStyle: {
            color: {
              type: 'linear',
              x: 0, y: 0, x2: 0, y2: 1,
              colorStops: [
                { offset: 0, color: 'rgba(10, 126, 140, 0.16)' },
                { offset: 1, color: 'rgba(10, 126, 140, 0.01)' },
              ],
            },
          },
          data: data.trend.map((t: any) => (t.medical_revenue != null ? +(t.medical_revenue / scale).toFixed(2) : null)),
        },
        {
          name: '医疗支出',
          type: 'line',
          smooth: true,
          symbolSize: 6,
          lineStyle: { width: 2, color: '#3b82f6' },
          itemStyle: { color: '#3b82f6' },
          data: data.trend.map((t: any) => (t.medical_expense != null ? +(t.medical_expense / scale).toFixed(2) : null)),
        },
        {
          name: '耗材支出',
          type: 'bar',
          barMaxWidth: 18,
          itemStyle: { color: 'rgba(245, 158, 11, 0.72)', borderRadius: [4, 4, 0, 0] },
          data: data.trend.map((t: any) => (t.consumables_expense != null ? +(t.consumables_expense / scale).toFixed(2) : null)),
        },
      ],
    };
  }, [data, moneyUnit]);

  const volumeTrendOption = useMemo(() => {
    if (!data?.trend) return {};
    const labels = data.trend.map((t: any) => t.label);
    return {
      tooltip: { trigger: 'axis', backgroundColor: '#ffffff', borderColor: '#e6eff4', textStyle: { color: '#0f2537' } },
      legend: { data: ['门诊人次', '出院人数', '床位使用率(%)'], bottom: 0, icon: 'circle', itemWidth: 8, itemHeight: 8 },
      grid: { left: 64, right: 56, top: 38, bottom: 42 },
      xAxis: { type: 'category', data: labels, axisLine: { lineStyle: { color: '#d9e5ec' } }, axisLabel: { color: '#5c7486' } },
      yAxis: [
        { type: 'value', name: '人次/人', nameTextStyle: { color: '#5c7486' }, splitLine: { lineStyle: { color: '#edf3f7', type: 'dashed' } }, axisLabel: { color: '#5c7486' } },
        { type: 'value', name: '%', max: 110, nameTextStyle: { color: '#5c7486' }, splitLine: { show: false }, axisLabel: { color: '#5c7486' } },
      ],
      series: [
        {
          name: '门诊人次',
          type: 'bar',
          barMaxWidth: 18,
          itemStyle: { color: 'rgba(20, 145, 155, 0.78)', borderRadius: [4, 4, 0, 0] },
          data: data.trend.map((t: any) => t.outpatient_visits ?? null),
        },
        {
          name: '出院人数',
          type: 'line',
          smooth: true,
          lineStyle: { width: 2, color: '#6366f1' },
          itemStyle: { color: '#6366f1' },
          data: data.trend.map((t: any) => t.discharges ?? null),
        },
        {
          name: '床位使用率(%)',
          type: 'line',
          yAxisIndex: 1,
          smooth: true,
          lineStyle: { width: 2.5, color: '#10b981' },
          itemStyle: { color: '#10b981' },
          data: data.trend.map((t: any) => t.bed_occupancy_rate ?? null),
        },
      ],
    };
  }, [data]);

  const buildSparkOption = (values: (number | null)[], color: string) => ({
    grid: { left: 2, right: 2, top: 4, bottom: 4 },
    xAxis: { type: 'category', show: false, data: values.map((_, i) => i) },
    yAxis: { type: 'value', show: false, min: 'dataMin', max: 'dataMax' },
    tooltip: { show: false },
    series: [
      {
        type: 'line',
        smooth: true,
        showSymbol: false,
        lineStyle: { width: 2, color },
        areaStyle: { color: `${color}1f` },
        data: values,
      },
    ],
  });

  const renderCardValue = (card: any) => {
    if (card.current_value === null || card.current_value === undefined) return '暂无数据';
    if (card.is_monetary) return formatMoney(card.current_value, moneyUnit, true);
    return `${formatNum(card.current_value, 2)} ${card.unit}`;
  };

  const accentByStatus = (status: string) => {
    if (status === 'suspect') return '#d946ef';
    if (status === 'anomaly') return '#cf1322';
    if (status === 'attention') return '#d97706';
    return '#0a7e8c';
  };

  return (
    <Spin spinning={loading}>
      <Space direction="vertical" size={18} style={{ width: '100%' }}>
        {/* Executive Command Header Strip */}
        <Card className="meditech-card" styles={{ body: { padding: '16px 20px' } }}>
          <Row gutter={[14, 14]} align="middle" justify="space-between">
            <Col xs={24} xl={10}>
              <Space direction="vertical" size={4}>
                <Space size={8} wrap>
                  <Title level={4} style={{ margin: 0, color: '#0f2537', letterSpacing: '-0.2px' }}>
                    {data?.hospital_name || '本院'} · 院长经营决策工作台
                  </Title>
                  {data?.data_quality?.is_demo_included && (
                    <Tag style={{ borderRadius: 20, background: '#fff7e6', color: '#d46b08', border: '1px solid #ffd591' }}>
                      DEMO 模拟数据
                    </Tag>
                  )}
                </Space>
                <Text type="secondary" style={{ fontSize: 12 }}>
                  统计周期：{data?.period_label || '-'}（{data?.date_range?.start} ~ {data?.date_range?.end}） · 数字由程序确定性计算，支持逐层下钻追溯至原始病案号
                </Text>
              </Space>
            </Col>

            <Col xs={24} xl={14} style={{ display: 'flex', justifyContent: 'flex-end', flexWrap: 'wrap', gap: 8 }}>
              <Segmented
                value={period}
                onChange={(v) => setPeriod(v as any)}
                options={[
                  { label: '日', value: 'day' },
                  { label: '周', value: 'week' },
                  { label: '月', value: 'month' },
                  { label: '年', value: 'year' },
                ]}
              />
              <DatePicker value={anchorDate} onChange={(d) => d && setAnchorDate(d)} allowClear={false} />
              <Select
                style={{ minWidth: 168 }}
                placeholder="全院范围（14科室）"
                allowClear={user?.role !== 'dept_director'}
                disabled={user?.role === 'dept_director'}
                value={departmentId}
                onChange={setDepartmentId}
                options={departments.map((d) => ({
                  label: `${d.name}${d.has_inpatient ? '' : '（纯门急诊）'}`,
                  value: d.id,
                }))}
              />
              <Button
                size="middle"
                onClick={() => {
                  setPeriod('month');
                  setAnchorDate(anchorDate.format('YYYY-MM') === '2026-09' ? dayjs('2026-11-30') : dayjs('2026-09-30'));
                }}
              >
                {anchorDate.format('YYYY-MM') === '2026-09' ? '切回 2026-11' : '查看存疑样例 (09月)'}
              </Button>
            </Col>
          </Row>

          {/* Compact Data Quality Status Bar */}
          {data?.data_quality && (
            <div
              style={{
                marginTop: 12,
                padding: '8px 14px',
                borderRadius: 10,
                background: data.data_quality.status === 'suspect' ? '#fff1f0' : '#f2fafb',
                border: `1px solid ${data.data_quality.status === 'suspect' ? '#ffccc7' : '#d5eef2'}`,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                flexWrap: 'wrap',
                gap: 8,
                fontSize: 12.5,
              }}
            >
              <Space size={8} wrap>
                {data.data_quality.status === 'suspect' ? (
                  <WarningOutlined style={{ color: '#cf1322' }} />
                ) : (
                  <CheckCircleOutlined style={{ color: '#0a7e8c' }} />
                )}
                <span style={{ color: '#0f2537', fontWeight: 600 }}>
                  数据质检：{data.data_quality.status === 'suspect' ? '本期检出数据存疑（已禁用确定性结论）' : '本期完整性校验通过'}
                </span>
                {data.data_quality.status === 'suspect' && (
                  <Text type="danger">{data.data_quality.suspect_reasons.join('；')}</Text>
                )}
              </Space>
              <Space size={12}>
                <Text type="secondary">未解决质检项：{data.data_quality.total_unresolved_issues}</Text>
                <Text type="secondary">
                  下钻路径：全院 <RightOutlined style={{ fontSize: 10 }} /> 科室 <RightOutlined style={{ fontSize: 10 }} /> DRG 病组 <RightOutlined style={{ fontSize: 10 }} /> 单病例
                </Text>
              </Space>
            </div>
          )}
        </Card>

        {/* Q1: Hospital Overall Operational Status (8 Core KPI Cards with Sparklines) */}
        <div>
          <SectionHeader
            badge="问题 01"
            title="医院整体经营状况如何？"
            subtitle="8 大核心指标 · 点击右上角“口径/出处”可追溯计算公式与原始数据批次"
          />
          <Row gutter={[14, 14]}>
            {(data?.cards || []).map((card: any) => {
              const st = STATUS_META[card.status] || STATUS_META.normal;
              const accent = accentByStatus(card.status);
              return (
                <Col xs={24} sm={12} lg={6} key={card.code}>
                  <Card
                    className="meditech-kpi-card"
                    size="small"
                    styles={{ body: { padding: '14px 16px' } }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                      <Space size={6}>
                        <span style={{ fontWeight: 600, fontSize: 14, color: '#2b4456' }}>{card.name}</span>
                        <Tag color={st.color} style={{ borderRadius: 12, margin: 0, fontSize: 11 }}>
                          {st.label}
                        </Tag>
                      </Space>
                      <Button
                        type="link"
                        size="small"
                        style={{ padding: 0, fontSize: 12, color: '#0a7e8c' }}
                        icon={<InfoCircleOutlined />}
                        onClick={() => setSelectedCard(card)}
                      >
                        口径/出处
                      </Button>
                    </div>

                    <Row align="middle" gutter={6}>
                      <Col span={16}>
                        <div
                          className="tabular-nums"
                          style={{
                            fontSize: 20,
                            fontWeight: 700,
                            lineHeight: 1.25,
                            whiteSpace: 'nowrap',
                            color: '#0f2537',
                            ...negativeStyle(card.current_value),
                          }}
                        >
                          {renderCardValue(card)}
                        </div>
                      </Col>
                      <Col span={8}>
                        {card.sparkline?.length > 1 && (
                          <EChartBox option={buildSparkOption(card.sparkline, accent)} height={36} />
                        )}
                      </Col>
                    </Row>

                    <div
                      style={{
                        marginTop: 10,
                        paddingTop: 8,
                        borderTop: '1px solid #f0f5f8',
                        display: 'flex',
                        justifyContent: 'space-between',
                        fontSize: 12,
                      }}
                    >
                      <span>
                        <Text type="secondary">环比 </Text>
                        <span className="tabular-nums" style={{ fontWeight: 600, ...negativeStyle(card.mom_pct) }}>
                          {formatPct(card.mom_pct)}
                        </span>
                      </span>
                      <span>
                        <Text type="secondary">同比 </Text>
                        <span className="tabular-nums" style={{ fontWeight: 600, ...negativeStyle(card.yoy_pct) }}>
                          {formatPct(card.yoy_pct)}
                        </span>
                      </span>
                    </div>

                    {card.consecutive_worsening && (
                      <div style={{ marginTop: 8 }}>
                        <Tag color="volcano" style={{ borderRadius: 12, fontSize: 11, margin: 0 }}>
                          连续 {data?.thresholds?.consecutive_periods} 周期恶化预警
                        </Tag>
                      </div>
                    )}
                  </Card>
                </Col>
              );
            })}
          </Row>
        </div>

        {/* Q5 (Elevated for Executive Clarity): Top 3 Management Focus Issues */}
        <div>
          <SectionHeader
            badge="焦点 03"
            title="当前最值得管理层关注的 3 个核心问题"
            subtitle="由规则引擎按客观事实提炼 · 严禁编造建议，AI 归因位待接入 TraceLens 后启用"
          />
          <Row gutter={[14, 14]}>
            {(data?.top_three_focus || []).map((item: any) => {
              const accent = accentByStatus(item.severity);
              return (
                <Col xs={24} md={8} key={item.rank}>
                  <Card
                    className="meditech-card"
                    size="small"
                    style={{ height: '100%', borderLeft: `4px solid ${accent}` }}
                    styles={{ body: { padding: '14px 16px', display: 'flex', flexDirection: 'column', height: '100%' } }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
                      <Space size={6}>
                        <Tag style={{ borderRadius: 12, background: '#f0f5f8', color: '#0f2537', border: 'none', fontWeight: 700 }}>
                          TOP {item.rank}
                        </Tag>
                        <Tag color={item.severity === 'suspect' ? 'magenta' : item.severity === 'anomaly' ? 'error' : 'warning'} style={{ borderRadius: 12 }}>
                          {item.category}
                        </Tag>
                      </Space>
                      <span
                        className="tabular-nums"
                        style={{
                          fontWeight: 700,
                          fontSize: 14,
                          color: item.highlight?.includes('-') || item.severity === 'anomaly' ? '#cf1322' : accent,
                        }}
                      >
                        {item.highlight}
                      </span>
                    </div>

                    <div style={{ fontSize: 15, fontWeight: 700, color: '#0f2537', marginBottom: 6 }}>{item.title}</div>
                    <div style={{ fontSize: 12.5, color: '#486578', lineHeight: 1.55, flex: 1 }}>{item.fact_summary}</div>

                    <div style={{ marginTop: 10, display: 'flex', flexWrap: 'wrap', gap: 4 }}>
                      {(item.verify_points || []).map((vp: string) => (
                        <Tag key={vp} style={{ borderRadius: 12, fontSize: 11, background: '#f6fafc', borderColor: '#dce8ee', color: '#3d5669' }}>
                          待核实：{vp}
                        </Tag>
                      ))}
                    </div>

                    <div
                      style={{
                        marginTop: 12,
                        paddingTop: 10,
                        borderTop: '1px solid #f0f5f8',
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                      }}
                    >
                      <Text type="secondary" style={{ fontSize: 11 }}>
                        AI 建议：待接入 TraceLens
                      </Text>
                      <Button
                        type="link"
                        size="small"
                        style={{ padding: 0, fontWeight: 600, color: '#0a7e8c' }}
                        onClick={() => handleFocusDrill(item)}
                      >
                        下钻核查 <ArrowRightOutlined />
                      </Button>
                    </div>
                  </Card>
                </Col>
              );
            })}
          </Row>
        </div>

        {/* Q2: Revenue & Expense Rationality Trends */}
        <div>
          <SectionHeader
            badge="问题 02"
            title="收入与支出变化是否合理？"
            subtitle="联动观察医疗收入、总支出、耗材支出与同期门急诊/住院业务量变化"
          />
          <Row gutter={[16, 16]}>
            <Col xs={24} lg={12}>
              <Card className="meditech-card" title="医疗收支与耗材支出趋势" size="small">
                <EChartBox option={financeTrendOption} height={300} />
              </Card>
            </Col>
            <Col xs={24} lg={12}>
              <Card className="meditech-card" title="服务量与床位利用率趋势" size="small">
                <EChartBox option={volumeTrendOption} height={300} />
              </Card>
            </Col>
          </Row>
        </div>

        {/* Q3 & Q4: Department Anomalies + Key DRG Groups (Side-by-Side Drill-Down Workbench) */}
        <Row gutter={[16, 16]}>
          <Col xs={24} xl={14}>
            <SectionHeader
              badge="问题 03"
              title="哪些科室出现经营异常？"
              subtitle="点击住院科室“下钻”可直达本科室 DRG 病组与病案号"
            />
            <Card className="meditech-card" size="small">
              <Table
                rowKey="department_id"
                size="small"
                scroll={{ x: 760 }}
                pagination={false}
                dataSource={data?.department_breakdown || []}
                columns={[
                  {
                    title: '科室',
                    dataIndex: 'department_name',
                    fixed: 'left',
                    width: 120,
                    render: (v, r: any) => (
                      <Space size={4}>
                        <strong style={{ color: '#0f2537' }}>{v}</strong>
                        {r.is_suspect && <Tag color="magenta" style={{ margin: 0 }}>存疑</Tag>}
                      </Space>
                    ),
                  },
                  {
                    title: '属性',
                    dataIndex: 'category',
                    width: 96,
                    render: (v) => (
                      <Tag
                        style={{
                          borderRadius: 12,
                          border: 'none',
                          background: v.includes('住院') ? '#e6f6f8' : '#f1f5f9',
                          color: v.includes('住院') ? '#0a7e8c' : '#64748b',
                        }}
                      >
                        {v.includes('住院') ? '住院/DRG' : '纯门急诊'}
                      </Tag>
                    ),
                  },
                  { title: '门诊人次', dataIndex: 'outpatient_visits', align: 'right', render: (v) => <span className="tabular-nums">{formatNum(v, 2)}</span> },
                  { title: '床位率', dataIndex: 'bed_occupancy_rate', align: 'right', render: (v) => (v != null ? `${formatNum(v, 2)}%` : '—') },
                  { title: `收入(${moneyUnit === 'wan' ? '万' : '元'})`, dataIndex: 'medical_revenue', align: 'right', render: (v) => <span className="tabular-nums">{formatMoney(v, moneyUnit, false)}</span> },
                  { title: `耗材(${moneyUnit === 'wan' ? '万' : '元'})`, dataIndex: 'consumables_expense', align: 'right', render: (v) => <span className="tabular-nums">{formatMoney(v, moneyUnit, false)}</span> },
                  {
                    title: `结余(${moneyUnit === 'wan' ? '万' : '元'})`,
                    dataIndex: 'net_surplus',
                    align: 'right',
                    render: (v) => (
                      <span className="tabular-nums" style={negativeStyle(v)}>
                        {formatMoney(v, moneyUnit, false)}
                      </span>
                    ),
                  },
                  {
                    title: '下钻',
                    width: 72,
                    align: 'center',
                    render: (_, r: any) =>
                      r.has_inpatient ? (
                        <Button type="link" size="small" style={{ padding: 0 }} onClick={() => openDeptDrill(r)}>
                          下钻
                        </Button>
                      ) : (
                        <Text type="secondary" style={{ fontSize: 12 }}>—</Text>
                      ),
                  },
                ]}
              />
            </Card>
          </Col>

          <Col xs={24} xl={10}>
            <SectionHeader
              badge="问题 04"
              title="哪些 DRG 病组值得重点关注？"
              subtitle="按盈亏承压排序 · 点击病组追溯完整病案号"
              extra={
                <Button type="link" size="small" onClick={() => navigate('/drg')}>
                  进入完整 DRG 分析 <ArrowRightOutlined />
                </Button>
              }
            />
            <Card className="meditech-card" size="small">
              <Table
                rowKey="drg_code"
                size="small"
                pagination={false}
                scroll={{ x: 460 }}
                dataSource={data?.top_drg_focus || []}
                columns={[
                  {
                    title: 'DRG 病组',
                    render: (_, r: any) => (
                      <div>
                        <strong style={{ color: '#0f2537' }}>{r.drg_code}</strong>{' '}
                        <Text type="secondary" style={{ fontSize: 12 }}>
                          {r.departments.join('、')}
                        </Text>
                        <div style={{ fontSize: 12, color: '#5c7486' }}>{r.drg_name}</div>
                      </div>
                    ),
                  },
                  {
                    title: '例数/亏损',
                    align: 'right',
                    width: 84,
                    render: (_, r: any) => (
                      <span className="tabular-nums">
                        {r.case_count} / <span style={{ color: r.loss_case_count > 0 ? '#cf1322' : '#0a7e8c', fontWeight: 600 }}>{r.loss_case_count}</span>
                      </span>
                    ),
                  },
                  {
                    title: '病组盈亏(元)',
                    dataIndex: 'profit_loss',
                    align: 'right',
                    width: 112,
                    render: (v, r: any) => (
                      <div>
                        <div className="tabular-nums" style={negativeStyle(v)}>{formatNum(v, 2)}</div>
                        <div className="tabular-nums" style={{ fontSize: 11, ...negativeStyle(r.surplus_ratio) }}>
                          {formatNum(r.surplus_ratio, 2)}%
                        </div>
                      </div>
                    ),
                  },
                  {
                    title: '下钻',
                    width: 64,
                    align: 'center',
                    render: (_, r: any) => (
                      <Button type="link" size="small" style={{ padding: 0 }} onClick={() => openGroupDrill(r.drg_code)}>
                        追溯
                      </Button>
                    ),
                  },
                ]}
              />
            </Card>
          </Col>
        </Row>
      </Space>

      {/* Level 1 Provenance Drawer */}
      <Drawer
        title={`指标口径卡与数据出处 · ${selectedCard?.name || ''}`}
        open={!!selectedCard}
        onClose={() => setSelectedCard(null)}
        width={520}
      >
        {selectedCard && (
          <Descriptions column={1} bordered size="small">
            <Descriptions.Item label="指标编码">{selectedCard.code}</Descriptions.Item>
            <Descriptions.Item label="所属维度">{selectedCard.dimension}</Descriptions.Item>
            <Descriptions.Item label="业务定义">{selectedCard.provenance.business_definition}</Descriptions.Item>
            <Descriptions.Item label="计算公式"><code>{selectedCard.provenance.formula}</code></Descriptions.Item>
            <Descriptions.Item label="数据来源">{selectedCard.provenance.data_source}</Descriptions.Item>
            <Descriptions.Item label="责任部门">{selectedCard.provenance.owner_department}</Descriptions.Item>
            <Descriptions.Item label="校验规则">{selectedCard.provenance.validation_rule}</Descriptions.Item>
            <Descriptions.Item label="统计区间">{selectedCard.provenance.period_range}</Descriptions.Item>
            <Descriptions.Item label="参与计算记录">{selectedCard.provenance.record_count} 条</Descriptions.Item>
            <Descriptions.Item label="存疑记录数">
              <span style={{ color: selectedCard.provenance.suspect_count > 0 ? '#cf1322' : '#15803d', fontWeight: 600 }}>
                {selectedCard.provenance.suspect_count} 条
              </span>
            </Descriptions.Item>
            <Descriptions.Item label="溯源批次">
              {(selectedCard.provenance.batches || []).map((b: any) => (
                <div key={b.batch_code}>
                  <Tag color={b.is_demo ? 'orange' : 'blue'}>{b.batch_code}</Tag> {b.filename}
                </div>
              ))}
            </Descriptions.Item>
          </Descriptions>
        )}
      </Drawer>

      {/* Level 2: Department Drill-Down Drawer (全院 -> 科室 -> DRG 病组) */}
      <Drawer
        title={
          <Space direction="vertical" size={2}>
            <Breadcrumb
              items={[
                { title: '全院经营驾驶舱' },
                { title: <strong>{deptDrill?.dept?.department_name || ''}</strong> },
              ]}
            />
            <span style={{ fontSize: 15 }}>科室经营下钻与 DRG 病组分布</span>
          </Space>
        }
        open={!!deptDrill}
        onClose={() => setDeptDrill(null)}
        width={760}
      >
        <Spin spinning={drillLoading}>
          {deptDrill && (
            <Space direction="vertical" size="middle" style={{ width: '100%' }}>
              <Descriptions bordered size="small" column={3}>
                <Descriptions.Item label="科室">{deptDrill.dept.department_name}</Descriptions.Item>
                <Descriptions.Item label="门诊人次">{formatNum(deptDrill.dept.outpatient_visits, 2)}</Descriptions.Item>
                <Descriptions.Item label="床位使用率">
                  {deptDrill.dept.bed_occupancy_rate != null ? `${formatNum(deptDrill.dept.bed_occupancy_rate, 2)}%` : '—'}
                </Descriptions.Item>
                <Descriptions.Item label="医疗收入">{formatMoney(deptDrill.dept.medical_revenue, moneyUnit, true)}</Descriptions.Item>
                <Descriptions.Item label="耗材支出">{formatMoney(deptDrill.dept.consumables_expense, moneyUnit, true)}</Descriptions.Item>
                <Descriptions.Item label="收支结余">
                  <span style={negativeStyle(deptDrill.dept.net_surplus)}>
                    {formatMoney(deptDrill.dept.net_surplus, moneyUnit, true)}
                  </span>
                </Descriptions.Item>
              </Descriptions>

              <Card title="本科室 DRG 病组盈亏明细（点击病组继续下钻至多病例与病案号）" size="small">
                <Table
                  rowKey="drg_code"
                  size="small"
                  pagination={false}
                  dataSource={deptDrill.drgOverview?.group_profit_ranking || []}
                  columns={[
                    { title: 'DRG代码', dataIndex: 'drg_code', width: 90, render: (v) => <strong>{v}</strong> },
                    { title: '病组名称', dataIndex: 'drg_name' },
                    { title: '例数', dataIndex: 'case_count', align: 'right', width: 65 },
                    {
                      title: '总盈亏(元)',
                      dataIndex: 'profit_loss',
                      align: 'right',
                      render: (v) => <span style={negativeStyle(v)}>{formatNum(v, 2)}</span>,
                    },
                    {
                      title: '结余比',
                      dataIndex: 'surplus_ratio',
                      align: 'right',
                      render: (v) => <span style={negativeStyle(v)}>{formatNum(v, 2)}%</span>,
                    },
                    {
                      title: '下钻病组',
                      width: 88,
                      render: (_, r: any) => (
                        <Button
                          type="link"
                          size="small"
                          onClick={() => openGroupDrill(r.drg_code, deptDrill.dept.department_name, deptDrill.dept.department_id)}
                        >
                          查看病例
                        </Button>
                      ),
                    },
                  ]}
                />
              </Card>
            </Space>
          )}
        </Spin>
      </Drawer>

      {/* Level 3: DRG Group Drill-Down Drawer (DRG 病组 -> 完整病案号与费用离散项) */}
      <Drawer
        title={
          <Space direction="vertical" size={2}>
            <Breadcrumb
              items={[
                { title: '全院驾驶舱' },
                ...(groupDrill?.fromDept ? [{ title: groupDrill.fromDept }] : []),
                { title: <strong>{groupDrill?.drgCode || ''}</strong> },
              ]}
            />
            <span style={{ fontSize: 15 }}>DRG 病组下钻 · {groupDrill?.data?.drg_name || ''}</span>
          </Space>
        }
        open={!!groupDrill}
        onClose={() => setGroupDrill(null)}
        width={780}
      >
        <Spin spinning={drillLoading}>
          {groupDrill?.data && (
            <Space direction="vertical" size="middle" style={{ width: '100%' }}>
              <Card title={`完整病案号追溯清单（共 ${groupDrill.data.case_count} 例，点击任意病案号进入单病例拆解）`} size="small">
                <Space wrap size={[6, 8]}>
                  {(groupDrill.data.cases || []).map((c: any) => (
                    <Tag
                      key={c.case_no}
                      color={c.profit_loss < 0 ? 'red' : 'cyan'}
                      style={{ cursor: 'pointer', padding: '2px 8px', borderRadius: 12 }}
                      onClick={() => openCaseDrill(c.case_no, groupDrill.drgCode)}
                    >
                      {c.case_no} ({formatNum(c.profit_loss, 2)}元)
                    </Tag>
                  ))}
                </Space>
              </Card>

              <Card title="病例间离散度偏高费用科目（重点核查差异来源）" size="small">
                <Table
                  rowKey={(r: any) => `${r.standard_category}-${r.sub_category}`}
                  size="small"
                  pagination={false}
                  dataSource={groupDrill.data.discrete_items || []}
                  columns={[
                    { title: '费用大类', dataIndex: 'standard_category' },
                    { title: '细分科目', dataIndex: 'sub_category' },
                    { title: '均值(元)', dataIndex: 'mean_amount', align: 'right', render: (v) => formatNum(v, 2) },
                    { title: '极差(元)', dataIndex: 'spread', align: 'right', render: (v) => <span style={{ color: '#cf1322', fontWeight: 600 }}>{formatNum(v, 2)}</span> },
                    { title: '变异系数', dataIndex: 'cv_pct', align: 'right', render: (v) => `${formatNum(v, 2)}%` },
                  ]}
                />
              </Card>
            </Space>
          )}
        </Spin>
      </Drawer>

      {/* Level 4: Single Case Detail + 5-Reasonableness + Reserved Rectification Tracking Drawer */}
      <Drawer
        title={
          <Space direction="vertical" size={2}>
            <Breadcrumb
              items={[
                { title: '全院驾驶舱' },
                ...(caseDrill?.fromGroup ? [{ title: caseDrill.fromGroup }] : []),
                { title: <strong>{caseDrill?.caseNo || ''}</strong> },
              ]}
            />
            <span style={{ fontSize: 15 }}>单病例费用明细、五合理核查与整改追踪</span>
          </Space>
        }
        open={!!caseDrill}
        onClose={() => setCaseDrill(null)}
        width={800}
      >
        <Spin spinning={drillLoading}>
          {caseDrill?.detail && (
            <Space direction="vertical" size="middle" style={{ width: '100%' }}>
              <Descriptions bordered size="small" column={3}>
                <Descriptions.Item label="病案号">{caseDrill.detail.case.case_no}</Descriptions.Item>
                <Descriptions.Item label="科室">{caseDrill.detail.case.department_name}</Descriptions.Item>
                <Descriptions.Item label="住院医师">{caseDrill.detail.case.physician_name}</Descriptions.Item>
                <Descriptions.Item label="主诊断" span={2}>
                  {caseDrill.detail.case.main_diag_code} {caseDrill.detail.case.main_diag_name}
                </Descriptions.Item>
                <Descriptions.Item label="住院天数">{caseDrill.detail.case.los_days} 天</Descriptions.Item>
                <Descriptions.Item label="实际费用">{formatNum(caseDrill.detail.case.total_cost, 2)} 元</Descriptions.Item>
                <Descriptions.Item label="DRG 拨付">{formatNum(caseDrill.detail.case.drg_payable, 2)} 元</Descriptions.Item>
                <Descriptions.Item label="个人盈亏">
                  <span style={negativeStyle(caseDrill.detail.case.profit_loss)}>
                    {formatNum(caseDrill.detail.case.profit_loss, 2)} 元
                  </span>
                </Descriptions.Item>
              </Descriptions>

              {caseDrill.audit && (
                <Card
                  title={
                    <Space>
                      <SafetyCertificateOutlined style={{ color: '#0a7e8c' }} />
                      <span>医保五合理核查摘要（{caseDrill.audit.overall_level}）</span>
                    </Space>
                  }
                  size="small"
                >
                  <Space wrap style={{ marginBottom: 8 }}>
                    {(caseDrill.audit.dimensions || []).map((d: any) => (
                      <Tag
                        key={d.dimension}
                        color={d.verdict === '明确异常' ? 'red' : d.verdict === '疑似风险' ? 'orange' : 'default'}
                      >
                        {d.dimension}：{d.verdict}
                      </Tag>
                    ))}
                  </Space>
                </Card>
              )}

              <Card title="单病例费用明细构成" size="small">
                <Table
                  rowKey="id"
                  size="small"
                  pagination={{ pageSize: 8 }}
                  dataSource={caseDrill.detail.fee_items || []}
                  columns={[
                    { title: '财务科目', dataIndex: 'financial_subject', width: 100 },
                    { title: '项目名称', dataIndex: 'item_name' },
                    { title: '单价(元)', dataIndex: 'unit_price', align: 'right', render: (v) => formatNum(v, 2) },
                    { title: '数量', dataIndex: 'quantity', align: 'right', render: (v) => formatNum(v, 2) },
                    { title: '金额(元)', dataIndex: 'amount', align: 'right', render: (v) => formatNum(v, 2) },
                  ]}
                />
              </Card>

              <Alert
                type="info"
                showIcon
                icon={<FundProjectionScreenOutlined />}
                message="第 5 层 · 整改建议与追踪（预留接口）"
                description={`${caseDrill.detail.ai_reserved_notice} 当前仅展示经程序核算的客观费用明细与合规核查事实，不自动输出管理或用药建议。`}
              />
            </Space>
          )}
        </Spin>
      </Drawer>
    </Spin>
  );
};
