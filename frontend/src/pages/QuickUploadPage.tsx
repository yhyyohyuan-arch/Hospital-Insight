import React, { useEffect, useState } from 'react';
import {
  Button,
  Card,
  Col,
  Empty,
  Popconfirm,
  message,
  Row,
  Select,
  Space,
  Switch,
  Tag,
  Typography,
  Upload,
} from 'antd';
import {
  ArrowRightOutlined,
  CheckCircleOutlined,
  CloudUploadOutlined,
  DeleteOutlined,
  DownloadOutlined,
  FileExcelOutlined,
  RobotOutlined,
} from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import { api } from '../services/api';

const { Title, Text } = Typography;
const { Dragger } = Upload;

type ImportMode = 'auto' | 'ops' | 'drg' | 'fee';
type ResolvedImportType = 'ops' | 'drg' | 'fee';

interface SheetPlan {
  sheet_name: string;
  import_type: ResolvedImportType;
  target_label: string;
  target_route: string;
  total_rows: number;
  auto_mapping: Record<string, string>;
  mapped_count: number;
  routing_confidence: number;
  routing_reason: string;
}

interface CommittedSheetResult {
  sheetName: string;
  targetLabel: string;
  targetRoute: string;
  batchCode: string;
  insertedRows: number;
  createdDepts: number;
}

interface QueueItem {
  id: string;
  file: File;
  importType: ResolvedImportType;
  targetLabel?: string;
  targetRoute?: string;
  routedBy?: string;
  routingConfidence?: number;
  routingReason?: string;
  model?: string;
  status: 'inspecting' | 'ready' | 'committing' | 'committed' | 'error';
  totalRows?: number;
  mappedCount?: number;
  autoMapping?: Record<string, string>;
  sheetPlans?: SheetPlan[];
  committedSheets?: CommittedSheetResult[];
  batchIds?: number[];
  batchCode?: string;
  insertedRows?: number;
  cleanedAliases?: number;
  createdDepts?: number;
  errorMsg?: string;
}

const TYPE_OPTIONS: Array<{ label: string; value: ImportMode }> = [
  { label: 'Qwen 智能识别去向（自动分流）', value: 'auto' },
  { label: '经营日报', value: 'ops' },
  { label: 'DRG 结算明细', value: 'drg' },
  { label: '病例费用明细', value: 'fee' },
];

const TYPE_LABEL: Record<ResolvedImportType, string> = {
  ops: '经营日报',
  drg: 'DRG 结算明细',
  fee: '病例费用明细',
};

const TYPE_ROUTE: Record<ResolvedImportType, string> = {
  ops: '/departments',
  drg: '/drg',
  fee: '/drg-intelligence',
};

