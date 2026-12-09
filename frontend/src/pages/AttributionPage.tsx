import React, { useCallback, useEffect, useState } from 'react';
import { Alert, Button, Card, Descriptions, Empty, Input, Select, Space, Table, Tag, Typography, message } from 'antd';
import { PlayCircleOutlined, ReloadOutlined } from '@ant-design/icons';
import { api } from '../services/api';
import { useAuth } from '../context/AuthContext';
import { SplitWorkbench } from '../components/SplitWorkbench';

const { Title } = Typography;

const METRIC_LABEL: Record<string, string> = {
  hosp_medical_revenue: '医疗收入',
  hosp_operating_balance: '医疗业务结余',
  hosp_outpatient_visits: '门急诊人次',
  hosp_discharges: '出院人次',
  cost_total_actual: '实际医疗总费用',
  cost_avg_per_case: '次均住院费用',
};

const CALIBER_LABEL: Record<string, string> = {
  operation_daily: '经营日报口径',
  drg_settlement: 'DRG 结算口径',
};

const DRILL_LABEL: Record<string, string> = {
  department: '按科室加性',
  drg_group: '按 DRG 病组（Bennet）',
  expense_category: '按 8 大费用',
};

const QUALITY_LABEL: Record<string, string> = {
  high_quality: '高质量',
  partial_attribution: '部分归因',
  not_attributable: '不可归因',
};

const CONSERVATION_LABEL: Record<string, string> = {
  passed: '通过',
  failed: '未通过',
  not_applicable: '不适用',
};

const ATTR_STATUS_LABEL: Record<string, string> = {
  completed: '已完成',
  partial_attribution: '部分归因',
  not_attributable: '不可归因',
  failed: '校验失败',
};

interface AttributionRun {
  id: number;
  run_code: string;
  metric_id: string;
  source_caliber: string;
  base_period: string;
  target_period: string;
  drill_dimension: string;
  total_delta: string | null;
  attribution_status: string;
  quality_grade: string;
  conservation_status: string;
  factors: Array<{
    factor_key: string;
    label: string;
    effect_type: string;
    contribution_display: string | null;
    share_pct: string | null;
  }>;
  disclaimer: string;
}

