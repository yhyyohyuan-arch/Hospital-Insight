import React, { useEffect, useMemo, useState } from 'react';
import {
  AlertOutlined,
  CheckCircleOutlined,
  InfoCircleOutlined,
  WarningOutlined,
} from '@ant-design/icons';
import {
  Alert,
  Button,
  Card,
  Col,
  DatePicker,
  Descriptions,
  Drawer,
  List,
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
import { EChartBox } from '../components/EChartBox';
import { useAuth } from '../context/AuthContext';
import { api } from '../services/api';
import { formatMoney, formatNum, formatPct, negativeStyle, STATUS_META } from '../utils/format';

const { Title, Text } = Typography;

export const OverviewPage: React.FC = () => {
  const { user, moneyUnit } = useAuth();
  const [period, setPeriod] = useState<'day' | 'week' | 'month' | 'year'>('month');
  const [anchorDate, setAnchorDate] = useState<Dayjs>(dayjs('2026-11-30'));
  const [departmentId, setDepartmentId] = useState<number | undefined>(
    user?.role === 'dept_director' && user.department_id ? user.department_id : undefined
  );
  const [departments, setDepartments] = useState<any[]>([]);
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [selectedCard, setSelectedCard] = useState<any>(null);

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

  const financeTrendOption = useMemo(() => {
    if (!data?.trend) return {};
    const labels = data.trend.map((t: any) => t.label);
    const scale = moneyUnit === 'wan' ? 10000 : 1;
    const unitLabel = moneyUnit === 'wan' ? '万元' : '元';
    return {
      tooltip: { trigger: 'axis' },
      legend: { data: ['医疗收入', '医疗支出', '耗材支出'], bottom: 0 },
      grid: { left: 56, right: 24, top: 24, bottom: 42 },
      xAxis: { type: 'category', data: labels },
      yAxis: { type: 'value', name: unitLabel },
      series: [
        {
          name: '医疗收入',
          type: 'line',
          smooth: true,
          itemStyle: { color: '#0d7377' },
          data: data.trend.map((t: any) => (t.medical_revenue != null ? +(t.medical_revenue / scale).toFixed(2) : null)),
        },
        {
          name: '医疗支出',
          type: 'line',
          smooth: true,
          itemStyle: { color: '#1890ff' },
          data: data.trend.map((t: any) => (t.medical_expense != null ? +(t.medical_expense / scale).toFixed(2) : null)),
        },
        {
          name: '耗材支出',
          type: 'bar',
          barMaxWidth: 22,
          itemStyle: { color: '#fa8c16' },
          data: data.trend.map((t: any) => (t.consumables_expense != null ? +(t.consumables_expense / scale).toFixed(2) : null)),
        },
      ],
    };
  }, [data, moneyUnit]);

  const volumeTrendOption = useMemo(() => {
    if (!data?.trend) return {};
    const labels = data.trend.map((t: any) => t.label);
    return {
      tooltip: { trigger: 'axis' },
      legend: { data: ['门诊人次', '出院人数', '床位使用率(%)'], bottom: 0 },
      grid: { left: 56, right: 52, top: 24, bottom: 42 },
      xAxis: { type: 'category', data: labels },
      yAxis: [
        { type: 'value', name: '人次/人' },
        { type: 'value', name: '%', max: 110 },
      ],
      series: [
        {
          name: '门诊人次',
          type: 'bar',
          barMaxWidth: 20,
          itemStyle: { color: '#14919b' },
          data: data.trend.map((t: any) => t.outpatient_visits ?? null),
        },
        {
          name: '出院人数',
          type: 'line',
          smooth: true,
          itemStyle: { color: '#722ed1' },
          data: data.trend.map((t: any) => t.discharges ?? null),
        },
        {
          name: '床位使用率(%)',
          type: 'line',
          yAxisIndex: 1,
          smooth: true,
          itemStyle: { color: '#52c41a' },
          data: data.trend.map((t: any) => t.bed_occupancy_rate ?? null),
        },
      ],
    };
  }, [data]);

  const renderCardValue = (card: any) => {
    if (card.current_value === null || card.current_value === undefined) return '暂无数据';
    if (card.is_monetary) return formatMoney(card.current_value, moneyUnit, true);
    return `${formatNum(card.current_value, 2)} ${card.unit}`;
  };

  return (
    <Spin spinning={loading}>
      <Space direction="vertical" size="middle" style={{ width: '100%' }}>
        <Card size="small">
          <Row gutter={[12, 12]} align="middle" justify="space-between">
            <Col xs={24} md={10}>
              <Space direction="vertical" size={2}>
                <Title level={4} style={{ margin: 0, color: '#0b2e33' }}>
                  {data?.hospital_name || '本院'} · 全院经营驾驶舱
                </Title>
                <Text type="secondary" style={{ fontSize: 12 }}>
                  统计周期：{data?.period_label || '-'}（{data?.date_range?.start} ~ {data?.date_range?.end}） · 所有数值均由程序确定性计算
                </Text>
              </Space>
            </Col>
            <Col xs={24} md={14} style={{ textAlign: 'right' }}>
              <Space wrap>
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
                <DatePicker
                  value={anchorDate}
                  onChange={(d) => d && setAnchorDate(d)}
                  allowClear={false}
                />
                <Select
                  style={{ minWidth: 160 }}
                  placeholder="全院（全部14科室）"
                  allowClear={user?.role !== 'dept_director'}
                  disabled={user?.role === 'dept_director'}
                  value={departmentId}
                  onChange={setDepartmentId}
                  options={departments.map((d) => ({
                    label: `${d.name}${d.has_inpatient ? '' : '（纯门急诊）'}`,
                    value: d.id,
                  }))}
                />
              </Space>
            </Col>
          </Row>
        </Card>

        {data?.data_quality && (
          <Alert
            type={data.data_quality.status === 'suspect' ? 'error' : 'info'}
            showIcon
            icon={data.data_quality.status === 'suspect' ? <WarningOutlined /> : <CheckCircleOutlined />}
            message={
              <Space wrap>
                <span>
                  数据质量状态：
                  <strong>{data.data_quality.status === 'suspect' ? '存在数据存疑（已禁用确定性结论）' : '本期完整性校验通过'}</strong>
                </span>
                {data.data_quality.is_demo_included && <Tag color="orange">DEMO 模拟演示数据</Tag>}
                <Tag>未解决质检项：{data.data_quality.total_unresolved_issues}</Tag>
              </Space>
            }
            description={
              data.data_quality.status === 'suspect'
                ? `存疑原因：${data.data_quality.suspect_reasons.join('；')}（可切换至 2026-09 查看五官科预设缺失样例效果）`
                : '提示：选择 2026年09月 可体验系统对预设缺失数据的“数据存疑”拦截效果；点击任意指标卡右上角“口径/出处”可追溯计算公式与原始数据批次。'
            }
          />
        )}

        {/* 8 Core Indicator Cards */}
        <Row gutter={[14, 14]}>
          {(data?.cards || []).map((card: any) => {
            const st = STATUS_META[card.status] || STATUS_META.normal;
            return (
              <Col xs={24} sm={12} lg={6} key={card.code}>
                <Card
                  size="small"
                  hoverable
                  style={{
                    borderTop: `3px solid ${
                      card.status === 'suspect'
                        ? '#eb2f96'
                        : card.status === 'anomaly'
                        ? '#cf1322'
                        : card.status === 'attention'
                        ? '#fa8c16'
                        : '#0d7377'
                    }`,
                  }}
                  title={
                    <Space size={6}>
                      <span>{card.name}</span>
                      <Tag color={st.color}>{st.label}</Tag>
                    </Space>
                  }
                  extra={
                    <Button
                      type="link"
                      size="small"
                      icon={<InfoCircleOutlined />}
                      onClick={() => setSelectedCard(card)}
                    >
                      口径/出处
                    </Button>
                  }
                >
                  <div style={{ fontSize: 22, fontWeight: 700, marginBottom: 8, ...negativeStyle(card.current_value) }}>
                    {renderCardValue(card)}
                  </div>
                  <Row gutter={8} style={{ fontSize: 12 }}>
                    <Col span={12}>
                      <Text type="secondary">环比：</Text>
                      <span style={negativeStyle(card.mom_pct)}>{formatPct(card.mom_pct)}</span>
                    </Col>
                    <Col span={12}>
                      <Text type="secondary">同比：</Text>
                      <span style={negativeStyle(card.yoy_pct)}>{formatPct(card.yoy_pct)}</span>
                    </Col>
                  </Row>
                  {card.consecutive_worsening && (
                    <Tag color="volcano" style={{ marginTop: 8 }}>
                      连续 {data?.thresholds?.consecutive_periods} 周期恶化预警
                    </Tag>
                  )}
                </Card>
              </Col>
            );
          })}
        </Row>

        {/* Trend Charts */}
        <Row gutter={[16, 16]}>
          <Col xs={24} lg={12}>
            <Card title="收支与耗材趋势分析" size="small">
              <EChartBox option={financeTrendOption} height={300} />
            </Card>
          </Col>
          <Col xs={24} lg={12}>
            <Card title="医疗服务量与床位利用趋势" size="small">
              <EChartBox option={volumeTrendOption} height={300} />
            </Card>
          </Col>
        </Row>

        {/* Anomaly Observations */}
        <Card
          title={
            <Space>
              <AlertOutlined style={{ color: '#fa8c16' }} />
              <span>异常指标观察（仅输出客观统计事实与待核实维度）</span>
            </Space>
          }
          size="small"
        >
          {data?.anomalies?.length > 0 ? (
            <List
              dataSource={data.anomalies}
              renderItem={(item: any) => {
                const st = STATUS_META[item.severity] || STATUS_META.attention;
                return (
                  <List.Item>
                    <List.Item.Meta
                      title={
                        <Space>
                          <strong>{item.indicator_name}</strong>
                          <Tag color={st.color}>{st.label}</Tag>
                          {item.mom_pct !== null && (
                            <span style={negativeStyle(item.mom_pct)}>环比 {formatPct(item.mom_pct)}</span>
                          )}
                        </Space>
                      }
                      description={
                        <Space direction="vertical" size={4} style={{ width: '100%' }}>
                          <div>{item.fact_summary}</div>
                          <div>
                            <Text type="secondary">待进一步核实：</Text>
                            {item.items_to_verify.map((v: string) => (
                              <Tag key={v}>{v}</Tag>
                            ))}
                          </div>
                          <Text type="secondary" style={{ fontSize: 12 }}>
                            AI 归因与建议：{item.ai_explanation_reserved}
                          </Text>
                        </Space>
                      }
                    />
                  </List.Item>
                );
              }}
            />
          ) : (
            <Alert type="success" showIcon message="本期核心指标未触发设定阈值预警（以上为统计事实，不含管理建议）。" />
          )}
        </Card>

        {/* Department Breakdown Table */}
        <Card title="科室经营汇总明细（支持科主任行级隔离）" size="small">
          <Table
            rowKey="department_id"
            size="small"
            scroll={{ x: 960 }}
            pagination={false}
            dataSource={data?.department_breakdown || []}
            columns={[
              {
                title: '科室名称',
                dataIndex: 'department_name',
                fixed: 'left',
                render: (v, r: any) => (
                  <Space size={4}>
                    <strong>{v}</strong>
                    {r.is_suspect && <Tag color="magenta">数据存疑</Tag>}
                  </Space>
                ),
              },
              { title: '科室属性', dataIndex: 'category', render: (v) => <Tag color={v.includes('住院') ? 'cyan' : 'default'}>{v}</Tag> },
              { title: '门诊人次', dataIndex: 'outpatient_visits', align: 'right', render: (v) => formatNum(v, 2) },
              { title: '出院人数', dataIndex: 'discharges', align: 'right', render: (v) => formatNum(v, 2) },
              { title: '手术台次', dataIndex: 'surgeries', align: 'right', render: (v) => formatNum(v, 2) },
              { title: '床位使用率(%)', dataIndex: 'bed_occupancy_rate', align: 'right', render: (v) => (v != null ? `${formatNum(v, 2)}%` : '—') },
              { title: '平均住院日(天)', dataIndex: 'avg_los', align: 'right', render: (v) => (v != null ? formatNum(v, 2) : '—') },
              { title: `医疗收入(${moneyUnit === 'wan' ? '万元' : '元'})`, dataIndex: 'medical_revenue', align: 'right', render: (v) => formatMoney(v, moneyUnit, false) },
              { title: `医疗支出(${moneyUnit === 'wan' ? '万元' : '元'})`, dataIndex: 'medical_expense', align: 'right', render: (v) => formatMoney(v, moneyUnit, false) },
              { title: `耗材支出(${moneyUnit === 'wan' ? '万元' : '元'})`, dataIndex: 'consumables_expense', align: 'right', render: (v) => formatMoney(v, moneyUnit, false) },
              {
                title: `收支结余(${moneyUnit === 'wan' ? '万元' : '元'})`,
                dataIndex: 'net_surplus',
                align: 'right',
                render: (v) => <span style={negativeStyle(v)}>{formatMoney(v, moneyUnit, false)}</span>,
              },
            ]}
          />
        </Card>
      </Space>

      {/* Indicator Provenance Drawer */}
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
            <Descriptions.Item label="计算公式">
              <code>{selectedCard.provenance.formula}</code>
            </Descriptions.Item>
            <Descriptions.Item label="数据来源">{selectedCard.provenance.data_source}</Descriptions.Item>
            <Descriptions.Item label="责任部门">{selectedCard.provenance.owner_department}</Descriptions.Item>
            <Descriptions.Item label="校验规则">{selectedCard.provenance.validation_rule}</Descriptions.Item>
            <Descriptions.Item label="口径版本">{selectedCard.provenance.version}</Descriptions.Item>
            <Descriptions.Item label="本次统计区间">{selectedCard.provenance.period_range}</Descriptions.Item>
            <Descriptions.Item label="参与计算记录数">{selectedCard.provenance.record_count} 条</Descriptions.Item>
            <Descriptions.Item label="质检存疑记录数">
              <span style={{ color: selectedCard.provenance.suspect_count > 0 ? '#cf1322' : '#389e0d', fontWeight: 600 }}>
                {selectedCard.provenance.suspect_count} 条
              </span>
            </Descriptions.Item>
            <Descriptions.Item label="溯源数据批次">
              {(selectedCard.provenance.batches || []).map((b: any) => (
                <div key={b.batch_code}>
                  <Tag color={b.is_demo ? 'orange' : 'blue'}>{b.batch_code}</Tag> {b.filename}
                </div>
              ))}
            </Descriptions.Item>
          </Descriptions>
        )}
      </Drawer>
    </Spin>
  );
};
