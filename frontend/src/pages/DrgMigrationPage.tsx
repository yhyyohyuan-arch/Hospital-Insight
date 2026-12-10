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
  Popconfirm,
  Row,
  Select,
  Space,
  Statistic,
  Table,
  Tabs,
  Tag,
  Typography,
  Upload,
  message,
} from 'antd';
import {
  CheckCircleOutlined,
  CloudUploadOutlined,
  DeleteOutlined,
  DiffOutlined,
  FileSyncOutlined,
  ReloadOutlined,
} from '@ant-design/icons';
import { api } from '../services/api';
import { tLabel } from '../utils/zhLabels';

const { Title, Text } = Typography;
const { Dragger } = Upload;

const DIFF_TAG: Record<string, { text: string; color: string }> = {
  added: { text: '新增', color: 'green' },
  removed: { text: '删除', color: 'red' },
  modified: { text: '综合修改', color: 'orange' },
  scope_changed: { text: '适用范围变化', color: 'purple' },
  attribute_changed: { text: '属性变化', color: 'blue' },
  pending_confirmation: { text: '待确认', color: 'gold' },
};

export const DrgMigrationPage: React.FC = () => {
  const [loading, setLoading] = useState(false);
  const [versions, setVersions] = useState<any[]>([]);
  const [uploadVerId, setUploadVerId] = useState<number | undefined>(undefined);
  const [sourceVerId, setSourceVerId] = useState<number | undefined>(undefined);
  const [targetVerId, setTargetVerId] = useState<number | undefined>(undefined);
  const [diffs, setDiffs] = useState<any[]>([]);
  const [catFilter, setCatFilter] = useState<string | undefined>(undefined);
  const [impactRuns, setImpactRuns] = useState<any[]>([]);
  const [remediations, setRemediations] = useState<any[]>([]);
  const [activeDiff, setActiveDiff] = useState<any>(null);
  const [verifyTask, setVerifyTask] = useState<any>(null);
  const [verifyNote, setVerifyNote] = useState('');
  const [verifyStatus, setVerifyStatus] = useState('verified_effective');

  const loadAll = async () => {
    setLoading(true);
    try {
      const [vRes, dRes, iRes, rRes] = await Promise.all([
        api.get('/api/drg-versions'),
        api.get('/api/drg-diff/items', { params: { entity_category: catFilter } }),
        api.get('/api/drg-impact/runs'),
        api.get('/api/remediation/tasks'),
      ]);
      const vList = vRes.data.items || [];
      setVersions(vList);
      if (vList.length >= 2 && !sourceVerId) {
        setSourceVerId(vList[0].id);
        setTargetVerId(vList[1].id);
        setUploadVerId(vList[1].id);
      } else if (vList.length === 1 && !uploadVerId) {
        setUploadVerId(vList[0].id);
      }
      setDiffs(dRes.data.items || []);
      setImpactRuns(iRes.data.items || []);
      setRemediations(rRes.data.items || []);
    } catch {
      message.error('加载 DRG 版本迁移中心数据失败');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, [catFilter]);

  const handleUpload = async (file: File) => {
    if (!uploadVerId) {
      message.warning('请先选择归属的 DRG 版本');
      return Upload.LIST_IGNORE;
    }
    const form = new FormData();
    form.append('file', file);
    try {
      const res = await api.post(`/api/drg-versions/${uploadVerId}/documents`, form, {
        headers: { 'Content-Type': 'multipart/form-data' },
      });
      if (res.data.duplicate_detected) {
        message.info(res.data.message);
      } else if (res.data.parse_status === 'parsed') {
        message.success(`上传并解析成功（提取 ${res.data.parsed_item_count} 条结构化条目）`);
      } else {
        message.warning(`原文件已保存，但解析失败：${res.data.parse_error}`);
      }
      loadAll();
    } catch (err: any) {
      message.error(err?.response?.data?.detail || '文件上传失败');
    }
    return false;
  };

  const handleRetryDoc = async (docId: number) => {
    try {
      const res = await api.post(`/api/drg-versions/documents/${docId}/retry`);
      message.info(`重试完成：${res.data.parse_status}（已重试 ${res.data.retry_count} 次）`);
      loadAll();
    } catch {
      message.error('重试失败');
    }
  };

  const handleDeleteDoc = async (docId: number) => {
    try {
      const res = await api.delete(`/api/drg-versions/documents/${docId}`);
      message.success(`已删除「${res.data.filename}」（同步清理 ${res.data.removed_items ?? 0} 条解析条目）`);
      loadAll();
    } catch (err: any) {
      message.error(err?.response?.data?.detail || '删除失败');
    }
  };

  const handleApproveVersion = async (verId: number) => {
    try {
      await api.post(`/api/drg-versions/${verId}/review`, { review_status: 'approved', is_rules_complete: true });
      message.success('版本已人工审核通过');
      loadAll();
    } catch {
      message.error('审核失败');
    }
  };

  const handleCompare = async () => {
    if (!sourceVerId || !targetVerId) return;
    try {
      const res = await api.post('/api/drg-diff/compare', null, {
        params: { source_version_id: sourceVerId, target_version_id: targetVerId },
      });
      message.success(`结构化差异比对完成，共识别 ${res.data.total_diffs} 项变化`);
      loadAll();
    } catch {
      message.error('差异比对失败');
    }
  };

  const handleRunImpact = async () => {
    if (!sourceVerId || !targetVerId) return;
    try {
      const res = await api.post('/api/drg-impact/run', null, {
        params: { source_version_id: sourceVerId, target_version_id: targetVerId },
      });
      message.success(`医院影响模拟完成：${res.data.run_code}`);
      loadAll();
    } catch {
      message.error('影响分析执行失败');
    }
  };

  const handleVerifyTask = async () => {
    if (!verifyTask) return;
    try {
      await api.patch(`/api/remediation/tasks/${verifyTask.id}`, {
        review_conclusion: verifyNote || '已完成效果验证',
        verification_status: verifyStatus,
      });
      message.success('整改任务状态已更新');
      setVerifyTask(null);
      setVerifyNote('');
      loadAll();
    } catch {
      message.error('更新整改任务失败');
    }
  };

  const latestImpact = impactRuns[0];

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Card bordered={false}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
          <div>
            <Title level={4} style={{ margin: 0 }}>
              <FileSyncOutlined style={{ color: '#0a7e8c', marginRight: 8 }} />
              DRG 2.0 / 3.0 版本迁移与医院影响分析中心
            </Title>
            <Text type="secondary">
              官方文件原文留存与解析 · 10类实体结构化差异比对 · 医院影响模拟与统一整改闭环
            </Text>
          </div>
          <Tag color="cyan">仅演示环境 · 模拟测算非真实结算</Tag>
        </div>
      </Card>

      <Card bordered={false}>
        <Tabs
          items={[
            {
              key: 'versions',
              label: `1. 版本与官方文件管理 (${versions.length})`,
              children: (
                <Row gutter={[16, 16]}>
                  <Col xs={24} lg={9}>
                    <Card size="small" title="上传 DRG 官方政策文件（保留原文件）">
                      <Space direction="vertical" size={12} style={{ width: '100%' }}>
                        <Select
                          style={{ width: '100%' }}
                          placeholder="选择目标 DRG 版本"
                          value={uploadVerId}
                          onChange={setUploadVerId}
                          options={versions.map((v) => ({ value: v.id, label: `${v.version_code} (${v.version_name})` }))}
                        />
                        <Dragger
                          multiple={false}
                          showUploadList={false}
                          accept=".pdf,.xlsx,.xls,.docx,.csv"
                          beforeUpload={handleUpload}
                        >
                          <p className="ant-upload-drag-icon">
                            <CloudUploadOutlined style={{ color: '#0a7e8c', fontSize: 36 }} />
                          </p>
                          <p className="ant-upload-text">将官方文件拖入此处，或点击上传</p>
                          <p className="ant-upload-hint">支持 PDF / XLSX / XLS / DOCX / CSV · 自动 SHA-256 查重与原件留存</p>
                        </Dragger>
                      </Space>
                    </Card>
                  </Col>
                  <Col xs={24} lg={15}>
                    <Table
                      rowKey="id"
                      loading={loading}
                      dataSource={versions}
                      pagination={false}
                      expandable={{
                        defaultExpandAllRows: true,
                        expandedRowRender: (ver) => (
                          <Table
                            size="small"
                            rowKey="id"
                            dataSource={ver.documents || []}
                            pagination={false}
                            locale={{ emptyText: '该版本暂未上传 DRG 官方文件' }}
                            columns={[
                              { title: '文件名', dataIndex: 'filename' },
                              { title: '格式', dataIndex: 'file_ext', width: 70, render: (v) => <Tag>{v.toUpperCase()}</Tag> },
                              { title: '解析状态', dataIndex: 'parse_status', width: 100, render: (v) => <Tag color={v === 'parsed' ? 'green' : 'red'}>{tLabel(v)}</Tag> },
                              { title: '提取条目', dataIndex: 'parsed_item_count', width: 90 },
                              { title: '错误信息', dataIndex: 'parse_error', render: (v) => v || '-' },
                              {
                                title: '操作',
                                width: 160,
                                render: (_: any, doc: any) => (
                                  <Space size={6}>
                                    <Button size="small" icon={<ReloadOutlined />} onClick={() => handleRetryDoc(doc.id)}>
                                      重试
                                    </Button>
                                    <Popconfirm
                                      title="确定删除该 DRG 文件？"
                                      description="将同步移除该文件提取的解析条目"
                                      okText="删除"
                                      cancelText="取消"
                                      okButtonProps={{ danger: true }}
                                      onConfirm={() => handleDeleteDoc(doc.id)}
                                    >
                                      <Button size="small" danger icon={<DeleteOutlined />}>
                                        删除
                                      </Button>
                                    </Popconfirm>
                                  </Space>
                                ),
                              },
                            ]}
                          />
                        ),
                      }}
                      columns={[
                        { title: '版本编号', dataIndex: 'version_code', width: 150 },
                        { title: '版本名称', dataIndex: 'version_name' },
                        { title: '发布/生效', render: (_, r) => `${r.published_date} / ${r.effective_date}`, width: 180 },
                        { title: '审核状态', dataIndex: 'review_status', width: 110, render: (v) => <Tag color={v === 'approved' ? 'green' : 'gold'}>{tLabel(v)}</Tag> },
                        {
                          title: '操作',
                          width: 110,
                          render: (_: any, v: any) =>
                            v.review_status !== 'approved' ? (
                              <Button size="small" type="link" onClick={() => handleApproveVersion(v.id)}>审核通过</Button>
                            ) : (
                              <Tag icon={<CheckCircleOutlined />} color="success">已核准</Tag>
                            ),
                        },
                      ]}
                    />
                  </Col>
                </Row>
              ),
            },
            {
              key: 'diffs',
              label: `2. 结构化差异比对 (${diffs.length})`,
              children: (
                <Space direction="vertical" size={12} style={{ width: '100%' }}>
                  <Space wrap>
                    <Select
                      style={{ width: 200 }}
                      value={sourceVerId}
                      onChange={setSourceVerId}
                      placeholder="基准版本 (2.0)"
                      options={versions.map((v) => ({ value: v.id, label: v.version_code }))}
                    />
                    <Text>对比</Text>
                    <Select
                      style={{ width: 200 }}
                      value={targetVerId}
                      onChange={setTargetVerId}
                      placeholder="目标版本 (3.0)"
                      options={versions.map((v) => ({ value: v.id, label: v.version_code }))}
                    />
                    <Button type="primary" icon={<DiffOutlined />} onClick={handleCompare}>执行结构化比对</Button>
                    <Select
                      allowClear
                      style={{ width: 160 }}
                      placeholder="按10类实体筛选"
                      value={catFilter}
                      onChange={setCatFilter}
                      options={[
                        { value: 'grouping_rule', label: '分组规则' },
                        { value: 'drg_group', label: 'DRG组别' },
                        { value: 'diagnosis_code', label: '诊断编码' },
                        { value: 'procedure_code', label: '手术操作编码' },
                        { value: 'drug_catalog', label: '药品目录' },
                        { value: 'treatment_item', label: '治疗项目' },
                        { value: 'exam_lab_item', label: '检查检验' },
                        { value: 'medical_service', label: '医疗服务' },
                        { value: 'consumable', label: '医用耗材' },
                        { value: 'payment_param', label: '支付参数' },
                      ]}
                    />
                  </Space>
                  <Table
                    rowKey="id"
                    loading={loading}
                    dataSource={diffs}
                    scroll={{ x: 960 }}
                    pagination={{ pageSize: 10 }}
                    columns={[
                      { title: '实体类别', dataIndex: 'entity_category', width: 130, render: (v) => <Tag>{tLabel(v)}</Tag> },
                      { title: '编码', dataIndex: 'item_code', width: 120 },
                      { title: '名称', dataIndex: 'item_name', width: 200 },
                      { title: '差异类型', dataIndex: 'diff_type', width: 120, render: (v) => <Tag color={DIFF_TAG[v]?.color}>{DIFF_TAG[v]?.text || v}</Tag> },
                      { title: '变更摘要', dataIndex: 'change_summary' },
                      { title: '原文证据', width: 100, render: (_, r) => <Button size="small" type="link" onClick={() => setActiveDiff(r)}>查看证据</Button> },
                    ]}
                  />
                </Space>
              ),
            },
            {
              key: 'impact',
              label: `3. 医院影响模拟与整改闭环 (${remediations.length})`,
              children: (
                <Space direction="vertical" size={16} style={{ width: '100%' }}>
                  <Space wrap>
                    <Button type="primary" onClick={handleRunImpact}>运行医院影响模拟测算</Button>
                    <Text type="secondary">所有测算均为模拟结果（simulation），严格区分于真实医保结算。</Text>
                  </Space>

                  {latestImpact && (
                    <>
                      {!latestImpact.regrouping_allowed && (
                        <Alert
                          type="warning"
                          showIcon
                          message="历史病例重分组模拟已拦截"
                          description={(latestImpact.blocker_reasons || []).join('；')}
                        />
                      )}
                      <Row gutter={[16, 16]}>
                        <Col xs={12} md={6}><Card size="small"><Statistic title="受影响科室" value={latestImpact.summary?.affected_department_count || 0} /></Card></Col>
                        <Col xs={12} md={6}><Card size="small"><Statistic title="受影响DRG组" value={latestImpact.summary?.affected_drg_group_count || 0} /></Card></Col>
                        <Col xs={12} md={6}><Card size="small"><Statistic title="受影响病例数" value={latestImpact.summary?.affected_case_count || 0} /></Card></Col>
                        <Col xs={12} md={6}><Card size="small"><Statistic title="模拟医保支付变化(元)" value={latestImpact.summary?.simulated_revenue_delta ?? '未解锁'} /></Card></Col>
                      </Row>
                    </>
                  )}

                  <Table
                    rowKey="id"
                    dataSource={remediations}
                    scroll={{ x: 960 }}
                    pagination={{ pageSize: 8 }}
                    columns={[
                      { title: '任务编号', dataIndex: 'task_code', width: 120 },
                      { title: '来源', dataIndex: 'source_type', width: 130, render: (v) => <Tag>{tLabel(v)}</Tag> },
                      { title: '整改标题', dataIndex: 'title', width: 220 },
                      { title: '责任科室/人', render: (_, r) => `${r.department_name} / ${r.owner_name}`, width: 150 },
                      { title: '截止日期', dataIndex: 'due_date', width: 110 },
                      { title: '验证状态', dataIndex: 'verification_status', width: 130, render: (v) => <Tag color={v === 'verified_effective' ? 'green' : 'blue'}>{tLabel(v)}</Tag> },
                      { title: '操作', width: 100, render: (_, r) => <Button size="small" type="link" onClick={() => setVerifyTask(r)}>复核验证</Button> },
                    ]}
                  />
                </Space>
              ),
            },
          ]}
        />
      </Card>

      <Drawer
        title={activeDiff ? `差异原文证据定位 - ${activeDiff.item_code} ${activeDiff.item_name || ''}` : ''}
        open={!!activeDiff}
        onClose={() => setActiveDiff(null)}
        width={580}
      >
        {activeDiff && (() => {
          const renderEvidence = (ev: any, emptyTip: string) => {
            if (!ev || (typeof ev === 'object' && Object.keys(ev).length === 0)) {
              return <Text type="secondary">{emptyTip}</Text>;
            }
            if (typeof ev === 'string') {
              return <Text>{ev}</Text>;
            }
            const locParts = [
              ev.page ? `第 ${ev.page} 页` : '',
              ev.section || '',
              ev.table_ref ? `定位 ${ev.table_ref}` : '',
            ].filter(Boolean);
            return (
              <Space direction="vertical" size={6} style={{ width: '100%' }}>
                {ev.document_name && (
                  <div>
                    <Text type="secondary">来源文件：</Text>
                    <Text strong>{ev.document_name}</Text>
                  </div>
                )}
                {locParts.length > 0 && (
                  <div>
                    <Text type="secondary">原文位置：</Text>
                    <Text>{locParts.join(' · ')}</Text>
                  </div>
                )}
                {ev.evidence_text && (
                  <div
                    style={{
                      background: '#f7fbfd',
                      borderLeft: '3px solid #0a7e8c',
                      padding: '8px 12px',
                      borderRadius: 4,
                      lineHeight: 1.7,
                      whiteSpace: 'pre-wrap',
                    }}
                  >
                    {ev.evidence_text}
                  </div>
                )}
              </Space>
            );
          };

          return (
            <Descriptions bordered column={1} size="small">
              <Descriptions.Item label="实体类别">
                <Tag>{tLabel(activeDiff.entity_category)}</Tag>
              </Descriptions.Item>
              <Descriptions.Item label="编码 / 名称">
                {activeDiff.item_code} — {activeDiff.item_name}
              </Descriptions.Item>
              <Descriptions.Item label="差异类型">
                <Tag color={DIFF_TAG[activeDiff.diff_type]?.color}>
                  {DIFF_TAG[activeDiff.diff_type]?.text || activeDiff.diff_type}
                </Tag>
              </Descriptions.Item>
              <Descriptions.Item label="变更摘要">{activeDiff.change_summary}</Descriptions.Item>
              <Descriptions.Item label="基准版本原文证据">
                {renderEvidence(activeDiff.source_evidence, '基准版本未收录该条目')}
              </Descriptions.Item>
              <Descriptions.Item label="目标版本原文证据">
                {renderEvidence(activeDiff.target_evidence, '目标版本未收录或已移除该条目')}
              </Descriptions.Item>
            </Descriptions>
          );
        })()}
      </Drawer>

      <Modal
        title={verifyTask ? `整改效果验证 - ${verifyTask.task_code}` : ''}
        open={!!verifyTask}
        onCancel={() => setVerifyTask(null)}
        onOk={handleVerifyTask}
      >
        <Space direction="vertical" style={{ width: '100%' }}>
          <Select
            value={verifyStatus}
            onChange={setVerifyStatus}
            style={{ width: '100%' }}
            options={[
              { value: 'in_progress', label: '整改推进中' },
              { value: 'verified_effective', label: '复核有效（达标）' },
              { value: 'verified_ineffective', label: '复核未达标（需继续整改）' },
              { value: 'closed', label: '已归档关闭' },
            ]}
          />
          <Input.TextArea rows={3} placeholder="请输入复核结论与整改后指标说明..." value={verifyNote} onChange={(e) => setVerifyNote(e.target.value)} />
        </Space>
      </Modal>
    </Space>
  );
};

export default DrgMigrationPage;
