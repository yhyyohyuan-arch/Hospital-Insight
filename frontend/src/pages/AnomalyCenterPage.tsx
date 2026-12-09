import React, { useCallback, useEffect, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Descriptions,
  Empty,
  Input,
  Select,
  Space,
  Table,
  Tag,
  Timeline,
  Typography,
  message,
} from 'antd';
import { ReloadOutlined, ThunderboltOutlined } from '@ant-design/icons';
import { api } from '../services/api';
import { useAuth } from '../context/AuthContext';
import { SplitWorkbench } from '../components/SplitWorkbench';

const { Title, Text } = Typography;

interface AnomalyItem {
  id: number;
  dedup_key: string;
  source_domain: string;
  rule_code: string;
  severity: string;
  entity_type: string;
  entity_id: string;
  period_label: string;
  consecutive_periods: number;
  status: string;
  evidence: Record<string, unknown>;
  audit_trail: Array<{
    from_status: string;
    to_status: string;
    actor: string;
    reason?: string;
    at: string;
  }>;
  disclaimer: string;
  reviewed_by?: string;
  review_note?: string;
}

const STATUS_COLOR: Record<string, string> = {
  open: 'red',
  acknowledged: 'orange',
  in_remediation: 'blue',
  resolved: 'green',
  auto_resolved: 'cyan',
  false_positive: 'default',
};

const STATUS_LABEL: Record<string, string> = {
  open: '待处理',
  acknowledged: '已确认',
  in_remediation: '整改中',
  resolved: '已解决',
  auto_resolved: '自动恢复',
  false_positive: '误报',
};

const SEVERITY_LABEL: Record<string, string> = {
  high: '高',
  medium: '中',
  low: '低',
};

const ENTITY_TYPE_LABEL: Record<string, string> = {
  hospital: '全院',
  department: '科室',
  drg_group: 'DRG 病组',
  compliance_alert: '合规预警',
};

const formatStatus = (v: string) => STATUS_LABEL[v] || v;
const formatSeverity = (v: string) => SEVERITY_LABEL[v] || v;
const formatEntity = (type: string, id: string) =>
  `${ENTITY_TYPE_LABEL[type] || type}：${id === 'ALL' ? '全部' : id}`;

