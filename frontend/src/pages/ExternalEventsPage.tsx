import React, { useEffect, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Col,
  Descriptions,
  Row,
  Space,
  Spin,
  Statistic,
  Table,
  Tag,
  Typography,
} from 'antd';
import { api } from '../services/api';

const { Title, Text } = Typography;

export const ExternalEventsPage: React.FC = () => {
  const [loading, setLoading] = useState(true);
  const [events, setEvents] = useState<any[]>([]);
  const [selected, setSelected] = useState<any>(null);
  const [corrLoading, setCorrLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadEvents = async () => {
    setLoading(true);
    try {
      const res = await api.get('/api/v1/external-events');
      const list = res.data.items || [];
      setEvents(list);
      if (list.length > 0) {
        loadCorrelation(list[0].event_id);
      }
    } catch (e: any) {
      setError(e?.response?.data?.detail || '加载外部事件列表失败');
    } finally {
      setLoading(false);
    }
  };

  const loadCorrelation = async (eventId: string) => {
    setCorrLoading(true);
    try {
      const res = await api.get(`/api/v1/external-events/${encodeURIComponent(eventId)}/correlation`);
      setSelected(res.data);
    } catch (e: any) {
      setError(e?.response?.data?.detail || '加载关联分析失败');
    } finally {
      setCorrLoading(false);
    }
  };

  useEffect(() => {
    loadEvents();
  }, []);

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Space style={{ justifyContent: 'space-between', width: '100%' }}>
        <div>
          <Title level={4} style={{ margin: 0, color: '#0f2537' }}>
            外部环境与医院经营关联分析
          </Title>
          <Text type="secondary">
            遵循 Stage A ExternalEvent 契约 · 仅演示时间窗口关联观察，严禁将同期变化等同于因果关系
          </Text>
        </div>
        <Space>
          <Tag color="blue">DEMO_ONLY</Tag>
          <Tag color="default">Trace 未直连</Tag>
        </Space>
      </Space>

      <Alert
        type="warning"
        showIcon
        message="非因果分析边界声明"
        description="本模块仅展示外部事件窗口与前期等长窗口的医院指标同期对照（temporal_association），未连接真实 Trace 数据源，不构成因果归因证明。"
      />

      {error && <Alert type="error" showIcon message={error} />}

      <Row gutter={[16, 16]}>
        <Col xs={24} lg={11}>
          <Card title="外部事件列表（模拟 Trace 契约输入）" bordered={false}>
            {loading ? (
              <Spin />
            ) : (
              <Table
                size="small"
                rowKey="event_id"
                pagination={false}
                dataSource={events}
                columns={[
                  { title: '事件名称', dataIndex: 'event_name', key: 'event_name' },
                  { title: '类型', dataIndex: 'event_type', key: 'event_type', render: (v) => <Tag>{v}</Tag> },
                  { title: '状态', dataIndex: 'status', key: 'status', render: (v) => <Tag color={v === 'observed' ? 'green' : 'blue'}>{v}</Tag> },
                  { title: '版本', dataIndex: 'version', key: 'version', render: (v) => `v${v}` },
                  {
                    title: '关联',
                    key: 'op',
                    render: (_: any, row: any) => (
                      <Button type="link" size="small" onClick={() => loadCorrelation(row.event_id)}>
                        查看关联
                      </Button>
                    ),
                  },
                ]}
              />
            )}
          </Card>
        </Col>
        <Col xs={24} lg={13}>
          <Card title="事件窗口前后对照与证据链" bordered={false}>
            {corrLoading ? (
              <Spin />
            ) : selected ? (
              <Space direction="vertical" size={14} style={{ width: '100%' }}>
                <Descriptions bordered size="small" column={2}>
                  <Descriptions.Item label="事件">{selected.event.event_name}</Descriptions.Item>
                  <Descriptions.Item label="区域">{selected.event.region_code}</Descriptions.Item>
                  <Descriptions.Item label="事件窗口">{selected.window_comparison.event_window}</Descriptions.Item>
                  <Descriptions.Item label="对照窗口">{selected.window_comparison.previous_window}</Descriptions.Item>
                  <Descriptions.Item label="版本历史数">{selected.version_history.length}</Descriptions.Item>
                  <Descriptions.Item label="关联层级">
                    <Tag color="purple">temporal_association</Tag>
                  </Descriptions.Item>
                </Descriptions>
                <Row gutter={12}>
                  <Col span={12}>
                    <Card size="small">
                      <Statistic
                        title="窗口期门急诊人次"
                        value={selected.window_comparison.event_visits}
                        suffix={`(对照 ${selected.window_comparison.previous_visits})`}
                      />
                    </Card>
                  </Col>
                  <Col span={12}>
                    <Card size="small">
                      <Statistic
                        title="窗口期医疗收入（元）"
                        value={Number(selected.window_comparison.event_revenue)}
                        precision={2}
                        prefix="¥"
                      />
                    </Card>
                  </Col>
                </Row>
                <Alert
                  type="info"
                  showIcon
                  message={selected.analysis.title}
                  description={selected.analysis.summary}
                />
              </Space>
            ) : (
              <Text type="secondary">请选择左侧外部事件查看关联分析</Text>
            )}
          </Card>
        </Col>
      </Row>
    </Space>
  );
};