export const QuickUploadPage: React.FC = () => {
  const navigate = useNavigate();
  const [importMode, setImportMode] = useState<ImportMode>('auto');
  const [autoCommit, setAutoCommit] = useState(true);
  const [qwenInfo, setQwenInfo] = useState<{ configured: boolean; model: string }>({
    configured: false,
    model: '',
  });
  const [queue, setQueue] = useState<QueueItem[]>([]);

  useEffect(() => {
    api
      .get('/api/v1/data-center/qwen-status')
      .then((res) => setQwenInfo({ configured: !!res.data.configured, model: res.data.model || '' }))
      .catch(() => {});
  }, []);

  const handleDownloadTemplate = async () => {
    const tplType: ResolvedImportType = importMode === 'auto' ? 'ops' : importMode;
    try {
      const res = await api.get(`/api/v1/data-center/templates/${tplType}`, { responseType: 'blob' });
      const url = window.URL.createObjectURL(new Blob([res.data]));
      const a = document.createElement('a');
      a.href = url;
      a.download = `hospital_insight_template_${tplType}.xlsx`;
      a.click();
      window.URL.revokeObjectURL(url);
    } catch (e: any) {
      message.error(e?.response?.data?.detail || '模板下载失败');
    }
  };

  const commitItem = async (
    id: string,
    file: File,
    resolvedType: ResolvedImportType,
    autoMapping: Record<string, string>,
    targetLabel: string,
    sheetPlans?: SheetPlan[]
  ) => {
    setQueue((prev) => prev.map((q) => (q.id === id ? { ...q, status: 'committing' } : q)));
    try {
      if (sheetPlans && sheetPlans.length > 0) {
        const committedSheets: CommittedSheetResult[] = [];
        const batchIds: number[] = [];
        let totalInserted = 0;
        let totalAliases = 0;
        let totalCreatedDepts = 0;
        for (const plan of sheetPlans) {
          const form = new FormData();
          form.append('import_type', plan.import_type);
          form.append('column_mapping_json', JSON.stringify(plan.auto_mapping || {}));
          form.append('sheet_name', plan.sheet_name);
          form.append('file', file);
          const res = await api.post('/api/v1/data-center/upload/commit', form, {
            headers: { 'Content-Type': 'multipart/form-data' },
            timeout: 120000,
          });
          if (res.data.batch_id) batchIds.push(Number(res.data.batch_id));
          const ins = Number(res.data.inserted_rows ?? 0);
          const crd = Number(res.data.created_departments ?? 0);
          totalInserted += ins;
          totalAliases += Number(res.data.cleaned_department_aliases ?? 0);
          totalCreatedDepts += crd;
          committedSheets.push({
            sheetName: plan.sheet_name,
            targetLabel: plan.target_label,
            targetRoute: plan.target_route,
            batchCode: res.data.batch_code,
            insertedRows: ins,
            createdDepts: crd,
          });
        }
        setQueue((prev) =>
          prev.map((q) =>
            q.id === id
              ? {
                  ...q,
                  status: 'committed',
                  batchIds,
                  batchCode: committedSheets.map((s) => s.batchCode).join(', '),
                  insertedRows: totalInserted,
                  cleanedAliases: totalAliases,
                  createdDepts: totalCreatedDepts,
                  committedSheets,
                }
              : q
          )
        );
        message.success(
          `${file.name} 已自动分流 ${committedSheets.length} 个工作表，共入库 ${totalInserted} 条`
        );
        return;
      }

      const form = new FormData();
      form.append('import_type', resolvedType);
      form.append('column_mapping_json', JSON.stringify(autoMapping || {}));
      form.append('file', file);
      const res = await api.post('/api/v1/data-center/upload/commit', form, {
        headers: { 'Content-Type': 'multipart/form-data' },
        timeout: 120000,
      });
      setQueue((prev) =>
        prev.map((q) =>
          q.id === id
            ? {
                ...q,
                status: 'committed',
                batchIds: res.data.batch_id ? [Number(res.data.batch_id)] : [],
                batchCode: res.data.batch_code,
                insertedRows: res.data.inserted_rows,
                cleanedAliases: res.data.cleaned_department_aliases,
                createdDepts: res.data.created_departments ?? 0,
              }
            : q
        )
      );
      message.success(`${file.name} 已自动入库至「${targetLabel}」（${res.data.inserted_rows ?? 0} 条）`);
    } catch (e: any) {
      const err = e?.response?.data?.detail || '入库失败';
      setQueue((prev) =>
        prev.map((q) => (q.id === id ? { ...q, status: 'error', errorMsg: err } : q))
      );
      message.error(err);
    }
  };

  const handleFileDrop = async (file: File) => {
    const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    const newItem: QueueItem = {
      id,
      file,
      importType: importMode === 'auto' ? 'ops' : importMode,
      status: 'inspecting',
    };
    setQueue((prev) => [newItem, ...prev]);

    try {
      const form = new FormData();
      form.append('import_type', importMode);
      form.append('file', file);
      const res = await api.post('/api/v1/data-center/upload/inspect', form, {
        headers: { 'Content-Type': 'multipart/form-data' },
        timeout: 120000,
      });
      const resolvedType = (res.data.import_type || 'ops') as ResolvedImportType;
      const autoMapping: Record<string, string> = res.data.auto_mapping || {};
      const sheetPlans: SheetPlan[] = Array.isArray(res.data.sheet_plans) ? res.data.sheet_plans : [];
      const mappedCount = Object.keys(autoMapping).length;
      const targetLabel = res.data.target_label || TYPE_LABEL[resolvedType];
      const targetRoute = res.data.target_route || TYPE_ROUTE[resolvedType];
      const confidence = Number(res.data.routing_confidence ?? 0);

      setQueue((prev) =>
        prev.map((item) =>
          item.id === id
            ? {
                ...item,
                importType: resolvedType,
                targetLabel,
                targetRoute,
                routedBy: res.data.routed_by,
                routingConfidence: confidence,
                routingReason: res.data.routing_reason,
                model: res.data.model,
                status: 'ready',
                totalRows: res.data.total_rows,
                mappedCount,
                autoMapping,
                sheetPlans,
              }
            : item
        )
      );

      if (autoCommit && confidence >= 0.7 && (mappedCount >= 2 || sheetPlans.length > 0)) {
        await commitItem(id, file, resolvedType, autoMapping, targetLabel, sheetPlans);
      } else {
        message.success(`${file.name} 已识别归属「${targetLabel}」，请确认入库`);
      }
    } catch (e: any) {
      const err =
        e?.response?.data?.detail ||
        (e?.code === 'ECONNABORTED' ? 'Qwen 多表识别超时，请重试' : e?.message) ||
        '解析失败，请检查文件格式';
      setQueue((prev) =>
        prev.map((item) => (item.id === id ? { ...item, status: 'error', errorMsg: err } : item))
      );
      message.error(`${file.name}: ${err}`);
    }
    return false;
  };

  const handleUndoCommitted = async (item: QueueItem) => {
    const ids = item.batchIds || [];
    if (ids.length === 0) return;
    try {
      for (const bid of ids) {
        await api.delete(`/api/v1/data-center/batches/${bid}`);
      }
      setQueue((prev) => prev.filter((q) => q.id !== item.id));
      message.success(`已撤回并删除「${item.file.name}」入库的全部数据`);
    } catch (e: any) {
      message.error(e?.response?.data?.detail || '撤回删除失败');
    }
  };

  const handleCommit = async (item: QueueItem) => {
    await commitItem(
      item.id,
      item.file,
      item.importType,
      item.autoMapping || {},
      item.targetLabel || TYPE_LABEL[item.importType],
      item.sheetPlans
    );
  };

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Space style={{ justifyContent: 'space-between', width: '100%' }} wrap>
        <Space>
          <CloudUploadOutlined style={{ fontSize: 20, color: '#0a7e8c' }} />
          <Title level={4} style={{ margin: 0, color: '#0f2537' }}>
            智能数据导入工作台
          </Title>
        </Space>
        <Space wrap>
          <Tag
            icon={<RobotOutlined />}
            color={qwenInfo.configured ? 'green' : 'gold'}
          >
            {qwenInfo.configured
              ? `Qwen 智能分流在线（${qwenInfo.model}）`
              : '规则智能分流模式（未配置 Qwen 密钥）'}
          </Tag>
          <Tag color="cyan">自动识别去向 · 语义字段映射 · 科室别名清洗</Tag>
          <Tag color="blue">仅演示环境（禁止上传患者个人隐私信息）</Tag>
        </Space>
      </Space>

      <Row gutter={[16, 16]} align="stretch">
        <Col xs={24} lg={12}>
          <Card
            variant="borderless"
            title="1. 拖入任意经营 / DRG / 费用表格"
            extra={<Text type="secondary" style={{ fontSize: 12 }}>支持 .xlsx / .xls / .csv</Text>}
            style={{ height: '100%', boxShadow: '0 2px 10px rgba(15,37,55,0.05)' }}
          >
            <Dragger
              accept=".xlsx,.xls,.csv"
              multiple
              showUploadList={false}
              beforeUpload={handleFileDrop}
              style={{
                minHeight: 360,
                display: 'flex',
                flexDirection: 'column',
                justifyContent: 'center',
                background: '#f7fbfd',
                border: '2px dashed #7cc4cf',
                borderRadius: 12,
                padding: '32px 20px',
              }}
            >
              <p className="ant-upload-drag-icon" style={{ marginBottom: 16 }}>
                <FileExcelOutlined style={{ fontSize: 56, color: '#0a7e8c' }} />
              </p>
              <p style={{ fontSize: 18, fontWeight: 700, color: '#0f2537', marginBottom: 8 }}>
                直接拖入文件，Qwen 自动判断归属并分流落库
              </p>
              <p style={{ fontSize: 13, color: '#6b8294', margin: 0 }}>
                无需手选表类型，支持非标准列名语义匹配，松手即可自动送入对应业务模块
              </p>
            </Dragger>

            <Space
              style={{
                marginTop: 16,
                width: '100%',
                justifyContent: 'space-between',
                flexWrap: 'wrap',
              }}
            >
              <Space wrap>
                <Text strong>分流模式：</Text>
                <Select
                  value={importMode}
                  onChange={(v) => setImportMode(v)}
                  style={{ width: 220 }}
                  options={TYPE_OPTIONS}
                />
                <Space size={6}>
                  <Switch size="small" checked={autoCommit} onChange={setAutoCommit} />
                  <Text style={{ fontSize: 12 }}>识别后自动入库</Text>
                </Space>
              </Space>
              <Button icon={<DownloadOutlined />} onClick={handleDownloadTemplate}>
                下载标准模板
              </Button>
            </Space>
          </Card>
        </Col>

        <Col xs={24} lg={12}>
          <Card
            variant="borderless"
            title="2. 智能分流与入库记录"
            extra={
              <Space>
                <Button size="small" onClick={() => navigate('/data-center')}>
                  管理/删除历史导入文件
                </Button>
                <Button
                  size="small"
                  icon={<DeleteOutlined />}
                  disabled={queue.length === 0}
                  onClick={() => setQueue([])}
                >
                  清空列表
                </Button>
              </Space>
            }
            style={{ height: '100%', boxShadow: '0 2px 10px rgba(15,37,55,0.05)' }}
            styles={{ body: { minHeight: 430, display: 'flex', flexDirection: 'column' } }}
          >
            {queue.length === 0 ? (
              <div
                style={{
                  flex: 1,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                }}
              >
                <Empty description="暂无导入记录，拖入文件后将自动识别去向并落库" />
              </div>
            ) : (
              <Space direction="vertical" size={12} style={{ width: '100%' }}>
                {queue.map((item) => (
                  <Card
                    key={item.id}
                    size="small"
                    style={{ background: '#f9fcfd', border: '1px solid #e6eff4' }}
                  >
                    <Space style={{ justifyContent: 'space-between', width: '100%' }} wrap>
                      <Space direction="vertical" size={4}>
                        <Space wrap>
                          <Text strong>{item.file.name}</Text>
                          <Tag color="geekblue">{item.targetLabel || TYPE_LABEL[item.importType]}</Tag>
                          {item.routedBy === 'qwen' && (
                            <Tag color="purple" icon={<RobotOutlined />}>
                              Qwen 识别 {item.routingConfidence ? `${Math.round(item.routingConfidence * 100)}%` : ''}
                            </Tag>
                          )}
                          {item.status === 'inspecting' && <Tag color="processing">Qwen 识别中...</Tag>}
                          {item.status === 'ready' && <Tag color="blue">待确认入库</Tag>}
                          {item.status === 'committing' && <Tag color="processing">自动入库中...</Tag>}
                          {item.status === 'committed' && (
                            <Tag color="green" icon={<CheckCircleOutlined />}>已入库</Tag>
                          )}
                          {item.status === 'error' && <Tag color="red">失败</Tag>}
                        </Space>
                        {item.routingReason && (
                          <Text type="secondary" style={{ fontSize: 12 }}>
                            分流依据：{item.routingReason}
                          </Text>
                        )}
                        {item.status === 'ready' && (
                          <Text type="secondary" style={{ fontSize: 12 }}>
                            识别 {item.totalRows ?? 0} 行 · 映射 {item.mappedCount ?? 0} 个字段
                          </Text>
                        )}
                        {item.status === 'committed' && (
                          <Space direction="vertical" size={2}>
                            <Text type="secondary" style={{ fontSize: 12 }}>
                              共导入 {item.insertedRows ?? 0} 行 · 自动建档科室 {item.createdDepts ?? 0} 个 · 清洗别名 {item.cleanedAliases ?? 0} 条
                            </Text>
                            {item.committedSheets && item.committedSheets.length > 0 && (
                              <Space wrap size={4}>
                                {item.committedSheets.map((s) => (
                                  <Button
                                    key={s.batchCode}
                                    size="small"
                                    type="link"
                                    style={{ padding: 0, height: 'auto', fontSize: 12 }}
                                    icon={<ArrowRightOutlined />}
                                    onClick={() => navigate(s.targetRoute)}
                                  >
                                    {s.sheetName} → {s.targetLabel}（{s.insertedRows}行）
                                  </Button>
                                ))}
                              </Space>
                            )}
                          </Space>
                        )}
                        {item.status === 'error' && (
                          <Text type="danger" style={{ fontSize: 12 }}>
                            {item.errorMsg}
                          </Text>
                        )}
                      </Space>

                      <Space>
                        {item.status === 'ready' && (
                          <Button
                            type="primary"
                            size="small"
                            onClick={() => handleCommit(item)}
                          >
                            确认入库
                          </Button>
                        )}
                        {item.status === 'committed' && item.batchIds && item.batchIds.length > 0 && (
                          <Popconfirm
                            title="确认撤回并删除该文件已入库的数据？"
                            okText="删除"
                            cancelText="取消"
                            okButtonProps={{ danger: true }}
                            onConfirm={() => handleUndoCommitted(item)}
                          >
                            <Button size="small" danger icon={<DeleteOutlined />}>
                              撤回删除
                            </Button>
                          </Popconfirm>
                        )}
                        {item.status === 'committed' && item.targetRoute && (
                          <Button
                            size="small"
                            type="link"
                            icon={<ArrowRightOutlined />}
                            onClick={() => navigate(item.targetRoute!)}
                          >
                            前往查看
                          </Button>
                        )}
                      </Space>
                    </Space>
                  </Card>
                ))}
              </Space>
            )}
          </Card>
        </Col>
      </Row>
    </Space>
  );
};

export default QuickUploadPage;
