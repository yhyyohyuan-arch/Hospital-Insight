import React, { useEffect, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Descriptions,
  Drawer,
  Empty,
  Form,
  Input,
  InputNumber,
  message,
  Modal,
  Select,
  Space,
  Spin,
  Table,
  Tag,
  Typography,
} from 'antd';
import { PlusOutlined } from '@ant-design/icons';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { api } from '../services/api';
import { tLabel } from '../utils/zhLabels';

const { Title, Text } = Typography;

const EFFECT_COLOR: Record<string, string> = {
  improved: 'green',
  unchanged: 'default',
  worsened: 'red',
  inconclusive: 'orange',
  not_comparable: 'purple',
};

export const ImprovementTrackingPage: React.FC = () => {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const [loading, setLoading] = useState(true);
  const [items, setItems] = useState<any[]>([]);
  const [detail, setDetail] = useState<any>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [obsOpen, setObsOpen] = useState(false);
  const [createForm] = Form.useForm();
  const [obsForm] = Form.useForm();

  const loadList = async () => {
    setLoading(true);
    try {
      const res = await api.get('/api/v1/improvements');
      setItems(res.data.items || []);
    } catch (e: any) {
      message.error(e?.response?.data?.detail || '加载改进追踪列表失败');
    } finally {
      setLoading(false);
    }
  };

  const openDetail = async (caseId: string) => {
    try {
      const res = await api.get(`/api/v1/improvements/${encodeURIComponent(caseId)}`);
      setDetail(res.data);
    } catch (e: any) {
      message.error(e?.response?.data?.detail || '加载改进详情失败');
    }
  };

  useEffect(() => {
    loadList();
    const srcId = searchParams.get('sourceAnalysisId');
    if (srcId) {
      createForm.setFieldsValue({ source_analysis_id: srcId });
      setCreateOpen(true);
    }
  }, [searchParams]);

  const handleCreate = async (values: any) => {
    try {
      await api.post('/api/v1/improvements', {
        ...values,
        baseline_value: String(values.baseline_value),
      });
      message.success('已建立改进追踪事项');
      setCreateOpen(false);
      createForm.resetFields();
      loadList();
    } catch (e: any) {
      message.error(e?.response?.data?.detail || '创建失败');
    }
  };

  const handleAddObs = async (values: any) => {
    if (!detail?.case?.case_id) return;
    try {
      await api.post(`/api/v1/improvements/${encodeURIComponent(detail.case.case_id)}/observations`, {
        ...values,
        observed_value: String(values.observed_value),
      });
      message.success('已记录周期观察并完成非因果效果评估');
      setObsOpen(false);
      obsForm.resetFields();
      openDetail(detail.case.case_id);
      loadList();
    } catch (e: any) {
      message.error(e?.response?.data?.detail || '记录观察失败');
    }
  };

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Space style={{ justifyContent: 'space-between', width: '100%' }}>
        <div>
          <Title level={4} style={{ margin: 0, color: '#0f2537' }}>
            经营改进追踪与效果验证
          </Title>
          <Text type="secondary">
            发现 → 人工确认 → 建立改进事项 → 记录基线 → 周期观察 → 非因果效果评估
          </Text>
        </div>
        <Space>
          <Tag color="blue">演示环境 · SQLite 持久化</Tag>
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>
            新建改进事项
          </Button>
        </Space>
      </Space>

      <Card bordered={false}>
        {loading ? (
          <Spin style={{ display: 'block', margin: '40px auto' }} />
        ) : (
          <Table
            rowKey={(r) => r.case.case_id}
            dataSource={items}
            pagination={{ pageSize: 8 }}
            locale={{
              emptyText: (
                <Empty description="暂无经营改进事项，可新建改进项或从异常发现中心一键发起">
                  <Space>
                    <Button type="primary" onClick={() => setCreateOpen(true)}>
                      新建改进事项
                    </Button>
                    <Button onClick={() => navigate('/anomalies')}>去异常发现中心</Button>
                  </Space>
                </Empty>
              ),
            }}
            columns={[
              { title: '改进事项', key: 'title', render: (_, r) => r.case.title },
              { title: '目标指标', key: 'metric', render: (_, r) => <Tag>{tLabel(r.case.target_metric_id)}</Tag> },
              { title: '基线值', key: 'base', render: (_, r) => r.baseline ? `${r.baseline.baseline_value} ${r.baseline.unit}` : '-' },
              { title: '观察次数', dataIndex: 'observation_count', key: 'obs_cnt' },
              {
                title: '最新评估状态',
                dataIndex: 'latest_effect_status',
                key: 'effect',
                render: (v: string | null) =>
                  v ? <Tag color={EFFECT_COLOR[v] || 'default'}>{tLabel(v)}</Tag> : <Tag>待观察</Tag>,
              },
              {
                title: '操作',
                key: 'op',
                render: (_, r) => (
                  <Button type="link" size="small" onClick={() => openDetail(r.case.case_id)}>
                    详情与观察记录
                  </Button>
                ),
              },
            ]}
          />
        )}
      </Card>

      <Drawer
        title={detail?.case?.title || '改进事项详情'}
        open={Boolean(detail)}
        onClose={() => setDetail(null)}
        width={680}
        extra={
          <Button type="primary" size="small" onClick={() => setObsOpen(true)}>
            新增周期观察
          </Button>
        }
      >
        {detail && (
          <Space direction="vertical" size={16} style={{ width: '100%' }}>
            <Alert
              type="info"
              showIcon
              message="非因果评估提示"
              description="效果评估仅反映观察期与基线期的指标变化，不构成改进措施的因果证明。"
            />
            <Descriptions bordered size="small" column={2}>
              <Descriptions.Item label="事项编号">{detail.case.case_id}</Descriptions.Item>
              <Descriptions.Item label="来源分析">{detail.case.source_analysis_id}</Descriptions.Item>
              <Descriptions.Item label="基线窗口">{detail.baseline.window_label}</Descriptions.Item>
              <Descriptions.Item label="基线值">
                {detail.baseline.baseline_value} {detail.baseline.unit}
              </Descriptions.Item>
            </Descriptions>
            <Card size="small" title="周期观察时间线">
              <Table
                size="small"
                rowKey="observation_id"
                pagination={false}
                dataSource={detail.observations || []}
                columns={[
                  { title: '观察周期', dataIndex: 'window_label', key: 'window_label' },
                  { title: '观察值', dataIndex: 'observed_value', key: 'observed_value' },
                  { title: '变化量', dataIndex: 'delta_value', key: 'delta_value' },
                  { title: '变化率', dataIndex: 'delta_ratio', key: 'delta_ratio' },
                  {
                    title: '评估状态',
                    dataIndex: 'effect_status',
                    key: 'effect_status',
                    render: (v: string) => <Tag color={EFFECT_COLOR[v] || 'default'}>{tLabel(v)}</Tag>,
                  },
                ]}
              />
            </Card>
          </Space>
        )}
      </Drawer>

      <Modal
        title="新建经营改进事项（演示环境）"
        open={createOpen}
        onCancel={() => setCreateOpen(false)}
        onOk={() => createForm.submit()}
      >
        <Form form={createForm} layout="vertical" onFinish={handleCreate}>
          <Form.Item name="title" label="改进事项名称" rules={[{ required: true }]}>
            <Input placeholder="例如：优化骨科高值耗材使用结构" />
          </Form.Item>
          <Form.Item name="source_analysis_id" label="来源分析 ID" rules={[{ required: true }]}>
            <Input placeholder="ana:..." />
          </Form.Item>
          <Form.Item name="target_metric_id" label="目标指标 ID" initialValue="hosp_operating_balance" rules={[{ required: true }]}>
            <Select
              options={[
                { label: 'hosp_operating_balance (医疗业务结余)', value: 'hosp_operating_balance' },
                { label: 'hosp_medical_revenue (医疗收入)', value: 'hosp_medical_revenue' },
                { label: 'cost_avg_per_case (例均费用)', value: 'cost_avg_per_case' },
              ]}
            />
          </Form.Item>
          <Form.Item name="improvement_direction" label="期望改善方向" initialValue="higher_is_better" rules={[{ required: true }]}>
            <Select
              options={[
                { label: '越高越好 (higher_is_better)', value: 'higher_is_better' },
                { label: '越低越好 (lower_is_better)', value: 'lower_is_better' },
              ]}
            />
          </Form.Item>
          <Form.Item name="baseline_window" label="基线周期" initialValue="2026-01" rules={[{ required: true }]}>
            <Input />
          </Form.Item>
          <Form.Item name="baseline_value" label="基线数值" initialValue={400000} rules={[{ required: true }]}>
            <InputNumber style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item name="baseline_unit" label="单位" initialValue="yuan" rules={[{ required: true }]}>
            <Input />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title="记录周期观察"
        open={obsOpen}
        onCancel={() => setObsOpen(false)}
        onOk={() => obsForm.submit()}
      >
        <Form form={obsForm} layout="vertical" onFinish={handleAddObs}>
          <Form.Item name="window_label" label="观察周期" initialValue="2026-03" rules={[{ required: true }]}>
            <Input />
          </Form.Item>
          <Form.Item name="observed_value" label="观察值" rules={[{ required: true }]}>
            <InputNumber style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item name="observed_unit" label="单位" initialValue={detail?.baseline?.unit || 'yuan'} rules={[{ required: true }]}>
            <Input />
          </Form.Item>
          <Form.Item name="sample_size" label="样本量" initialValue={25} rules={[{ required: true }]}>
            <InputNumber min={0} style={{ width: '100%' }} />
          </Form.Item>
        </Form>
      </Modal>
    </Space>
  );
};
