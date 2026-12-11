import React, { useEffect, useState } from 'react';
import {
  DatabaseOutlined,
  DeleteOutlined,
  DownloadOutlined,
  PlusOutlined,
  ReloadOutlined,
  UploadOutlined,
} from '@ant-design/icons';
import {
  Alert,
  Button,
  Card,
  Checkbox,
  Col,
  Form,
  Input,
  Modal,
  Popconfirm,
  Row,
  Select,
  Space,
  Table,
  Tabs,
  Tag,
  Typography,
  Upload,
  message,
} from 'antd';
import { useAuth } from '../context/AuthContext';
import { api } from '../services/api';
import { tLabel } from '../utils/zhLabels';

const { Title, Text } = Typography;

export const DataCenterPage: React.FC = () => {
  const { hasPermission } = useAuth();
  const canWrite = hasPermission('data_center:write');

  const [batches, setBatches] = useState<any[]>([]);
  const [backups, setBackups] = useState<any[]>([]);
  const [backupBusy, setBackupBusy] = useState(false);
  const [quality, setQuality] = useState<any[]>([]);
  const [aliases, setAliases] = useState<any[]>([]);
  const [feeMappings, setFeeMappings] = useState<any[]>([]);
  const [departments, setDepartments] = useState<any[]>([]);

  // Upload wizard state
  const [importType, setImportType] = useState<'ops' | 'drg' | 'fee'>('ops');
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [inspectRes, setInspectRes] = useState<any>(null);
  const [colMapping, setColMapping] = useState<Record<string, string>>({});
  const [committing, setCommitting] = useState(false);

  const [aliasModalOpen, setAliasModalOpen] = useState(false);
  const [feeModalOpen, setFeeModalOpen] = useState(false);
  const [aliasForm] = Form.useForm();
  const [feeForm] = Form.useForm();

  const loadAll = () => {
    api.get('/api/v1/data-center/batches').then((r) => setBatches(r.data));
    api.get('/api/v1/data-center/backups').then((r) => setBackups(r.data?.items || [])).catch(() => {});
    api.get('/api/v1/data-center/quality').then((r) => setQuality(r.data));
    api.get('/api/v1/data-center/mappings/departments').then((r) => setAliases(r.data));
    api.get('/api/v1/data-center/mappings/fee-categories').then((r) => setFeeMappings(r.data));
    api.get('/api/v1/system/departments').then((r) => setDepartments(r.data));
  };

  useEffect(() => {
    loadAll();
  }, []);

  const downloadTemplate = async (t: 'ops' | 'drg' | 'fee', label: string) => {
    const res = await api.get(`/api/v1/data-center/templates/${t}`, { responseType: 'blob' });
    const url = window.URL.createObjectURL(new Blob([res.data]));
    const a = document.createElement('a');
    a.href = url;
    a.download = `${label}.xlsx`;
    a.click();
    window.URL.revokeObjectURL(url);
  };

  const handleInspect = async (file: File) => {
    setUploadFile(file);
    const fd = new FormData();
    fd.append('import_type', importType);
    fd.append('file', file);
    try {
      const res = await api.post('/api/v1/data-center/upload/inspect', fd);
      setInspectRes(res.data);
      setColMapping(res.data.auto_mapping || {});
      message.success(`解析成功：共 ${res.data.sheet_names.length} 个工作表、${res.data.total_rows} 行数据`);
    } catch (err: any) {
      message.error(err.response?.data?.detail || '解析 Excel 失败');
    }
    return false;
  };

  const handleCommitUpload = async () => {
    if (!uploadFile) return;
    setCommitting(true);
    const fd = new FormData();
    fd.append('import_type', importType);
    fd.append('column_mapping_json', JSON.stringify(colMapping));
    fd.append('file', uploadFile);
    try {
      const res = await api.post('/api/v1/data-center/upload/commit', fd);
      message.success(
        `导入完成！批次 ${res.data.batch_code}，入库 ${res.data.inserted_rows} 条，自动归一化科室别名 ${res.data.cleaned_department_aliases} 次，质检状态：${res.data.quality_status}`
      );
      setInspectRes(null);
      setUploadFile(null);
      loadAll();
    } catch (err: any) {
      message.error(err.response?.data?.detail || '导入失败');
    } finally {
      setCommitting(false);
    }
  };

  const handleResetDemo = async () => {
    await api.post('/api/v1/data-center/demo/reset');
    message.success('内置演示模拟数据集已重置并重新校验入库');
    loadAll();
  };

  const handleClearBusinessData = async () => {
    try {
      const res = await api.post('/api/v1/data-center/data/clear');
      message.success(`已清空 ${res.data.cleared_tables} 张业务表数据（账号与基础字典已保留）`);
      loadAll();
    } catch (err: any) {
      message.error(err?.response?.data?.detail || '清空失败');
    }
  };

  const handleDeleteBatch = async (batchId: number, filename: string) => {
    try {
      const res = await api.delete(`/api/v1/data-center/batches/${batchId}`);
      const totalDel =
        (res.data.deleted_ops || 0) + (res.data.deleted_drg || 0) + (res.data.deleted_fee || 0);
      message.success(`已删除导入文件「${filename}」及关联 ${totalDel} 条业务记录`);
      loadAll();
    } catch (err: any) {
      message.error(err?.response?.data?.detail || '删除批次失败');
    }
  };

  const handleCreateBackup = async () => {
    setBackupBusy(true);
    try {
      const res = await api.post('/api/v1/data-center/backups/create');
      message.success(`已创建数据库快照：${res.data.filename}`);
      loadAll();
    } catch (err: any) {
      message.error(err?.response?.data?.detail || '创建快照失败');
    } finally {
      setBackupBusy(false);
    }
  };

  const handleRestoreBackup = async (filename: string) => {
    setBackupBusy(true);
    try {
      await api.post(`/api/v1/data-center/backups/${encodeURIComponent(filename)}/restore`);
      message.success(`已从快照「${filename}」恢复数据库，正在刷新页面数据`);
      loadAll();
    } catch (err: any) {
      message.error(err?.response?.data?.detail || '恢复快照失败');
    } finally {
      setBackupBusy(false);
    }
  };

  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      <Card size="small">
        <Row justify="space-between" align="middle" gutter={[12, 12]}>
          <Col>
            <Title level={4} style={{ margin: 0, color: '#0b2e33' }}>
              <DatabaseOutlined /> 数据中心（Excel 导入清洗 · 质检追溯 · 可配置映射）
            </Title>
            <Text type="secondary" style={{ fontSize: 12 }}>
              支持标准模板一键下载与任意列名映射导入，自动执行科室别名归一化、住院次数去重及 6 项数据质检
            </Text>
          </Col>
          {canWrite && (
            <Col>
              <Space>
                <Popconfirm
                  title="确认清空全部业务数据？"
                  description="将删除所有已导入/演示的经营、DRG与外部事件数据，保留账号与字典规则"
                  okText="确认清空"
                  cancelText="取消"
                  okButtonProps={{ danger: true }}
                  onConfirm={handleClearBusinessData}
                >
                  <Button danger icon={<DeleteOutlined />}>清空全部业务数据</Button>
                </Popconfirm>
                <Popconfirm title="确认重置内置演示模拟数据集？" onConfirm={handleResetDemo}>
                  <Button icon={<ReloadOutlined />}>重置演示模拟数据</Button>
                </Popconfirm>
              </Space>
            </Col>
          )}
        </Row>
      </Card>

      <Card size="small">
        <Tabs
          items={[
            {
              key: 'upload',
              label: 'Excel 模板下载与映射上传',
              children: (
                <Space direction="vertical" size="middle" style={{ width: '100%' }}>
                  <Card title="第一步：下载标准 Excel 模板（也可直接上传本院任意列名 Excel）" size="small">
                    <Space wrap>
                      <Button icon={<DownloadOutlined />} onClick={() => downloadTemplate('ops', '全院及科室经营汇总模板')}>
                        下载：经营汇总模板 (.xlsx)
                      </Button>
                      <Button icon={<DownloadOutlined />} onClick={() => downloadTemplate('drg', 'CHS-DRG预估结算盈亏明细模板')}>
                        下载：CHS-DRG 37字段结算模板 (.xlsx)
                      </Button>
                      <Button icon={<DownloadOutlined />} onClick={() => downloadTemplate('fee', '单病种住院病人费用明细清单模板')}>
                        下载：多 Sheet 住院费用明细模板 (.xlsx)
                      </Button>
                    </Space>
                  </Card>

                  {canWrite ? (
                    <Card title="第二步：选择数据类型并上传文件（支持 .xlsx / .csv，费用明细自动读取全部病案号工作表）" size="small">
                      <Space wrap style={{ marginBottom: 16 }}>
                        <Select
                          value={importType}
                          onChange={(v) => {
                            setImportType(v);
                            setInspectRes(null);
                          }}
                          style={{ width: 260 }}
                          options={[
                            { label: '全院/科室经营汇总数据 (ops)', value: 'ops' },
                            { label: 'CHS-DRG 结算盈亏明细', value: 'drg' },
                            { label: '单病种多 Sheet 费用明细清单 (fee)', value: 'fee' },
                          ]}
                        />
                        <Upload beforeUpload={handleInspect} maxCount={1} accept=".xlsx,.xls,.csv" showUploadList={false}>
                          <Button type="primary" icon={<UploadOutlined />}>
                            选择文件并解析表头
                          </Button>
                        </Upload>
                      </Space>

                      {inspectRes && (
                        <Space direction="vertical" size="middle" style={{ width: '100%' }}>
                          <Alert
                            type="info"
                            showIcon
                            message={`已解析文件《${inspectRes.filename}》：检测到 ${inspectRes.sheet_names.length} 个工作表（${inspectRes.sheet_names.slice(0, 5).join(', ')}），共 ${inspectRes.total_rows} 行。请确认下方列映射后点击入库。`}
                          />
                          <Table
                            rowKey="key"
                            size="small"
                            pagination={false}
                            dataSource={inspectRes.expected_fields}
                            columns={[
                              { title: '系统标准字段', dataIndex: 'label', width: 220 },
                              { title: '字段编码', dataIndex: 'key', width: 180 },
                              {
                                title: '匹配上传文件中的列名',
                                render: (_, field: any) => (
                                  <Select
                                    allowClear
                                    style={{ width: '100%' }}
                                    placeholder="未匹配（可留空）"
                                    value={colMapping[field.key]}
                                    onChange={(val) => setColMapping((prev) => ({ ...prev, [field.key]: val }))}
                                    options={inspectRes.headers.map((h: string) => ({ label: h, value: h }))}
                                  />
                                ),
                              },
                            ]}
                          />
                          <Button type="primary" loading={committing} onClick={handleCommitUpload}>
                            执行清洗校验并提交入库
                          </Button>
                        </Space>
                      )}
                    </Card>
                  ) : (
                    <Alert type="warning" message="当前角色为只读权限，仅系统管理员与运营主管可执行 Excel 数据上传。" />
                  )}
                </Space>
              ),
            },
            {
              key: 'batches',
              label: '数据批次与质检报告',
              children: (
                <Space direction="vertical" size="middle" style={{ width: '100%' }}>
                  <Card title="数据版本批次记录" size="small">
                    <Table
                      rowKey="id"
                      size="small"
                      pagination={false}
                      dataSource={batches}
                      columns={[
                        { title: '批次编码', dataIndex: 'batch_code', render: (v, r: any) => <Space><strong>{v}</strong>{r.is_demo && <Tag color="orange">演示</Tag>}</Space> },
                        { title: '来源类型', dataIndex: 'source_type' },
                        { title: '来源文件', dataIndex: 'filename' },
                        { title: '记录数', dataIndex: 'record_count', align: 'right' },
                        {
                          title: '质检状态',
                          dataIndex: 'quality_status',
                          render: (v) => <Tag color={v === 'passed' ? 'green' : v === 'warning' ? 'orange' : 'red'}>{tLabel(v)}</Tag>,
                        },
                        { title: '上传人', dataIndex: 'uploaded_by' },
                        { title: '入库时间', dataIndex: 'created_at', render: (v: string) => v.slice(0, 19).replace('T', ' ') },
                        ...(canWrite
                          ? [
                              {
                                title: '操作',
                                width: 100,
                                render: (_: any, r: any) => (
                                  <Popconfirm
                                    title="确认删除该导入文件及批次数据？"
                                    description={`将级联删除「${r.filename}」入库的全部关联记录`}
                                    okText="删除"
                                    cancelText="取消"
                                    okButtonProps={{ danger: true }}
                                    onConfirm={() => handleDeleteBatch(r.id, r.filename)}
                                  >
                                    <Button size="small" danger icon={<DeleteOutlined />}>
                                      删除
                                    </Button>
                                  </Popconfirm>
                                ),
                              },
                            ]
                          : []),
                      ]}
                    />
                  </Card>
                  <Card
                    title="数据库快照备份与一键恢复（执行删除/清空前自动备份，保留最近 10 份）"
                    size="small"
                    extra={
                      canWrite ? (
                        <Button size="small" type="primary" loading={backupBusy} onClick={handleCreateBackup}>
                          立即创建快照
                        </Button>
                      ) : null
                    }
                  >
                    <Table
                      rowKey="filename"
                      size="small"
                      pagination={false}
                      dataSource={backups}
                      locale={{ emptyText: '暂无快照记录，可在右上角手动创建或执行删除操作时自动生成' }}
                      columns={[
                        { title: '快照文件', dataIndex: 'filename' },
                        {
                          title: '大小',
                          dataIndex: 'size_kb',
                          width: 110,
                          align: 'right',
                          render: (v: number) => (v >= 1024 ? `${(v / 1024).toFixed(2)} MB` : `${v} KB`),
                        },
                        { title: '创建时间', dataIndex: 'created_at', width: 180 },
                        ...(canWrite
                          ? [
                              {
                                title: '操作',
                                width: 100,
                                render: (_: any, r: any) => (
                                  <Popconfirm
                                    title="确认从此快照恢复数据库？"
                                    description={`恢复前系统会自动备份当前状态，随后用「${r.filename}」覆盖当前数据`}
                                    okText="确认恢复"
                                    cancelText="取消"
                                    onConfirm={() => handleRestoreBackup(r.filename)}
                                  >
                                    <Button size="small" loading={backupBusy}>
                                      恢复
                                    </Button>
                                  </Popconfirm>
                                ),
                              },
                            ]
                          : []),
                      ]}
                    />
                  </Card>
                  <Card title="6 项数据质量检测明细（缺失 / 重复 / 非法负数 / 类型 / 周期 / 逻辑）" size="small">
                    <Table
                      rowKey="id"
                      size="small"
                      pagination={{ pageSize: 10 }}
                      dataSource={quality}
                      columns={[
                        { title: '检查类型', dataIndex: 'check_type', width: 110 },
                        {
                          title: '级别',
                          dataIndex: 'severity',
                          width: 90,
                          render: (v) => <Tag color={v === 'error' ? 'red' : v === 'warning' ? 'orange' : 'blue'}>{tLabel(v)}</Tag>,
                        },
                        { title: '目标对象', dataIndex: 'target_ref', width: 200 },
                        { title: '质检详情', dataIndex: 'message' },
                      ]}
                    />
                  </Card>
                </Space>
              ),
            },
            {
              key: 'mappings',
              label: '可配置清洗映射表（科室别名 / 财务科目）',
              children: (
                <Row gutter={[16, 16]}>
                  <Col xs={24} lg={11}>
                    <Card
                      title="科室名称清洗映射表"
                      size="small"
                      extra={
                        canWrite && (
                          <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => setAliasModalOpen(true)}>
                            新增映射
                          </Button>
                        )
                      }
                    >
                      <Table
                        rowKey="id"
                        size="small"
                        pagination={false}
                        dataSource={aliases}
                        columns={[
                          { title: '报表原始名称', dataIndex: 'raw_name' },
                          { title: '清洗后标准科室', dataIndex: 'standard_name', render: (v) => <Tag color="cyan">{v}</Tag> },
                          { title: '说明', dataIndex: 'notes' },
                          ...(canWrite
                            ? [
                                {
                                  title: '操作',
                                  render: (_: any, r: any) => (
                                    <Button
                                      type="text"
                                      danger
                                      size="small"
                                      icon={<DeleteOutlined />}
                                      onClick={async () => {
                                        await api.delete(`/api/v1/data-center/mappings/departments/${r.id}`);
                                        loadAll();
                                      }}
                                    />
                                  ),
                                },
                              ]
                            : []),
                        ]}
                      />
                    </Card>
                  </Col>
                  <Col xs={24} lg={13}>
                    <Card
                      title="财务科目分类映射表"
                      size="small"
                      extra={
                        canWrite && (
                          <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => setFeeModalOpen(true)}>
                            新增科目
                          </Button>
                        )
                      }
                    >
                      <Table
                        rowKey="id"
                        size="small"
                        pagination={{ pageSize: 10 }}
                        dataSource={feeMappings}
                        columns={[
                          { title: '原始财务科目', dataIndex: 'raw_subject' },
                          { title: '标准大类', dataIndex: 'standard_category' },
                          { title: '细分项', dataIndex: 'sub_category' },
                          {
                            title: '属性',
                            render: (_, r: any) => (
                              <Space size={4}>
                                {r.is_tcm && <Tag color="green">中医</Tag>}
                                {r.is_antibiotic && <Tag color="orange">抗菌药</Tag>}
                              </Space>
                            ),
                          },
                          ...(canWrite
                            ? [
                                {
                                  title: '操作',
                                  render: (_: any, r: any) => (
                                    <Button
                                      type="text"
                                      danger
                                      size="small"
                                      icon={<DeleteOutlined />}
                                      onClick={async () => {
                                        await api.delete(`/api/v1/data-center/mappings/fee-categories/${r.id}`);
                                        loadAll();
                                      }}
                                    />
                                  ),
                                },
                              ]
                            : []),
                        ]}
                      />
                    </Card>
                  </Col>
                </Row>
              ),
            },
          ]}
        />
      </Card>

      <Modal
        title="新增科室名称清洗映射"
        open={aliasModalOpen}
        onCancel={() => setAliasModalOpen(false)}
        onOk={async () => {
          const vals = await aliasForm.validateFields();
          await api.post('/api/v1/data-center/mappings/departments', vals);
          message.success('科室别名映射已保存');
          aliasForm.resetFields();
          setAliasModalOpen(false);
          loadAll();
        }}
      >
        <Form form={aliasForm} layout="vertical">
          <Form.Item name="raw_name" label="Excel 中的原始科室名称" rules={[{ required: true }]}>
            <Input placeholder="例如：外二科（泌尿外科）" />
          </Form.Item>
          <Form.Item name="standard_name" label="归一化目标标准科室" rules={[{ required: true }]}>
            <Select options={departments.map((d) => ({ label: d.name, value: d.name }))} />
          </Form.Item>
          <Form.Item name="notes" label="备注">
            <Input />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title="新增财务科目分类映射"
        open={feeModalOpen}
        onCancel={() => setFeeModalOpen(false)}
        onOk={async () => {
          const vals = await feeForm.validateFields();
          await api.post('/api/v1/data-center/mappings/fee-categories', vals);
          message.success('财务科目映射已保存');
          feeForm.resetFields();
          setFeeModalOpen(false);
          loadAll();
        }}
      >
        <Form form={feeForm} layout="vertical">
          <Form.Item name="raw_subject" label="原始财务科目" rules={[{ required: true }]}>
            <Input placeholder="例如：草药费" />
          </Form.Item>
          <Form.Item name="standard_category" label="标准费用大类" rules={[{ required: true }]}>
            <Select
              options={[
                { label: '药品费用', value: '药品费用' },
                { label: '检查检验费用', value: '检查检验费用' },
                { label: '治疗费用', value: '治疗费用' },
                { label: '手术及材料费用', value: '手术及材料费用' },
                { label: '床位护理及其他', value: '床位护理及其他' },
              ]}
            />
          </Form.Item>
          <Form.Item name="sub_category" label="细分项" rules={[{ required: true }]}>
            <Input placeholder="例如：中药饮片" />
          </Form.Item>
          <Form.Item name="is_tcm" valuePropName="checked">
            <Checkbox>计入中医药特色费用统计</Checkbox>
          </Form.Item>
          <Form.Item name="is_antibiotic" valuePropName="checked">
            <Checkbox>计入抗菌药物专项统计</Checkbox>
          </Form.Item>
        </Form>
      </Modal>
    </Space>
  );
};
