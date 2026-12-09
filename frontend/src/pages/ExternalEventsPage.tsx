import React, { useCallback, useEffect, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Col,
  Descriptions,
  Empty,
  Row,
  Select,
  Space,
  Spin,
  Statistic,
  Table,
  Tag,
  Typography,
  message,
} from 'antd';
import { PlayCircleOutlined, ReloadOutlined } from '@ant-design/icons';
import { api } from '../services/api';

const { Title, Text } = Typography;

interface ExternalEventItem {
  id: number;
  event_id: string;
  event_type: string;
  event_name: string;
  region: string;
  start_time: string;
  end_time: string | null;
  status: string;
  observed_or_forecast: string;
  source: string;
  description: string;
  confidence: string;
  version: number;
  ingest_channel: string;
  version_history: Array<Record<string, unknown>>;
  updated_at: string;
}

interface CorrelationItem {
  id: number;
  event_id: string;
  metric_id: string;
  event_window_days: number;
  reference_window_days: number;
  observed_avg: string | null;
  reference_avg: string | null;
  delta_ratio_pct: string | null;
  correlation_status: string;
  overlapping_events: string[];
  confounding_notes: string;
  analysis_layers: {
    data_batch_version?: string;
    windows?: {
      pre_ref?: { start: string; end: string; avg: string | null; days: number };
      during_event?: { start: string; end: string; avg: string | null; days: number };
      post_recovery?: { start: string; end: string; avg: string | null; days: number };
    };
    observed_facts?: string;
    correlation_evidence?: Array<Record<string, unknown>>;
    analytical_judgment?: string;
  };
  disclaimer: string;
  created_at: string;
}

const EVENT_TYPE_LABEL: Record<string, string> = {
  extreme_weather: '极端天气',
  epidemic: '传染病/流感高发',
  public_holiday: '法定节假日/春节',
  agricultural_season: '农忙节令（春耕/秋收）',
  policy_change: '政策调整',
  public_health: '公共卫生事件',
  traffic_event: '交通出行事件',
  other: '其他事件',
};

const EVENT_STATUS_LABEL: Record<string, string> = {
  ONGOING: '进行中',
  ENDED: '已结束',
  PREDICTED: '预测中',
  RETRACTED: '已撤回',
  CANCELLED: '已取消',
};

const CHANNEL_LABEL: Record<string, string> = {
  trace_ingest_v1: 'Trace 推送',
  seasonal_auto: '节令自动识别',
  manual: '人工录入',
};

const CORR_STATUS_LABEL: Record<string, string> = {
  computed: '已完成对照',
  excluded_forecast: '已排除（预测/撤回）',
  region_unmatched: '区域不匹配',
  insufficient_sample: '样本不足',
};

const METRIC_OPTIONS = [
  { label: '门急诊人次', value: 'hosp_outpatient_visits' },
  { label: '出院人次', value: 'hosp_discharges' },
  { label: '医疗收入（元）', value: 'hosp_medical_revenue' },
];

