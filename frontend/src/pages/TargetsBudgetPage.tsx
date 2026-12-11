import React, { useEffect, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Empty,
  Form,
  Input,
  InputNumber,
  message,
  Modal,
  Progress,
  Select,
  Space,
  Spin,
  Table,
  Tag,
  Typography,
} from 'antd';
import { PlusOutlined } from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import { api } from '../services/api';
import { tLabel } from '../utils/zhLabels';

const { Title, Text } = Typography;

export const TargetsBudgetPage: React.FC = () => {
  const navigate = useNavigate();
  const [loading, setLoading] = useState(true);
  const [items, setItems] = useState<any[]>([]);
  const [open, setOpen] = useState(false);
  const [form] = Form.useForm();

  const load = async () => {
    setLoading(true);
    try {
      const res = await api.get('/api/v1/targets');
      setItems(res.data.items || []);
    } catch (e: any) {
      message.error(e?.response?.data?.detail || '加载预算目标失败');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const handleCreate = async (values: any) => {
    try {
      await api.post('/api/v1/targets', { ...values, target_value: String(values.target_value) });
      message.success('已新增模拟预算目标');
      setOpen(false);
      form.resetFields();
      load();
    } catch (e: any) {
      message.error(e?.response?.data?.detail || '创建失败');
    }
  };

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Space style={{ justifyContent: 'space-between', width: '100%' }}>
        <div>
          <Title level={4} style={{ margin: 0, color: '#0f2537' }}>
            经营目标与预算执行分析
          </Title>
          <Text type="secondary">
            年度/月度经营目标管理 · Decimal 精确核算预算偏差与达成率
          </Text>
        </div>
        <Space>
          <Tag color="blue">演示模拟预算</Tag>
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setOpen(true)}>
            新增目标
          </Button>
        </Space>
      </Space>

      <Alert
        type="info"
        showIcon
        message="预算数据边界声明"
        description="当前预算与经营目标均为演示模拟数据，用于演示目标分解与偏差追踪，不代表真实医院财务预算。"
      />

      <Card variant="borderless">
        {loading ? (
          <Spin style={{ display: 'block', margin: '40px auto' }} />
        ) : (
          <Table
            rowKey="target_code"
            dataSource={items}
            pagination={false}
            locale={{
              emptyText: (
                <Empty description="暂无经营预算目标，请先新增目标或导入医院经营数据">
                  <Space>
                    <Button type="primary" onClick={() => setOpen(true)}>
                      新增目标
                    </Button>
                    <Button onClick={() => navigate('/quick-upload')}>去数据导入</Button>
                  </Space>
                </Empty>
              ),
            }}
            columns={[
              { title: '目标编码', dataIndex: 'target_code', key: 'code' },
              { title: '周期', key: 'p', render: (_, r) => <Tag>{tLabel(r.period_type)} / {r.period_label}</Tag> },
              { title: '指标名称', dataIndex: 'metric_id', key: 'metric_id', render: (v: string) => <Tag>{tLabel(v)}</Tag> },
              { title: '目标值', key: 'tgt', render: (_, r) => `${r.target_value} ${r.unit}` },
              { title: '实际值', key: 'act', render: (_, r) => r.actual_value ? `${r.actual_value} ${r.unit}` : '-' },
              { title: '偏差', dataIndex: 'variance', key: 'var', render: (v) => v ?? '-' },
              {
                title: '达成率',
                dataIndex: 'achievement_ratio',
                key: 'ach',
                render: (v: string | null) =>
                  v ? <Progress percent={Math.min(100, Math.round(Number(v) * 100))} size="small" /> : '-',
              },
            ]}
          />
        )}
      </Card>

      <Modal title="新增模拟经营目标" open={open} onCancel={() => setOpen(false)} onOk={() => form.submit()}>
        <Form form={form} layout="vertical" onFinish={handleCreate}>
          <Form.Item name="period_type" label="周期类型" initialValue="monthly" rules={[{ required: true }]}>
            <Select options={[{ label: '月度', value: 'monthly' }, { label: '年度', value: 'annual' }]} />
          </Form.Item>
          <Form.Item name="period_label" label="周期标签" initialValue="2026-11" rules={[{ required: true }]}>
            <Input />
          </Form.Item>
          <Form.Item name="metric_id" label="指标" initialValue="hosp_medical_revenue" rules={[{ required: true }]}>
            <Select
              options={[
                { label: '医疗收入', value: 'hosp_medical_revenue' },
                { label: '医疗业务结余', value: 'hosp_operating_balance' },
                { label: '门急诊人次', value: 'hosp_outpatient_visits' },
              ]}
            />
          </Form.Item>
          <Form.Item name="target_value" label="目标值" initialValue={12000000} rules={[{ required: true }]}>
            <InputNumber style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item name="unit" label="单位" initialValue="yuan" rules={[{ required: true }]}>
            <Input />
          </Form.Item>
        </Form>
      </Modal>
    </Space>
  );
};

export default TargetsBudgetPage;
