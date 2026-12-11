import React, { useEffect, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Col,
  Empty,
  Row,
  Select,
  Space,
  Spin,
  Statistic,
  Table,
  Tag,
  Typography,
} from 'antd';
import { ArrowRightOutlined, RadarChartOutlined, SafetyCertificateOutlined } from '@ant-design/icons';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { EChartBox } from '../components/EChartBox';
import { api } from '../services/api';
import { tLabel } from '../utils/zhLabels';

const { Title, Text } = Typography;

export const BusinessCockpitPage: React.FC = () => {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [month, setMonth] = useState<string | undefined>(() => searchParams.get('month') || undefined);
  const [data, setData] = useState<any>(null);
  const [recentExternal, setRecentExternal] = useState<{
    window: string;
    items: Array<{
      id: string;
      source_type: string;
      event_type: string;
      title: string;
      window: string;
      expected_direction: string;
      historical_avg_delta_pct: number | null;
      historical_summary: string;
      advice: string;
    }>;
  } | null>(null);

  const load = async (m?: string) => {
    setLoading(true);
    setError(null);
    try {
      const [res, extRes] = await Promise.all([
        api.get('/api/v1/analysis/cockpit', { params: m ? { month: m } : {} }),
        api.get('/api/v1/hi31/external-events/recent-week-brief').catch(() => null),
      ]);
      setData(res.data);
      if (extRes?.data) {
        setRecentExternal(extRes.data);
      }
    } catch (e: any) {
      setError(e?.response?.data?.detail || '加载医院经营驾驶舱失败');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    const qm = searchParams.get('month');
    if (qm && qm !== month) setMonth(qm);
  }, [searchParams]);

  useEffect(() => {
    load(month);
  }, [month]);

  if (loading && !data) {
    return <Spin size="large" style={{ display: 'block', margin: '80px auto' }} />;
  }
  if (error) {
    return <Alert type="error" showIcon message="加载失败" description={error} />;
  }
  if (!data) {
    return <Empty description="暂无经营数据" />;
  }

  const trendOption = {
    tooltip: { trigger: 'axis' },
    legend: { data: ['医疗收入', '医疗费用', '业务结余'], bottom: 0 },
    grid: { left: 20, right: 24, top: 24, bottom: 38, containLabel: true },
    xAxis: { type: 'category', data: (data.trends || []).map((t: any) => t.month) },
    yAxis: { type: 'value' },
    series: [
      {
        name: '医疗收入',
        type: 'line',
        smooth: true,
        itemStyle: { color: '#0a7e8c' },
        data: (data.trends || []).map((t: any) => Number(t.medical_revenue)),
      },
      {
        name: '医疗费用',
        type: 'line',
        smooth: true,
        itemStyle: { color: '#f59e0b' },
        data: (data.trends || []).map((t: any) => Number(t.medical_expense)),
      },
      {
        name: '业务结余',
        type: 'bar',
        itemStyle: { color: '#15aabf', borderRadius: [4, 4, 0, 0] },
        data: (data.trends || []).map((t: any) => Number(t.operating_balance)),
      },
    ],
  };

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Row justify="space-between" align="middle" gutter={[12, 12]}>
        <Col>
          <Title level={4} style={{ margin: 0, color: '#0f2537' }}>
            医院经营驾驶舱
          </Title>
          <Text type="secondary">
            统一指标口径 · 证据可追溯 · 统计周期：{data.period || '无'}
          </Text>
        </Col>
        <Col>
          <Space>
            <Tag color="blue">仅演示环境</Tag>
            <Select
              placeholder="选择月份"
              value={month || data.period}
              style={{ width: 140 }}
              onChange={(val) => setMonth(val)}
              options={(data.available_months || []).map((m: string) => ({ label: m, value: m }))}
            />
            <Button type="primary" onClick={() => navigate('/executive-briefs')}>
              院长经营速报 <ArrowRightOutlined />
            </Button>
          </Space>
        </Col>
      </Row>

      <Alert
        type={data.data_quality?.status === 'complete' ? 'info' : 'warning'}
        showIcon
        icon={<SafetyCertificateOutlined />}
        message={`数据质量状态：${data.data_quality?.status === 'complete' ? '完整' : '部分待核验'}（未闭环质控项 ${data.data_quality?.unresolved_issues ?? 0} 条）`}
        description={data.data_quality?.confidence_note}
      />

      {(() => {
        const kpiMap = Object.fromEntries((data.kpis || []).map((k: any) => [k.metric_id, Number(k.value || 0)]));
        const isDrgDerived = (kpiMap.outpatient_visits ?? 0) === 0 && (kpiMap.discharges ?? 0) > 0;
        return isDrgDerived ? (
          <Alert
            type="warning"
            showIcon
            message="派生口径提示：当前经营趋势由 DRG 住院结算明细自动派生"
            description="目前仅包含住院 DRG 结算口径（不含门急诊人次与非 DRG 收入）；在「数据中心 / 数据导入」上传医院经营日报后，系统将自动切换为全院财务完整口径。"
          />
        ) : null;
      })()}

      <Row gutter={[16, 16]}>
        {(data.kpis || []).map((kpi: any) => (
          <Col xs={24} sm={12} lg={6} key={kpi.metric_id}>
            <Card bordered={false} style={{ boxShadow: '0 2px 8px rgba(15,37,55,0.04)' }}>
              <Statistic
                title={
                  <Space size={6}>
                    <span>{kpi.metric_name}</span>
                    <Tag color={kpi.data_quality_status === 'complete' ? 'green' : 'orange'}>
                      {tLabel(kpi.data_quality_status)}
                    </Tag>
                  </Space>
                }
                value={Number(kpi.value)}
                precision={kpi.unit === 'yuan' ? 2 : 0}
                prefix={kpi.unit === 'yuan' ? '¥' : undefined}
                suffix={kpi.unit === 'visits' ? '人次' : kpi.unit === 'cases' ? '例' : ''}
              />
              <Text type="secondary" style={{ fontSize: 12 }}>
                指标ID: {kpi.metric_id}
              </Text>
            </Card>
          </Col>
        ))}
      </Row>

      {recentExternal && recentExternal.items.length > 0 && (
        <Card
          title={`近 7 天外部环境与节令波动提示（${recentExternal.window}）`}
          bordered={false}
          style={{ boxShadow: '0 2px 8px rgba(15,37,55,0.04)' }}
          extra={
            <Button type="link" size="small" onClick={() => navigate('/external-events')}>
              外部环境关联分析 <ArrowRightOutlined />
            </Button>
          }
        >
          <Row gutter={[12, 12]}>
            {recentExternal.items.map((item) => {
              const dirColor =
                item.expected_direction === 'up'
                  ? 'volcano'
                  : item.expected_direction === 'down'
                    ? 'blue'
                    : 'default';
              const dirText =
                item.expected_direction === 'up'
                  ? '预计上升'
                  : item.expected_direction === 'down'
                    ? '预计下滑'
                    : '持续关注';
              const srcTag =
                item.source_type === 'seasonal'
                  ? '节令自动识别'
                  : item.source_type === 'trace_ingest_v1'
                    ? 'Trace 推送'
                    : '外部事件';
              return (
                <Col xs={24} md={12} key={item.id}>
                  <Card
                    size="small"
                    style={{ background: '#f9fcfd', border: '1px solid #e6eff4', height: '100%' }}
                  >
                    <Space direction="vertical" size={4} style={{ width: '100%' }}>
                      <Space wrap size={6}>
                        <Tag color={item.source_type === 'seasonal' ? 'cyan' : 'geekblue'}>{srcTag}</Tag>
                        <Tag color={dirColor}>{dirText}</Tag>
                        <Text strong>{item.title}</Text>
                      </Space>
                      <Text style={{ fontSize: 12, color: '#0f2537' }}>{item.historical_summary}</Text>
                      <Text type="secondary" style={{ fontSize: 12 }}>
                        管理提示：{item.advice}
                      </Text>
                    </Space>
                  </Card>
                </Col>
              );
            })}
          </Row>
        </Card>
      )}

      <Row gutter={[16, 16]}>
        <Col xs={24} lg={16}>
          <Card title="月度医疗收入、费用与业务结余趋势" bordered={false}>
            <EChartBox option={trendOption} height={300} />
          </Card>
        </Col>
        <Col xs={24} lg={8}>
          <Card
            title="DRG 智能经营摘要"
            bordered={false}
            extra={
              <Button type="link" size="small" onClick={() => navigate('/drg-intelligence')}>
                进入 DRG <ArrowRightOutlined />
              </Button>
            }
          >
            <Space direction="vertical" size={12} style={{ width: '100%' }}>
              <Statistic
                title="DRG 结算病例数"
                value={data.drg_summary?.case_count ?? 0}
                prefix={<RadarChartOutlined style={{ color: '#0a7e8c' }} />}
              />
              <Statistic
                title="DRG 累计盈亏（元）"
                value={Number(data.drg_summary?.total_profit_loss ?? 0)}
                precision={2}
                prefix="¥"
              />
              <Alert
                type="info"
                showIcon
                message="费用结构快照"
                description={`耗材费用 ¥${data.structure?.consumables_expense ?? '-'} / 非耗材费用 ¥${data.structure?.non_consumables_expense ?? '-'}`}
              />
            </Space>
          </Card>
        </Col>
      </Row>

      <Card
        title="关键经营发现（统一 AnalysisResult）"
        bordered={false}
        extra={
          <Button type="link" onClick={() => navigate('/analysis-workspace')}>
            进入智能经营分析 <ArrowRightOutlined />
          </Button>
        }
      >
        <Table
          size="small"
          rowKey="analysis_id"
          pagination={false}
          dataSource={data.key_findings || []}
          columns={[
            { title: '分析标题', dataIndex: 'title', key: 'title' },
            { title: '摘要', dataIndex: 'summary', key: 'summary' },
            {
              title: '数据质量',
              dataIndex: 'data_quality_status',
              key: 'dq',
              render: (v: string) => <Tag color={v === 'complete' ? 'green' : 'orange'}>{tLabel(v)}</Tag>,
            },
            {
              title: '操作',
              key: 'op',
              render: (_: any, row: any) => (
                <Button
                  size="small"
                  type="link"
                  onClick={() => navigate(`/analysis-workspace?id=${encodeURIComponent(row.analysis_id)}`)}
                >
                  查看证据链
                </Button>
              ),
            },
          ]}
        />
      </Card>

      <Card title="科室经营概览（仅结构观察，不作简单绩效排名）" bordered={false}>
        <Table
          size="small"
          rowKey="department_id"
          pagination={{ pageSize: 6 }}
          dataSource={data.department_overview || []}
          columns={[
            { title: '科室', dataIndex: 'department_name', key: 'department_name' },
            { title: '医疗收入（元）', dataIndex: 'medical_revenue', key: 'medical_revenue' },
            { title: '业务结余（元）', dataIndex: 'operating_balance', key: 'operating_balance' },
            { title: '门急诊人次', dataIndex: 'outpatient_visits', key: 'outpatient_visits' },
            { title: '出院人次', dataIndex: 'discharges', key: 'discharges' },
            {
              title: '可比性说明',
              dataIndex: 'comparability_note',
              key: 'comparability_note',
              render: (t: string) => <Text type="secondary" style={{ fontSize: 12 }}>{t}</Text>,
            },
          ]}
        />
      </Card>
    </Space>
  );
};
