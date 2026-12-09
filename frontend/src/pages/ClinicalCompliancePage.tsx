import React, { useEffect, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Col,
  Descriptions,
  Drawer,
  Input,
  Modal,
  Row,
  Select,
  Space,
  Statistic,
  Table,
  Tabs,
  Tag,
  Typography,
  message,
} from 'antd';
import { ReloadOutlined, SafetyCertificateOutlined, SearchOutlined } from '@ant-design/icons';
import { api } from '../services/api';
import { tLabel } from '../utils/zhLabels';

const { Title, Text } = Typography;

const RISK_COLORS: Record<string, string> = { high: 'red', medium: 'orange', low: 'blue' };
const REVIEW_LABELS: Record<string, { text: string; color: string }> = {
  pending_review: { text: '待人工复核', color: 'gold' },
  confirmed_issue: { text: '已确认问题', color: 'red' },
  false_positive: { text: '误报已排除', color: 'default' },
  resolved: { text: '已整改关闭', color: 'green' },
};

export const ClinicalCompliancePage: React.FC = () => {
  const [loading, setLoading] = useState(false);
  const [alerts, setAlerts] = useState<any[]>([]);
  const [alertSummary, setAlertSummary] = useState<any>({});
  const [orders, setOrders] = useState<any[]>([]);
  const [rules, setRules] = useState<any[]>([]);
  const [drgOverview, setDrgOverview] = useState<any>(null);
  const [drgCases, setDrgCases] = useState<any[]>([]);
  const [selectedDept, setSelectedDept] = useState<string | undefined>(undefined);

  // Filters
  const [search, setSearch] = useState('');
  const [riskFilter, setRiskFilter] = useState<string | undefined>(undefined);
  const [statusFilter, setStatusFilter] = useState<string | undefined>(undefined);

  // Drawers / Modals
  const [activeAlert, setActiveAlert] = useState<any>(null);
  const [reviewDecision, setReviewDecision] = useState<string>('confirmed_issue');
  const [reviewComment, setReviewComment] = useState<string>('');
  const [caseDetail, setCaseDetail] = useState<any>(null);

  const loadAll = async () => {
    setLoading(true);
    try {
      const [aRes, oRes, rRes, dOv, dCases] = await Promise.all([
        api.get('/api/clinical-compliance/alerts', {
          params: { search: search || undefined, risk_level: riskFilter, review_status: statusFilter },
        }),
        api.get('/api/clinical-compliance/orders'),
        api.get('/api/clinical-compliance/rules'),
        api.get('/api/drg-execution/overview', { params: { department_name: selectedDept } }),
        api.get('/api/drg-execution/cases', { params: { department_name: selectedDept, limit: 50 } }),
      ]);
      setAlerts(aRes.data.items || []);
      setAlertSummary(aRes.data.summary || {});
      setOrders(oRes.data.items || []);
      setRules(rRes.data.items || []);
      setDrgOverview(dOv.data);
      setDrgCases(dCases.data.items || []);
    } catch {
      message.error('加载医疗过程合规数据失败');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, [riskFilter, statusFilter, selectedDept]);

  const handleEvaluate = async () => {
    try {
      await api.post('/api/clinical-compliance/evaluate');
      message.success('已完成医嘱执行匹配与合规规则重算');
      loadAll();
    } catch {
      message.error('重算失败');
    }
  };

  const handleSubmitReview = async () => {
    if (!activeAlert || reviewComment.trim().length < 2) {
      message.warning('请填写复核意见（至少2个字）');
      return;
    }
    try {
      await api.post(`/api/clinical-compliance/alerts/${activeAlert.id}/review`, {
        decision: reviewDecision,
        comment: reviewComment.trim(),
      });
      message.success('人工复核结论已保存');
      setActiveAlert(null);
      setReviewComment('');
      loadAll();
    } catch {
      message.error('保存复核失败');
    }
  };

  const handleCreateRemediation = async (alertItem: any) => {
    try {
      await api.post('/api/remediation/tasks', {
        source_type: 'compliance_alert',
        source_ref_id: alertItem.alert_code,
        title: `合规预警整改：${alertItem.title}`,
        department_name: alertItem.department_name,
        owner_name: '科室质控员',
        requirement: `针对预警 ${alertItem.alert_code}（${alertItem.basis_summary}）开展核查并提交整改证据。`,
        due_date: '2027-01-31',
        before_metrics: { risk_level: alertItem.risk_level },
      });
      message.success('已转入统一整改闭环');
    } catch {
      message.error('转入整改失败');
    }
  };

  const openCaseDetail = async (caseId: number) => {
    try {
      const res = await api.get(`/api/drg-execution/cases/${caseId}`);
      setCaseDetail(res.data);
    } catch {
      message.error('加载病例明细失败');
    }
  };

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Card bordered={false}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
          <div>
            <Title level={4} style={{ margin: 0 }}>
              <SafetyCertificateOutlined style={{ color: '#0a7e8c', marginRight: 8 }} />
              医疗过程合规与 DRG 执行到位中心
            </Title>
            <Text type="secondary">
              医嘱-执行-病历-收费一致性核验 · 版本化规则引擎 · 确定性 DRG 执行质量下钻（仅演示环境）
            </Text>
          </div>
          <Space>
            <Tag color="cyan">演示合成数据</Tag>
            <Button icon={<ReloadOutlined />} onClick={handleEvaluate} type="primary">
              重新执行合规核查
            </Button>
          </Space>
        </div>
      </Card>

      <Alert
        type="info"
        showIcon
        message="合规边界声明：系统自动预警仅作临床与医保质控提示，不直接作为最终违规结论，须经人工复核确认；未正式建制的临床路径不作为强制规则。"
      />

      <Row gutter={[16, 16]}>
        <Col xs={12} md={6}>
          <Card bordered={false}><Statistic title="待人工复核预警" value={alertSummary.pending_review || 0} valueStyle={{ color: '#d48806' }} /></Card>
        </Col>
        <Col xs={12} md={6}>
          <Card bordered={false}><Statistic title="高风险提示" value={alertSummary.high_risk || 0} valueStyle={{ color: '#cf1322' }} /></Card>
        </Col>
        <Col xs={12} md={6}>
          <Card bordered={false}><Statistic title="DRG 编码质量均分" value={drgOverview?.coding_quality_score ?? 0} suffix="分" valueStyle={{ color: '#0a7e8c' }} /></Card>
        </Col>
        <Col xs={12} md={6}>
          <Card bordered={false}><Statistic title="DRG 分组一致率" value={drgOverview?.grouping_consistency_rate ?? 0} suffix="%" /></Card>
        </Col>
      </Row>

      <Card bordered={false}>
        <Tabs
          items={[
            {
              key: 'alerts',
              label: `合规预警与人工复核 (${alerts.length})`,
              children: (
                <Space direction="vertical" size={12} style={{ width: '100%' }}>
                  <Space wrap>
                    <Input
                      placeholder="搜索病例号 / 标题 / 依据"
                      prefix={<SearchOutlined />}
                      value={search}
                      onChange={(e) => setSearch(e.target.value)}
                      onPressEnter={loadAll}
                      style={{ width: 240 }}
                    />
                    <Select
                      allowClear
                      placeholder="风险级别"
                      value={riskFilter}
                      onChange={setRiskFilter}
                      style={{ width: 130 }}
                      options={[
                        { value: 'high', label: '高风险' },
                        { value: 'medium', label: '中风险' },
                        { value: 'low', label: '低风险' },
                      ]}
                    />
                    <Select
                      allowClear
                      placeholder="复核状态"
                      value={statusFilter}
                      onChange={setStatusFilter}
                      style={{ width: 150 }}
                      options={[
                        { value: 'pending_review', label: '待人工复核' },
                        { value: 'confirmed_issue', label: '已确认问题' },
                        { value: 'false_positive', label: '误报已排除' },
                        { value: 'resolved', label: '已整改关闭' },
                      ]}
                    />
                    <Button onClick={loadAll}>查询</Button>
                  </Space>
                  <Table
                    rowKey="id"
                    loading={loading}
                    dataSource={alerts}
                    scroll={{ x: 960 }}
                    pagination={{ pageSize: 8 }}
                    columns={[
                      { title: '风险', dataIndex: 'risk_level', width: 80, render: (v) => <Tag color={RISK_COLORS[v]}>{tLabel(v)}</Tag> },
                      { title: '病例号', dataIndex: 'case_code', width: 130 },
                      { title: '科室', dataIndex: 'department_name', width: 100 },
                      { title: '预警标题', dataIndex: 'title', width: 240 },
                      { title: '规则版本', render: (_, r) => `${r.rule_code} v${r.rule_version}`, width: 160 },
                      {
                        title: '复核状态',
                        dataIndex: 'review_status',
                        width: 120,
                        render: (v) => <Tag color={REVIEW_LABELS[v]?.color}>{REVIEW_LABELS[v]?.text || v}</Tag>,
                      },
                      {
                        title: '操作',
                        width: 180,
                        render: (_, r) => (
                          <Space>
                            <Button size="small" type="link" onClick={() => setActiveAlert(r)}>证据与复核</Button>
                            <Button size="small" type="link" onClick={() => handleCreateRemediation(r)}>转整改</Button>
                          </Space>
                        ),
                      },
                    ]}
                  />
                </Space>
              ),
            },
            {
              key: 'orders',
              label: `医嘱与执行匹配 (${orders.length})`,
              children: (
                <Table
                  rowKey="id"
                  loading={loading}
                  dataSource={orders}
                  scroll={{ x: 960 }}
                  pagination={{ pageSize: 10 }}
                  columns={[
                    { title: '医嘱号', dataIndex: 'order_no', width: 110 },
                    { title: '病例号', dataIndex: 'case_code', width: 130 },
                    { title: '科室', dataIndex: 'department_name', width: 100 },
                    { title: '类别', dataIndex: 'order_category', width: 90, render: (v) => <Tag>{tLabel(v)}</Tag> },
                    { title: '项目名称', dataIndex: 'item_name', width: 180 },
                    { title: '医嘱状态', dataIndex: 'order_status', width: 120, render: (v) => <Tag color={v === 'cancelled' || v === 'patient_refused' || v === 'scheduled' ? 'cyan' : 'blue'}>{tLabel(v)}</Tag> },
                    { title: '匹配结果', dataIndex: 'match_status', width: 140, render: (v) => <Tag color={v === 'matched' || v === 'unexecuted_valid' ? 'green' : 'volcano'}>{tLabel(v)}</Tag> },
                    { title: '判定说明', dataIndex: 'match_reason' },
                  ]}
                />
              ),
            },
            {
              key: 'drg-exec',
              label: 'DRG 执行到位分析（下钻）',
              children: (
                <Space direction="vertical" size={16} style={{ width: '100%' }}>
                  <Space wrap>
                    <Text strong>科室下钻筛选：</Text>
                    <Select
                      allowClear
                      placeholder="全院（点击选择科室下钻）"
                      value={selectedDept}
                      onChange={setSelectedDept}
                      style={{ width: 220 }}
                      options={(drgOverview?.departments || []).map((d: any) => ({
                        value: d.department_name,
                        label: `${d.department_name}（${d.case_count}例）`,
                      }))}
                    />
                  </Space>
                  <Table
                    rowKey="case_id"
                    loading={loading}
                    dataSource={drgCases}
                    scroll={{ x: 960 }}
                    pagination={{ pageSize: 8 }}
                    columns={[
                      { title: '病例号', dataIndex: 'case_code', width: 130 },
                      { title: '科室', dataIndex: 'department_name', width: 100 },
                      { title: 'DRG组', render: (_, r) => `${r.drg_code} ${r.drg_name}`, width: 200 },
                      { title: '主诊断', render: (_, r) => `${r.primary_diag_code || '-'} ${r.primary_diag_name || ''}`, width: 180 },
                      { title: '总费用(元)', dataIndex: 'total_cost', width: 110, sorter: (a, b) => a.total_cost - b.total_cost },
                      { title: '费用偏离(%)', dataIndex: 'cost_variance_pct', width: 110, render: (v) => <Tag color={v > 20 ? 'red' : 'green'}>{v}%</Tag> },
                      { title: '结余(元)', dataIndex: 'settlement_balance', width: 110 },
                      { title: '操作', width: 90, render: (_, r) => <Button size="small" type="link" onClick={() => openCaseDetail(r.case_id)}>明细下钻</Button> },
                    ]}
                  />
                </Space>
              ),
            },
            {
              key: 'rules',
              label: `版本化规则库 (${rules.length})`,
              children: (
                <Table
                  rowKey="id"
                  dataSource={rules}
                  pagination={false}
                  scroll={{ x: 860 }}
                  columns={[
                    { title: '规则编码', dataIndex: 'rule_code', width: 130 },
                    { title: '版本', dataIndex: 'version', width: 80 },
                    { title: '规则名称', dataIndex: 'rule_name', width: 220 },
                    { title: '领域', dataIndex: 'domain', width: 110 },
                    { title: '强制性', render: (_, r) => (r.is_mandatory ? <Tag color="blue">正式启用</Tag> : <Tag color="default">非强制（草案不触发）</Tag>), width: 150 },
                    { title: '规则依据', dataIndex: 'source_basis' },
                  ]}
                />
              ),
            },
          ]}
        />
      </Card>

      <Drawer
        title={activeAlert ? `预警证据追溯与人工复核 - ${activeAlert.alert_code}` : ''}
        open={!!activeAlert}
        onClose={() => setActiveAlert(null)}
        width={560}
      >
        {activeAlert && (
          <Space direction="vertical" size={16} style={{ width: '100%' }}>
            <Alert type="warning" showIcon message={activeAlert.disclaimer} />
            <Descriptions bordered column={1} size="small">
              <Descriptions.Item label="预警标题">{activeAlert.title}</Descriptions.Item>
              <Descriptions.Item label="规则来源">{activeAlert.rule_code} (v{activeAlert.rule_version})</Descriptions.Item>
              <Descriptions.Item label="原始记录">{activeAlert.source_type} / {activeAlert.source_record_id}</Descriptions.Item>
              <Descriptions.Item label="判断依据">{activeAlert.basis_summary}</Descriptions.Item>
              <Descriptions.Item label="原始证据 JSON">
                <pre style={{ margin: 0, fontSize: 12, whiteSpace: 'pre-wrap' }}>
                  {JSON.stringify(activeAlert.evidence, null, 2)}
                </pre>
              </Descriptions.Item>
            </Descriptions>
            <Card size="small" title="提交人工复核结论">
              <Space direction="vertical" style={{ width: '100%' }}>
                <Select
                  value={reviewDecision}
                  onChange={setReviewDecision}
                  style={{ width: '100%' }}
                  options={[
                    { value: 'confirmed_issue', label: '确认存在临床/收费问题' },
                    { value: 'false_positive', label: '标记为误报（临床合理）' },
                    { value: 'resolved', label: '已处理并关闭' },
                  ]}
                />
                <Input.TextArea
                  rows={3}
                  placeholder="请输入人工复核依据或误报原因..."
                  value={reviewComment}
                  onChange={(e) => setReviewComment(e.target.value)}
                />
                <Button type="primary" onClick={handleSubmitReview}>保存复核记录</Button>
              </Space>
            </Card>
          </Space>
        )}
      </Drawer>

      <Modal
        title={caseDetail ? `病例执行与费用明细下钻 - ${caseDetail.case.case_code}` : ''}
        open={!!caseDetail}
        onCancel={() => setCaseDetail(null)}
        footer={null}
        width={760}
      >
        {caseDetail && (
          <Space direction="vertical" size={14} style={{ width: '100%' }}>
            <Descriptions bordered size="small" column={2}>
              <Descriptions.Item label="科室">{caseDetail.case.department_name}</Descriptions.Item>
              <Descriptions.Item label="DRG组">{caseDetail.case.drg_code} {caseDetail.case.drg_name}</Descriptions.Item>
              <Descriptions.Item label="主诊断">{caseDetail.case.primary_diag_code} {caseDetail.case.primary_diag_name}</Descriptions.Item>
              <Descriptions.Item label="总费用 / 结余">¥{caseDetail.case.total_cost} / ¥{caseDetail.case.settlement_balance}</Descriptions.Item>
            </Descriptions>
            <Table
              size="small"
              rowKey={(_, idx) => String(idx)}
              dataSource={caseDetail.expenses || []}
              pagination={false}
              columns={[
                { title: '费用分类', dataIndex: 'category_code' },
                { title: '项目名称', dataIndex: 'item_name' },
                { title: '金额(元)', dataIndex: 'amount' },
              ]}
            />
          </Space>
        )}
      </Modal>
    </Space>
  );
};

export default ClinicalCompliancePage;
