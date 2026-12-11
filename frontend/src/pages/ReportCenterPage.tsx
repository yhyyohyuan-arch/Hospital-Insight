import React, { useEffect, useState } from 'react';
import { Button, Card, Drawer, Empty, message, Select, Space, Spin, Table, Tag, Typography } from 'antd';
import { FileAddOutlined } from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import { api } from '../services/api';

const { Title, Text } = Typography;

export const ReportCenterPage: React.FC = () => {
  const navigate = useNavigate();
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [reportType, setReportType] = useState('monthly');
  const [items, setItems] = useState<any[]>([]);
  const [preview, setPreview] = useState<any>(null);

  const load = async () => {
    setLoading(true);
    try {
      const res = await api.get('/api/v1/reports');
      setItems(res.data.items || []);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const handleGenerate = async () => {
    setGenerating(true);
    try {
      const res = await api.post('/api/v1/reports/generate', { report_type: reportType });
      message.success('已生成可追溯经营分析报告');
      setPreview(res.data);
      load();
    } catch (e: any) {
      message.error(e?.response?.data?.detail || '生成失败');
    } finally {
      setGenerating(false);
    }
  };

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Space style={{ justifyContent: 'space-between', width: '100%' }}>
        <div>
          <Title level={4} style={{ margin: 0, color: '#0f2537' }}>
            医院经营分析报告中心
          </Title>
          <Text type="secondary">
            自动汇总核心指标与关键发现 · 所有数字与结论可追溯至 AnalysisResult
          </Text>
        </div>
        <Space>
          <Select
            value={reportType}
            onChange={setReportType}
            style={{ width: 150 }}
            options={[
              { label: '月度经营报告', value: 'monthly' },
              { label: '季度经营报告', value: 'quarterly' },
              { label: '年度经营报告', value: 'annual' },
              { label: 'DRG 专项报告', value: 'drg' },
              { label: '改进效果报告', value: 'improvement' },
            ]}
          />
          <Button type="primary" icon={<FileAddOutlined />} loading={generating} onClick={handleGenerate}>
            生成报告
          </Button>
        </Space>
      </Space>

      <Card variant="borderless">
        {loading ? (
          <Spin style={{ display: 'block', margin: '40px auto' }} />
        ) : (
          <Table
            rowKey="id"
            dataSource={items}
            pagination={{ pageSize: 8 }}
            locale={{
              emptyText: (
                <Empty description="暂无已生成的经营分析报告，点击下方按钮即可基于当前数据一键生成">
                  <Space>
                    <Button type="primary" loading={generating} onClick={handleGenerate}>
                      立即生成报告
                    </Button>
                    <Button onClick={() => navigate('/quick-upload')}>去数据导入</Button>
                  </Space>
                </Empty>
              ),
            }}
            columns={[
              { title: '报告标题', dataIndex: 'title', key: 'title' },
              { title: '类型', dataIndex: 'report_type', key: 'type', render: (v) => <Tag>{v}</Tag> },
              { title: '统计周期', dataIndex: 'period_label', key: 'period' },
              { title: '生成人', dataIndex: 'created_by', key: 'by' },
              {
                title: '操作',
                key: 'op',
                render: (_, r) => (
                  <Button
                    type="link"
                    size="small"
                    onClick={() =>
                      setPreview({
                        title: r.title,
                        markdown: r.meta?.markdown || '',
                        source_analysis_ids: r.meta?.source_analysis_ids || [],
                      })
                    }
                  >
                    查看与溯源
                  </Button>
                ),
              },
            ]}
          />
        )}
      </Card>

      <Drawer
        title={preview?.title || '报告预览'}
        open={Boolean(preview)}
        onClose={() => setPreview(null)}
        width={680}
      >
        {preview && (
          <Space direction="vertical" size={12} style={{ width: '100%' }}>
            <div>
              <Text strong>关联分析溯源 ID：</Text>
              <Space wrap style={{ marginTop: 6 }}>
                {(preview.source_analysis_ids || []).map((id: string) => (
                  <Tag key={id} color="blue">{id}</Tag>
                ))}
              </Space>
            </div>
            <pre
              style={{
                whiteSpace: 'pre-wrap',
                background: '#f8fafc',
                padding: 16,
                borderRadius: 8,
                fontSize: 13,
                lineHeight: 1.6,
              }}
            >
              {preview.markdown}
            </pre>
          </Space>
        )}
      </Drawer>
    </Space>
  );
};

export default ReportCenterPage;
