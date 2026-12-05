import React, { useEffect, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Col,
  Empty,
  message,
  Row,
  Segmented,
  Space,
  Spin,
  Tag,
  Typography,
} from 'antd';
import { CheckOutlined, CloseOutlined, EyeOutlined, FileSearchOutlined } from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import { api } from '../services/api';

const { Title, Text, Paragraph } = Typography;

const IMPORTANCE_COLOR: Record<string, string> = {
  critical: 'red',
  high: 'orange',
  medium: 'blue',
  low: 'default',
};

export const ExecutiveBriefPage: React.FC = () => {
  const navigate = useNavigate();
  const [loading, setLoading] = useState(true);
  const [limit, setLimit] = useState<number>(3);
  const [items, setItems] = useState<any[]>([]);
  const [error, setError] = useState<string | null>(null);

  const load = async (lim: number) => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.get('/api/v1/executive-briefs', { params: { limit: lim } });
      setItems(res.data.items || []);
    } catch (e: any) {
      setError(e?.response?.data?.detail || '加载院长经营速报失败');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load(limit);
  }, [limit]);

  const handleReadStatus = async (briefId: string, readStatus: string) => {
    try {
      await api.post(`/api/v1/executive-briefs/${encodeURIComponent(briefId)}/read-status`, {
        user_read_status: readStatus,
      });
      message.success(`个人阅读状态已更新为 ${readStatus}`);
      load(limit);
    } catch (e: any) {
      message.error(e?.response?.data?.detail || '阅读状态更新失败');
    }
  };

  const handleBusinessStatus = async (briefId: string, bizStatus: string) => {
    try {
      await api.post(`/api/v1/executive-briefs/${encodeURIComponent(briefId)}/business-status`, {
        business_status: bizStatus,
      });
      message.success(`业务生命周期已更新为 ${bizStatus}`);
      load(limit);
    } catch (e: any) {
      message.error(e?.response?.data?.detail || '业务状态更新失败');
    }
  };

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Row justify="space-between" align="middle">
        <Col>
          <Title level={4} style={{ margin: 0, color: '#0f2537' }}>
            院长经营速报（Executive Brief）
          </Title>
          <Text type="secondary">
            消费统一 AnalysisResult · 默认展示 3 条（最多 5 条） · 重要程度与统计置信度分离
          </Text>
        </Col>
        <Col>
          <Space>
            <Tag color="blue">DEMO_ONLY</Tag>
            <Segmented
              value={limit}
              onChange={(v) => setLimit(Number(v))}
              options={[
                { label: '默认 3 条', value: 3 },
                { label: '最多 5 条', value: 5 },
              ]}
            />
          </Space>
        </Col>
      </Row>

      {error && <Alert type="error" showIcon message={error} />}
      {loading ? (
        <Spin size="large" style={{ display: 'block', margin: '60px auto' }} />
      ) : items.length === 0 ? (
        <Empty description="当前无待关注经营速报" />
      ) : (
        <Space direction="vertical" size={14} style={{ width: '100%' }}>
          {items.map((item) => (
            <Card
              key={item.brief_id}
              bordered={false}
              style={{ boxShadow: '0 2px 8px rgba(15,37,55,0.04)' }}
              title={
                <Space wrap>
                  <Tag color={IMPORTANCE_COLOR[item.importance] || 'default'}>
                    重要度: {item.importance}
                  </Tag>
                  <Tag color="cyan">置信度: {item.confidence}</Tag>
                  <Tag color="geekblue">业务状态: {item.business_status}</Tag>
                  <Tag color="purple">阅读状态: {item.user_read_status}</Tag>
                  <span>{item.title}</span>
                </Space>
              }
              extra={<Text type="secondary">周期：{item.time_window}</Text>}
            >
              <Paragraph style={{ marginBottom: 8 }}>{item.summary}</Paragraph>
              <Text type="secondary" style={{ display: 'block', fontSize: 12, marginBottom: 10 }}>
                排序依据：{item.rank_explanation} | 限制条件：{(item.limitations || []).join('；')}
              </Text>
              <Space wrap>
                <Button
                  size="small"
                  icon={<FileSearchOutlined />}
                  onClick={() =>
                    navigate(`/analysis-workspace?id=${encodeURIComponent(item.source_analysis_id)}`)
                  }
                >
                  查看原始分析与证据
                </Button>
                {item.user_read_status === 'unread' && (
                  <Button
                    size="small"
                    icon={<EyeOutlined />}
                    onClick={() => handleReadStatus(item.brief_id, 'viewed')}
                  >
                    标记已阅
                  </Button>
                )}
                {(item.user_read_status === 'unread' || item.user_read_status === 'viewed') && (
                  <Button
                    size="small"
                    type="primary"
                    icon={<CheckOutlined />}
                    onClick={() => handleReadStatus(item.brief_id, 'acknowledged')}
                  >
                    个人确认
                  </Button>
                )}
                {item.business_status !== 'dismissed' && (
                  <Button
                    size="small"
                    danger
                    icon={<CloseOutlined />}
                    onClick={() => handleBusinessStatus(item.brief_id, 'dismissed')}
                  >
                    忽略速报
                  </Button>
                )}
              </Space>
            </Card>
          ))}
        </Space>
      )}
    </Space>
  );
};