export const AttributionPage: React.FC = () => {
  const { user } = useAuth();
  const isDeptDirector = user?.role === 'dept_director' && user.department_id != null;
  const [runs, setRuns] = useState<AttributionRun[]>([]);
  const [selected, setSelected] = useState<AttributionRun | null>(null);
  const [loading, setLoading] = useState(false);
  const [running, setRunning] = useState(false);
  const [metricId, setMetricId] = useState(isDeptDirector ? 'cost_total_actual' : 'hosp_medical_revenue');
  const [drillDim, setDrillDim] = useState(isDeptDirector ? 'drg_group' : 'department');
  const [basePeriod, setBasePeriod] = useState('2026-01');
  const [targetPeriod, setTargetPeriod] = useState('2026-02');

  const loadRuns = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.get('/api/v1/hi31/attributions');
      const list: AttributionRun[] = res.data.items || [];
      setRuns(list);
      setSelected((prev) => (!prev ? list[0] || null : list.find((i) => i.id === prev.id) || list[0] || null));
    } catch {
      message.error('加载归因记录失败');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (isDeptDirector && drillDim === 'department') {
      setDrillDim('drg_group');
      setMetricId('cost_total_actual');
    }
  }, [isDeptDirector, drillDim]);

  useEffect(() => {
    loadRuns();
  }, [loadRuns]);

  const handleRun = async () => {
    setRunning(true);
    try {
      const isDept = user?.role === 'dept_director' && user.department_id != null;
      const res = await api.post('/api/v1/hi31/attributions/run', {
        metric_id: metricId,
        base_period: basePeriod,
        target_period: targetPeriod,
        scope_type: isDept ? 'department' : 'hospital',
        scope_id: isDept ? String(user.department_id) : 'ALL',
        drill_dimension: drillDim,
      });
      message.success(`归因完成：${res.data.run_code}（${QUALITY_LABEL[res.data.quality_grade] || res.data.quality_grade}）`);
      setSelected(res.data);
      await loadRuns();
    } catch (err: unknown) {
      const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      message.error(detail || '归因计算失败');
    } finally {
      setRunning(false);
    }
  };

  const toolbar = (
    <Space wrap>
      <Title level={5} style={{ margin: 0, color: '#0f2537' }}>
        多维归因分析
      </Title>
      <Select
        size="small"
        style={{ width: 170 }}
        value={metricId}
        onChange={setMetricId}
        options={[
          { label: '医疗收入 (日报)', value: 'hosp_medical_revenue' },
          { label: '医疗业务结余 (日报)', value: 'hosp_operating_balance' },
          { label: '实际医疗总费用 (DRG)', value: 'cost_total_actual' },
          { label: '次均住院费用 (DRG)', value: 'cost_avg_per_case' },
        ]}
      />
      <Select
        size="small"
        style={{ width: 130 }}
        value={drillDim}
        onChange={setDrillDim}
        options={[
          { label: '按科室加性', value: 'department', disabled: isDeptDirector },
          { label: '按 DRG 病组（Bennet）', value: 'drg_group' },
          { label: '按 8 大费用', value: 'expense_category' },
        ]}
      />
      <Input size="small" style={{ width: 95 }} value={basePeriod} onChange={(e) => setBasePeriod(e.target.value)} />
      <Input size="small" style={{ width: 95 }} value={targetPeriod} onChange={(e) => setTargetPeriod(e.target.value)} />
      <Button size="small" type="primary" icon={<PlayCircleOutlined />} loading={running} onClick={handleRun}>
        执行归因
      </Button>
      <Button size="small" icon={<ReloadOutlined />} onClick={loadRuns}>
        刷新
      </Button>
    </Space>
  );

  const main = (
    <Card bordered={false} style={{ borderRadius: 10 }}>
      <Table<AttributionRun>
        rowKey="id"
        loading={loading}
        dataSource={runs}
        size="small"
        onRow={(r) => ({
          onClick: () => setSelected(r),
          style: { cursor: 'pointer', background: selected?.id === r.id ? '#e6f6f8' : undefined },
        })}
        columns={[
          { title: '批次号', dataIndex: 'run_code', width: 150 },
          { title: '指标', dataIndex: 'metric_id', render: (v: string) => METRIC_LABEL[v] || v },
          { title: '对比周期', render: (_, r) => `${r.base_period} → ${r.target_period}` },
          { title: '下钻维度', dataIndex: 'drill_dimension', width: 150, render: (v: string) => DRILL_LABEL[v] || v },
          {
            title: '质量等级',
            dataIndex: 'quality_grade',
            render: (v: string) => <Tag color={v === 'high_quality' ? 'green' : 'orange'}>{QUALITY_LABEL[v] || v}</Tag>,
          },
          {
            title: '守恒校验',
            dataIndex: 'conservation_status',
            render: (v: string) => <Tag color={v === 'passed' ? 'cyan' : 'red'}>{CONSERVATION_LABEL[v] || v}</Tag>,
          },
        ]}
      />
    </Card>
  );

  const aside = selected ? (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      <Alert type="info" showIcon message={selected.disclaimer} />
      <Descriptions title={`归因结果 ${selected.run_code}`} column={1} size="small" bordered>
        <Descriptions.Item label="指标 / 口径">
          {METRIC_LABEL[selected.metric_id] || selected.metric_id}（{CALIBER_LABEL[selected.source_caliber] || selected.source_caliber}）
        </Descriptions.Item>
        <Descriptions.Item label="总变化量">{selected.total_delta ?? '-'}</Descriptions.Item>
        <Descriptions.Item label="状态 / 守恒">
          {ATTR_STATUS_LABEL[selected.attribution_status] || selected.attribution_status} /{' '}
          {CONSERVATION_LABEL[selected.conservation_status] || selected.conservation_status}
        </Descriptions.Item>
      </Descriptions>
      <Card size="small" title="因子贡献分解">
        <Table
          rowKey="factor_key"
          size="small"
          pagination={false}
          dataSource={selected.factors}
          columns={[
            { title: '因子', dataIndex: 'label' },
            { title: '贡献值', dataIndex: 'contribution_display', width: 100 },
            { title: '占比%', dataIndex: 'share_pct', width: 80 },
          ]}
        />
      </Card>
    </Space>
  ) : (
    <Empty description="选择或运行一次归因查看因子贡献" />
  );

  return <SplitWorkbench toolbar={toolbar} main={main} aside={aside} asideTitle="归因因子与守恒验证" />;
};