export const AnomalyCenterPage: React.FC = () => {
  const { user } = useAuth();
  const [items, setItems] = useState<AnomalyItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [detecting, setDetecting] = useState(false);
  const [periodLabel, setPeriodLabel] = useState('2026-02');
  const [statusFilter, setStatusFilter] = useState<string | undefined>(undefined);
  const [severityFilter, setSeverityFilter] = useState<string | undefined>(undefined);
  const [domainFilter, setDomainFilter] = useState<string | undefined>(undefined);
  const [selected, setSelected] = useState<AnomalyItem | null>(null);
  const [note, setNote] = useState('');

  const loadAnomalies = useCallback(async () => {
    setLoading(true);
    try {
      const params: Record<string, string> = {};
      if (statusFilter) params.status = statusFilter;
      if (severityFilter) params.severity = severityFilter;
      if (domainFilter) params.source_domain = domainFilter;
      const res = await api.get('/api/v1/hi31/anomalies', { params });
      const list: AnomalyItem[] = res.data.items || [];
      setItems(list);
      setSelected((prev) => {
        if (!prev) return list[0] || null;
        return list.find((i) => i.id === prev.id) || list[0] || null;
      });
    } catch {
      message.error('加载异常事件失败');
    } finally {
      setLoading(false);
    }
  }, [statusFilter, severityFilter, domainFilter]);

  useEffect(() => {
    loadAnomalies();
  }, [loadAnomalies]);

  const handleDetect = async () => {
    setDetecting(true);
    try {
      const isDeptDirector = user?.role === 'dept_director' && user.department_id != null;
      const res = await api.post('/api/v1/hi31/anomalies/detect', {
        period_label: periodLabel,
        dimension_type: isDeptDirector ? 'department' : 'hospital',
        dimension_id: isDeptDirector ? String(user.department_id) : 'ALL',
      });
      message.success(`检测完成：发现 ${res.data.detected_count} 条，新增 ${res.data.created_count} 条`);
      await loadAnomalies();
    } catch (err: unknown) {
      const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      message.error(detail || '异常检测执行失败');
    } finally {
      setDetecting(false);
    }
  };

  const handleTransition = async (toStatus: string) => {
    if (!selected) return;
    const trimmed = note.trim();
    if (toStatus === 'open' && !trimmed) {
      message.warning('重新打开异常事件必须填写重开原因');
      return;
    }
    try {
      const res = await api.post(`/api/v1/hi31/anomalies/${selected.id}/transition`, {
        to_status: toStatus,
        reason: toStatus === 'open' ? trimmed : trimmed || `状态变更为${formatStatus(toStatus)}`,
        expected_status: selected.status,
      });
      message.success(`已更新状态为${formatStatus(toStatus)}`);
      setNote('');
      setSelected(res.data);
      await loadAnomalies();
    } catch (err: unknown) {
      const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      message.error(detail || '状态流转失败');
    }
  };

  const toolbar = (
    <Space wrap>
      <Title level={5} style={{ margin: 0, color: '#0f2537' }}>
        异常发现中心
      </Title>
      <Input
        size="small"
        style={{ width: 110 }}
        value={periodLabel}
        onChange={(e) => setPeriodLabel(e.target.value)}
        placeholder="如 2026-02"
      />
      <Button size="small" type="primary" icon={<ThunderboltOutlined />} loading={detecting} onClick={handleDetect}>
        执行月度检测
      </Button>
      <Select
        size="small"
        allowClear
        placeholder="按状态筛选"
        style={{ width: 120 }}
        value={statusFilter}
        onChange={setStatusFilter}
        options={[
          { label: '待处理', value: 'open' },
          { label: '已确认', value: 'acknowledged' },
          { label: '整改中', value: 'in_remediation' },
          { label: '已解决', value: 'resolved' },
          { label: '自动恢复', value: 'auto_resolved' },
          { label: '误报', value: 'false_positive' },
        ]}
      />
      <Select
        size="small"
        allowClear
        placeholder="级别"
        style={{ width: 90 }}
        value={severityFilter}
        onChange={setSeverityFilter}
        options={[
          { label: '高', value: 'high' },
          { label: '中', value: 'medium' },
          { label: '低', value: 'low' },
        ]}
      />
      <Select
        size="small"
        allowClear
        placeholder="来源域"
        style={{ width: 130 }}
        value={domainFilter}
        onChange={setDomainFilter}
        options={[
          { label: '经营日报', value: 'operation' },
          { label: 'DRG 结算', value: 'drg' },
          { label: '临床合规', value: 'clinical_compliance' },
        ]}
      />
      <Button size="small" icon={<ReloadOutlined />} onClick={loadAnomalies}>
        刷新
      </Button>
    </Space>
  );

  const main = (
    <Card bordered={false} style={{ borderRadius: 10 }}>
      <Table<AnomalyItem>
        rowKey="id"
        loading={loading}
        dataSource={items}
        size="small"
        pagination={{ pageSize: 12 }}
        onRow={(record) => ({
          onClick: () => setSelected(record),
          style: {
            cursor: 'pointer',
            background: selected?.id === record.id ? '#e6f6f8' : undefined,
          },
        })}
        columns={[
          { title: '编号', dataIndex: 'id', width: 60 },
          { title: '周期', dataIndex: 'period_label', width: 90 },
          {
            title: '级别',
            dataIndex: 'severity',
            width: 72,
            render: (v: string) => <Tag color={v === 'high' ? 'red' : v === 'medium' ? 'orange' : 'blue'}>{formatSeverity(v)}</Tag>,
          },
          { title: '规则编码', dataIndex: 'rule_code' },
          {
            title: '对象',
            render: (_, r) => formatEntity(r.entity_type, r.entity_id),
          },
          { title: '连续期', dataIndex: 'consecutive_periods', width: 70 },
          {
            title: '状态',
            dataIndex: 'status',
            width: 100,
            render: (v: string) => <Tag color={STATUS_COLOR[v] || 'default'}>{formatStatus(v)}</Tag>,
          },
        ]}
      />
    </Card>
  );

  const aside = selected ? (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      <Alert type="warning" showIcon message={selected.disclaimer} />
      <Descriptions title={`异常 #${selected.id} 证据详情`} column={1} size="small" bordered>
        <Descriptions.Item label="规则">{selected.rule_code}</Descriptions.Item>
        <Descriptions.Item label="状态">
          <Tag color={STATUS_COLOR[selected.status] || 'default'}>{formatStatus(selected.status)}</Tag>
        </Descriptions.Item>
        <Descriptions.Item label="指标">{String(selected.evidence.metric_name || selected.evidence.metric_id || '-')}</Descriptions.Item>
        <Descriptions.Item label="当前值 / 环比">
          {String(selected.evidence.current_value ?? '-')} ({String(selected.evidence.mom_delta_pct ?? '-')}%)
        </Descriptions.Item>
        <Descriptions.Item label="数据批次">{String(selected.evidence.data_batch_version || '-')}</Descriptions.Item>
      </Descriptions>

      <Card size="small" title="状态流转（只追加审计）">
        <Space direction="vertical" style={{ width: '100%' }}>
          <Input.TextArea
            rows={2}
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder="输入核验说明或重开原因..."
          />
          <Space wrap>
            {selected.status === 'open' && (
              <>
                <Button size="small" type="primary" onClick={() => handleTransition('acknowledged')}>
                  确认异常
                </Button>
                <Button size="small" onClick={() => handleTransition('false_positive')}>
                  标记误报
                </Button>
              </>
            )}
            {(selected.status === 'open' || selected.status === 'acknowledged') && (
              <Button size="small" onClick={() => handleTransition('in_remediation')}>
                转入整改
              </Button>
            )}
            {selected.status !== 'resolved' && selected.status !== 'false_positive' && (
              <Button size="small" onClick={() => handleTransition('resolved')}>
                标记解决
              </Button>
            )}
            {['in_remediation', 'resolved', 'false_positive', 'auto_resolved'].includes(selected.status) && (
              <Button size="small" danger onClick={() => handleTransition('open')}>
                重新打开
              </Button>
            )}
          </Space>
        </Space>
      </Card>

      <Card size="small" title="审计轨迹">
        {selected.audit_trail.length === 0 ? (
          <Text type="secondary">尚无状态流转记录</Text>
        ) : (
          <Timeline
            items={selected.audit_trail.map((t, idx) => ({
              key: idx,
              children: (
                <div>
                  <Text strong>
                    {formatStatus(t.from_status)} → {formatStatus(t.to_status)}
                  </Text>{' '}
                  <Text type="secondary">({t.actor})</Text>
                  {t.reason && <div style={{ fontSize: 12 }}>{t.reason}</div>}
                </div>
              ),
            }))}
          />
        )}
      </Card>
    </Space>
  ) : (
    <Empty description="点击左侧异常事件查看证据与状态流转" />
  );

  return <SplitWorkbench toolbar={toolbar} main={main} aside={aside} asideTitle="异常证据与状态流转" />;
};
