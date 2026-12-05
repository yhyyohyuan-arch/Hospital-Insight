import React, { useEffect, useState } from 'react';
import { Alert, Card, Col, Row, Select, Slider, Space, Spin, Table, Tag, Typography } from 'antd';
import { EChartBox } from '../components/EChartBox';
import { api } from '../services/api';

const { Title, Text } = Typography;

export const ForecastSimulationPage: React.FC = () => {
  const [loading, setLoading] = useState(true);
  const [metricId, setMetricId] = useState('hosp_medical_revenue');
  const [horizon, setHorizon] = useState(3);
  const [deltaPct, setDeltaPct] = useState(0);
  const [data, setData] = useState<any>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    api
      .get('/api/v1/forecasts/simulate', {
        params: { metric_id: metricId, horizon_months: horizon, growth_delta_pct: deltaPct },
      })
      .then((res) => {
        if (active) setData(res.data);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [metricId, horizon, deltaPct]);

  const chartOption = data?.status === 'available'
    ? {
        tooltip: { trigger: 'axis' },
        legend: { data: ['历史实际', '基准外推', '情景模拟'], bottom: 0 },
        xAxis: {
          type: 'category',
          data: [
            ...(data.history || []).map((h: any) => h.month),
            ...(data.forecast || []).map((f: any) => f.month),
          ],
        },
        yAxis: { type: 'value' },
        series: [
          {
            name: '历史实际',
            type: 'line',
            itemStyle: { color: '#0a7e8c' },
            data: [
              ...(data.history || []).map((h: any) => Number(h.actual)),
              ...(data.forecast || []).map(() => null),
            ],
          },
          {
            name: '基准外推',
            type: 'line',
            lineStyle: { type: 'dashed' },
            itemStyle: { color: '#64748b' },
            data: [
              ...(data.history || []).map(() => null),
              ...(data.forecast || []).map((f: any) => Number(f.baseline)),
            ],
          },
          {
            name: '情景模拟',
            type: 'line',
            itemStyle: { color: '#f59e0b' },
            data: [
              ...(data.history || []).map(() => null),
              ...(data.forecast || []).map((f: any) => Number(f.simulated)),
            ],
          },
        ],
      }
    : null;

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Space style={{ justifyContent: 'space-between', width: '100%' }}>
        <div>
          <Title level={4} style={{ margin: 0, color: '#0f2537' }}>
            经营预测与情景模拟
          </Title>
          <Text type="secondary">
            确定性线性漂移外推 · 敏感性情景调节 · 显式置信区间与假设声明
          </Text>
        </div>
        <Tag color="blue">DEMO_ONLY 演示预测</Tag>
      </Space>

      <Alert
        type="warning"
        showIcon
        message="预测边界与不确定性声明"
        description={(data?.assumptions || ['DEMO_ONLY 演示模拟，不代表真实医院财务预测。']).join(' ')}
      />

      <Card variant="borderless">
        <Row gutter={16} align="middle">
          <Col xs={24} md={8}>
            <Text strong>预测指标：</Text>
            <Select
              style={{ width: '100%', marginTop: 6 }}
              value={metricId}
              onChange={setMetricId}
              options={[
                { label: '医疗收入 (hosp_medical_revenue)', value: 'hosp_medical_revenue' },
                { label: '医疗业务结余 (hosp_operating_balance)', value: 'hosp_operating_balance' },
                { label: '门急诊人次 (hosp_outpatient_visits)', value: 'hosp_outpatient_visits' },
                { label: '出院人次 (hosp_discharges)', value: 'hosp_discharges' },
              ]}
            />
          </Col>
          <Col xs={24} md={6}>
            <Text strong>预测期数（月）：</Text>
            <Select
              style={{ width: '100%', marginTop: 6 }}
              value={horizon}
              onChange={setHorizon}
              options={[
                { label: '未来 3 个月', value: 3 },
                { label: '未来 6 个月', value: 6 },
              ]}
            />
          </Col>
          <Col xs={24} md={10}>
            <Text strong>情景假设调节（{deltaPct >= 0 ? `+${deltaPct}%` : `${deltaPct}%`}）：</Text>
            <Slider min={-20} max={20} value={deltaPct} onChange={setDeltaPct} />
          </Col>
        </Row>
      </Card>

      <Card variant="borderless" title="趋势预测与情景对照">
        {loading ? (
          <Spin style={{ display: 'block', margin: '40px auto' }} />
        ) : chartOption ? (
          <>
            <EChartBox option={chartOption} height={280} />
            <Table
              size="small"
              rowKey="month"
              pagination={false}
              style={{ marginTop: 16 }}
              dataSource={data.forecast || []}
              columns={[
                { title: '预测月份', dataIndex: 'month', key: 'month' },
                { title: '基准预测', dataIndex: 'baseline', key: 'baseline' },
                { title: '情景模拟值', dataIndex: 'simulated', key: 'simulated' },
                { title: '置信下界 (-8%)', dataIndex: 'ci_low', key: 'ci_low' },
                { title: '置信上界 (+8%)', dataIndex: 'ci_high', key: 'ci_high' },
              ]}
            />
          </>
        ) : (
          <Alert type="info" message={data?.message || '样本不足'} />
        )}
      </Card>
    </Space>
  );
};

export default ForecastSimulationPage;
