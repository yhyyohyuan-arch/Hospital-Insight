import React, { useEffect, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Descriptions,
  Drawer,
  Space,
  Spin,
  Table,
  Tag,
  Typography,
} from 'antd';
import { RocketOutlined } from '@ant-design/icons';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { api } from '../services/api';
import { tLabel } from '../utils/zhLabels';

const { Title, Text, Paragraph } = Typography;

export const IntelligentAnalysisPage: React.FC = () => {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const [loading, setLoading] = useState(true);
  const [items, setItems] = useState<any[]>([]);
  const [detail, setDetail] = useState<any>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadList = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.get('/api/v1/analysis/results');
      setItems(res.data.items || []);
    } catch (e: any) {
      setError(e?.response?.data?.detail || '加载智能经营分析失败');
    } finally {
      setLoading(false);
    }
  };

  const openDetail = async (analysisId: string) => {
    setDetailLoading(true);
    try {
      const res = await api.get(`/api/v1/analysis/results/${encodeURIComponent(analysisId)}`);
      setDetail(res.data);
    } catch (e: any) {
      setError(e?.response?.data?.detail || '读取分析详情失败');
    } finally {
      setDetailLoading(false);
    }
  };

  useEffect(() => {
    loadList();
  }, []);

  useEffect(() => {
    const id = searchParams.get('id');
    if (id) openDetail(id);
  }, [searchParams]);

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Space style={{ justifyContent: 'space-between', width: '100%' }}>
        <div>
          <Title level={4} style={{ margin: 0, color: '#0f2537' }}>
            智能经营分析工作区
          </Title>
          <Text type="secondary">
            规则化异常识别 · 标准化 AnalysisResult 与 EvidenceRecord 证据链 · 受约束智能解释
          </Text>
        </div>
        <Tag color="blue">仅演示环境</Tag>
      </Space>

      {error && <Alert type="error" showIcon message={error} />}

      <Card bordered={false}>
        {loading ? (
          <Spin style={{ display: 'block', margin: '40px auto' }} />
        ) : (
          <Table
            rowKey="analysis_id"
            dataSource={items}
            pagination={{ pageSize: 8 }}
            columns={[
              { title: '分析标题', dataIndex: 'title', key: 'title' },
              { title: '分析类型', dataIndex: 'analysis_type', key: 'analysis_type', render: (v) => <Tag>{tLabel(v)}</Tag> },
              { title: '统计周期', dataIndex: 'analysis_period', key: 'analysis_period' },
              { title: '摘要', dataIndex: 'summary', key: 'summary' },
              {
                title: '状态',
                dataIndex: 'result_status',
                key: 'result_status',
                render: (v) => <Tag color={v === 'available' ? 'green' : 'orange'}>{tLabel(v)}</Tag>,
              },
              {
                title: '操作',
                key: 'action',
                render: (_: any, row: any) => (
                  <Button type="link" size="small" onClick={() => openDetail(row.analysis_id)}>
                    证据链与解释
                  </Button>
                ),
              },
            ]}
          />
        )}
      </Card>

      <Drawer
        title={detail?.analysis?.title || '分析详情与证据链'}
        open={Boolean(detail) || detailLoading}
        onClose={() => setDetail(null)}
        width={680}
      >
        {detailLoading ? (
          <Spin />
        ) : (
          detail && (
            <Space direction="vertical" size={16} style={{ width: '100%' }}>
              <Alert
                type="info"
                showIcon
                message="智能解释（仅基于已核验数据）"
                description={
                  <>
                    <Paragraph style={{ marginBottom: 4 }}>{detail.ai_explanation?.summary}</Paragraph>
                    <Text type="secondary" style={{ fontSize: 12 }}>
                      {detail.ai_explanation?.disclaimer}
                    </Text>
                  </>
                }
              />
              <Descriptions bordered size="small" column={2}>
                <Descriptions.Item label="分析编号">{detail.analysis.analysis_id}</Descriptions.Item>
                <Descriptions.Item label="统计周期">{detail.analysis.analysis_period}</Descriptions.Item>
                <Descriptions.Item label="科室范围">{tLabel(detail.analysis.department_scope)}</Descriptions.Item>
                <Descriptions.Item label="数据质量">{tLabel(detail.analysis.data_quality_status)}</Descriptions.Item>
              </Descriptions>
              <Card size="small" title="关联证据链">
                <Table
                  size="small"
                  rowKey="evidence_id"
                  pagination={false}
                  dataSource={detail.evidences || []}
                  columns={[
                    { title: '指标', dataIndex: 'metric_id', key: 'metric_id', render: (v) => tLabel(v) },
                    { title: '当前值', dataIndex: 'observed_value', key: 'observed_value' },
                    { title: '对照值', dataIndex: 'reference_value', key: 'reference_value' },
                    { title: '变化率', dataIndex: 'delta_ratio', key: 'delta_ratio' },
                    { title: '置信度', dataIndex: 'confidence', key: 'confidence', render: (v) => <Tag>{tLabel(v)}</Tag> },
                  ]}
                />
              </Card>
              <Button
                type="primary"
                icon={<RocketOutlined />}
                onClick={() =>
                  navigate(`/improvements?sourceAnalysisId=${encodeURIComponent(detail.analysis.analysis_id)}`)
                }
              >
                基于此发现发起改进追踪
              </Button>
            </Space>
          )
        )}
      </Drawer>
    </Space>
  );
};