export const ExternalEventsPage: React.FC = () => {
  const [loading, setLoading] = useState(true);
  const [events, setEvents] = useState<ExternalEventItem[]>([]);
  const [selectedEvent, setSelectedEvent] = useState<ExternalEventItem | null>(null);
  const [correlation, setCorrelation] = useState<CorrelationItem | null>(null);
  const [metricId, setMetricId] = useState('hosp_discharges');
  const [corrLoading, setCorrLoading] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);
  const [scanning, setScanning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadLatestCorrelation = useCallback(async (eventId: string) => {
    setCorrLoading(true);
    try {
      const res = await api.get('/api/v1/hi31/external-correlations', { params: { event_id: eventId, limit: 1 } });
      const items: CorrelationItem[] = res.data.items || [];
      setCorrelation(items[0] || null);
    } catch {
      setCorrelation(null);
    } finally {
      setCorrLoading(false);
    }
  }, []);

  const loadEvents = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.get('/api/v1/hi31/external-events');
      const list: ExternalEventItem[] = res.data.items || [];
      setEvents(list);
      if (list.length > 0) {
        setSelectedEvent((prev) => {
          const next = prev ? list.find((i) => i.event_id === prev.event_id) || list[0] : list[0];
          loadLatestCorrelation(next.event_id);
          return next;
        });
      } else {
        setSelectedEvent(null);
        setCorrelation(null);
      }
    } catch (e: unknown) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      setError(detail || '加载外部事件列表失败');
    } finally {
      setLoading(false);
    }
  }, [loadLatestCorrelation]);

  useEffect(() => {
    loadEvents();
  }, [loadEvents]);

  const handleAutoScanSeasonal = async () => {
    setScanning(true);
    try {
      const res = await api.post('/api/v1/hi31/external-events/auto-scan-seasonal', {
        metric_id: metricId,
      });
      message.success(
        `已自动扫描 ${res.data.events_scanned} 个节令/流感/农忙事件，完成 ${res.data.correlations_computed} 项对照分析`
      );
      await loadEvents();
    } catch (e: unknown) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      message.error(detail || '节令自动分析失败');
    } finally {
      setScanning(false);
    }
  };

  const handleAnalyze = async () => {
    if (!selectedEvent) return;
    setAnalyzing(true);
    try {
      const res = await api.post('/api/v1/hi31/external-correlations/analyze', {
        event_id: selectedEvent.event_id,
        metric_id: metricId,
      });
      setCorrelation(res.data);
      message.success('三层关联对照分析已完成');
    } catch (e: unknown) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      message.error(detail || '关联分析执行失败');
    } finally {
      setAnalyzing(false);
    }
  };

  const traceCount = events.filter((e) => e.ingest_channel === 'trace_ingest_v1').length;

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Space style={{ justifyContent: 'space-between', width: '100%' }} wrap>
        <div>
          <Title level={4} style={{ margin: 0, color: '#0f2537' }}>
            外部环境与医院经营关联分析
          </Title>
          <Text type="secondary">
            独立保存 Trace 外部事件副本 · 执行事件前 / 事件中 / 恢复期三层对照，严禁将同期波动等同于因果关系
          </Text>
        </div>
        <Space wrap>
          <Tag color="blue">仅演示环境</Tag>
          <Tag color={traceCount > 0 ? 'green' : 'default'}>
            {traceCount > 0 ? `Trace 契约 v1 已接入（${traceCount} 条事件）` : 'Trace 契约 v1 就绪（独立离线可用）'}
          </Tag>
          <Button
            type="primary"
            size="small"
            icon={<PlayCircleOutlined />}
            loading={scanning}
            onClick={handleAutoScanSeasonal}
          >
            自动分析春节/流感/农忙波动
          </Button>
          <Button size="small" icon={<ReloadOutlined />} onClick={loadEvents}>
            刷新
          </Button>
        </Space>
      </Space>

      <Alert
        type="warning"
        showIcon
        message="非因果分析与独立解耦边界声明"
        description="Hospital Insight 仅通过版本化 HTTP/JSON 契约接收 Trace 推送的外部事件并独立落库；即使 Trace 离线，本院经营分析仍可独立运行。以下结果仅为时间与区域维度的同期统计关联，不构成因果证明。"
      />

      {error && <Alert type="error" showIcon message={error} />}

      <Row gutter={[16, 16]}>
        <Col xs={24} lg={11}>
          <Card title={`外部事件列表（共 ${events.length} 条）`} bordered={false}>
            {loading ? (
              <Spin />
            ) : events.length === 0 ? (
              <Empty description="暂无外部事件，等待 Trace 推送或人工录入" />
            ) : (
              <Table<ExternalEventItem>
                size="small"
                rowKey="event_id"
                pagination={{ pageSize: 8 }}
                dataSource={events}
                onRow={(row) => ({
                  onClick: () => {
                    setSelectedEvent(row);
                    loadLatestCorrelation(row.event_id);
                  },
                  style: {
                    cursor: 'pointer',
                    background: selectedEvent?.event_id === row.event_id ? '#e6f6f8' : undefined,
                  },
                })}
                columns={[
                  { title: '事件名称', dataIndex: 'event_name' },
                  {
                    title: '通道',
                    dataIndex: 'ingest_channel',
                    width: 92,
                    render: (v: string) => (
                      <Tag color={v === 'trace_ingest_v1' ? 'geekblue' : 'default'}>{CHANNEL_LABEL[v] || v}</Tag>
                    ),
                  },
                  {
                    title: '类型',
                    dataIndex: 'event_type',
                    width: 96,
                    render: (v: string) => <Tag>{EVENT_TYPE_LABEL[v] || v}</Tag>,
                  },
                  {
                    title: '状态',
                    dataIndex: 'status',
                    width: 82,
                    render: (v: string) => (
                      <Tag color={v === 'ONGOING' || v === 'ENDED' ? 'green' : v === 'RETRACTED' ? 'red' : 'orange'}>
                        {EVENT_STATUS_LABEL[v] || v}
                      </Tag>
                    ),
                  },
                  { title: '版本', dataIndex: 'version', width: 64, render: (v: number) => `第 ${v} 版` },
                ]}
              />
            )}
          </Card>
        </Col>
        <Col xs={24} lg={13}>
          <Card
            title="三层对照分析与证据链"
            bordered={false}
            extra={
              selectedEvent && (
                <Space>
                  <Select
                    size="small"
                    style={{ width: 140 }}
                    value={metricId}
                    onChange={setMetricId}
                    options={METRIC_OPTIONS}
                  />
                  <Button
                    size="small"
                    type="primary"
                    icon={<PlayCircleOutlined />}
                    loading={analyzing}
                    onClick={handleAnalyze}
                  >
                    执行三层分析
                  </Button>
                </Space>
              )
            }
          >
            {!selectedEvent ? (
              <Empty description="请选择左侧外部事件查看详情与关联分析" />
            ) : (
              <Space direction="vertical" size={14} style={{ width: '100%' }}>
                <Descriptions bordered size="small" column={2}>
                  <Descriptions.Item label="事件编号">{selectedEvent.event_id}</Descriptions.Item>
                  <Descriptions.Item label="接入通道">
                    <Tag color={selectedEvent.ingest_channel === 'trace_ingest_v1' ? 'geekblue' : 'default'}>
                      {CHANNEL_LABEL[selectedEvent.ingest_channel] || selectedEvent.ingest_channel}
                    </Tag>
                  </Descriptions.Item>
                  <Descriptions.Item label="区域">{selectedEvent.region}</Descriptions.Item>
                  <Descriptions.Item label="来源 / 可信度">
                    {selectedEvent.source}（{selectedEvent.confidence}）
                  </Descriptions.Item>
                  <Descriptions.Item label="发生时间" span={2}>
                    {selectedEvent.start_time.slice(0, 10)} 至 {selectedEvent.end_time ? selectedEvent.end_time.slice(0, 10) : '进行中'}
                  </Descriptions.Item>
                  <Descriptions.Item label="版本与历史">
                    第 {selectedEvent.version} 版（保留历史 {selectedEvent.version_history.length} 条）
                  </Descriptions.Item>
                  <Descriptions.Item label="性质">
                    {selectedEvent.observed_or_forecast === 'forecast' ? '预测事件' : '已观测事件'}
                  </Descriptions.Item>
                </Descriptions>

                {corrLoading ? (
                  <Spin />
                ) : correlation ? (
                  <Space direction="vertical" size={12} style={{ width: '100%' }}>
                    <Row gutter={12}>
                      <Col span={8}>
                        <Card size="small">
                          <Statistic
                            title="事件前基准日均"
                            value={correlation.analysis_layers.windows?.pre_ref?.avg ?? '-'}
                          />
                        </Card>
                      </Col>
                      <Col span={8}>
                        <Card size="small">
                          <Statistic
                            title="事件中观察日均"
                            value={correlation.analysis_layers.windows?.during_event?.avg ?? '-'}
                            suffix={
                              correlation.delta_ratio_pct != null
                                ? `(${Number(correlation.delta_ratio_pct) >= 0 ? '+' : ''}${Number(correlation.delta_ratio_pct).toFixed(2)}%)`
                                : ''
                            }
                          />
                        </Card>
                      </Col>
                      <Col span={8}>
                        <Card size="small">
                          <Statistic
                            title="事件后恢复日均"
                            value={correlation.analysis_layers.windows?.post_recovery?.avg ?? '暂无'}
                          />
                        </Card>
                      </Col>
                    </Row>

                    <Descriptions bordered size="small" column={1}>
                      <Descriptions.Item label="对照状态">
                        <Tag color={correlation.correlation_status === 'computed' ? 'cyan' : 'orange'}>
                          {CORR_STATUS_LABEL[correlation.correlation_status] || correlation.correlation_status}
                        </Tag>
                        {correlation.overlapping_events.length > 0 && (
                          <Text type="secondary" style={{ marginLeft: 8 }}>
                            同期重叠事件：{correlation.overlapping_events.join('、')}
                          </Text>
                        )}
                      </Descriptions.Item>
                      <Descriptions.Item label="第一层 · 观察事实">
                        {correlation.analysis_layers.observed_facts || '-'}
                      </Descriptions.Item>
                      <Descriptions.Item label="第二层 · 混杂与替代解释">
                        {correlation.confounding_notes || '-'}
                      </Descriptions.Item>
                      <Descriptions.Item label="第三层 · 分析判断">
                        {correlation.analysis_layers.analytical_judgment || '-'}
                      </Descriptions.Item>
                    </Descriptions>
                    <Alert type="info" showIcon message={correlation.disclaimer} />
                  </Space>
                ) : (
                  <Alert
                    type="info"
                    showIcon
                    message="该事件尚未生成关联对照记录，点击右上角「执行三层分析」即可测算。"
                  />
                )}
              </Space>
            )}
          </Card>
        </Col>
      </Row>
    </Space>
  );
};
