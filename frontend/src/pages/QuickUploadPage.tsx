import React, { useState } from 'react';
import {
  Button,
  Card,
  Col,
  Empty,
  message,
  Row,
  Select,
  Space,
  Tag,
  Typography,
  Upload,
} from 'antd';
import {
  CheckCircleOutlined,
  CloudUploadOutlined,
  DeleteOutlined,
  DownloadOutlined,
  FileExcelOutlined,
} from '@ant-design/icons';
import { api } from '../services/api';

const { Title, Text } = Typography;
const { Dragger } = Upload;

type ImportType = 'ops' | 'drg' | 'fee';

interface QueueItem {
  id: string;
  file: File;
  importType: ImportType;
  status: 'inspecting' | 'ready' | 'committing' | 'committed' | 'error';
  totalRows?: number;
  mappedCount?: number;
  autoMapping?: Record<string, string>;
  batchCode?: string;
  insertedRows?: number;
  cleanedAliases?: number;
  errorMsg?: string;
}

const TYPE_OPTIONS = [
  { label: '运营日报 (ops)', value: 'ops' },
  { label: 'DRG 结算明细 (drg)', value: 'drg' },
  { label: '病例费用明细 (fee)', value: 'fee' },
];

export const QuickUploadPage: React.FC = () => {
  const [importType, setImportType] = useState<ImportType>('ops');
  const [queue, setQueue] = useState<QueueItem[]>([]);

  const handleDownloadTemplate = async () => {
    try {
      const res = await api.get(`/api/v1/data-center/templates/${importType}`, { responseType: 'blob' });
      const url = window.URL.createObjectURL(new Blob([res.data]));
      const a = document.createElement('a');
      a.href = url;
      a.download = `hospital_insight_template_${importType}.xlsx`;
      a.click();
      window.URL.revokeObjectURL(url);
    } catch (e: any) {
      message.error(e?.response?.data?.detail || '模板下载失败');
    }
  };

  const handleFileDrop = async (file: File) => {
    const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    const newItem: QueueItem = {
      id,
      file,
      importType,
      status: 'inspecting',
    };
    setQueue((prev) => [newItem, ...prev]);

    try {
      const form = new FormData();
      form.append('import_type', importType);
      form.append('file', file);
      const res = await api.post('/api/v1/data-center/upload/inspect', form, {
        headers: { 'Content-Type': 'multipart/form-data' },
      });
      setQueue((prev) =>
        prev.map((item) =>
          item.id === id
            ? {
                ...item,
                status: 'ready',
                totalRows: res.data.total_rows,
                mappedCount: Object.keys(res.data.auto_mapping || {}).length,
                autoMapping: res.data.auto_mapping || {},
              }
            : item
        )
      );
      message.success(`${file.name} 解析完成`);
    } catch (e: any) {
      const err = e?.response?.data?.detail || '解析失败，请检查文件格式';
      setQueue((prev) =>
        prev.map((item) => (item.id === id ? { ...item, status: 'error', errorMsg: err } : item))
      );
      message.error(`${file.name}: ${err}`);
    }
    return false;
  };

  const handleCommit = async (item: QueueItem) => {
    setQueue((prev) => prev.map((q) => (q.id === item.id ? { ...q, status: 'committing' } : q)));
    try {
      const form = new FormData();
      form.append('import_type', item.importType);
      form.append('column_mapping_json', JSON.stringify(item.autoMapping || {}));
      form.append('file', item.file);
      const res = await api.post('/api/v1/data-center/upload/commit', form, {
        headers: { 'Content-Type': 'multipart/form-data' },
      });
      setQueue((prev) =>
        prev.map((q) =>
          q.id === item.id
            ? {
                ...q,
                status: 'committed',
                batchCode: res.data.batch_code,
                insertedRows: res.data.inserted_rows,
                cleanedAliases: res.data.cleaned_department_aliases,
              }
            : q
        )
      );
      message.success(`${item.file.name} 已入库（${res.data.inserted_rows ?? 0} 条）`);
    } catch (e: any) {
      const err = e?.response?.data?.detail || '入库失败';
      setQueue((prev) =>
        prev.map((q) => (q.id === item.id ? { ...q, status: 'error', errorMsg: err } : q))
      );
      message.error(err);
    }
  };

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Space style={{ justifyContent: 'space-between', width: '100%' }} wrap>
        <Space>
          <CloudUploadOutlined style={{ fontSize: 20, color: '#0a7e8c' }} />
          <Title level={4} style={{ margin: 0, color: '#0f2537' }}>
            数据导入工作台
          </Title>
        </Space>
        <Space>
          <Tag color="cyan">自动字段映射 · 科室别名清洗</Tag>
          <Tag color="blue">DEMO_ONLY（禁止上传患者 PII）</Tag>
        </Space>
      </Space>

      <Row gutter={[16, 16]} align="stretch">
        {/* Left: Huge Drag-and-Drop Zone */}
        <Col xs={24} lg={12}>
          <Card
            variant="borderless"
            title="1. 拖入待导入文件"
            extra={<Text type="secondary" style={{ fontSize: 12 }}>支持 .xlsx / .xls / .csv</Text>}
            style={{ height: '100%', boxShadow: '0 2px 10px rgba(15,37,55,0.05)' }}
          >
            <Dragger
              accept=".xlsx,.xls,.csv"
              multiple
              showUploadList={false}
              beforeUpload={handleFileDrop}
              style={{
                minHeight: 380,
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
                将文件直接拖到这里，或点击选择
              </p>
              <p style={{ fontSize: 13, color: '#6b8294', margin: 0 }}>
                支持同时拖入多个文件，松手即自动解析字段并生成预览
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
              <Space>
                <Text strong>导入类型：</Text>
                <Select
                  value={importType}
                  onChange={(v) => setImportType(v)}
                  style={{ width: 190 }}
                  options={TYPE_OPTIONS}
                />
              </Space>
              <Button icon={<DownloadOutlined />} onClick={handleDownloadTemplate}>
                下载标准模板
              </Button>
            </Space>
          </Card>
        </Col>

        {/* Right: Processed Queue */}
        <Col xs={24} lg={12}>
          <Card
            variant="borderless"
            title="2. 已解析/已导入文件（按处理顺序）"
            extra={
              <Button
                size="small"
                icon={<DeleteOutlined />}
                disabled={queue.length === 0}
                onClick={() => setQueue([])}
              >
                清空列表
              </Button>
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
                <Empty description="暂无已处理文件，请将文件拖入左侧区域" />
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
                      <Space direction="vertical" size={2}>
                        <Space>
                          <Text strong>{item.file.name}</Text>
                          <Tag>{item.importType}</Tag>
                          {item.status === 'inspecting' && <Tag color="processing">解析中...</Tag>}
                          {item.status === 'ready' && <Tag color="blue">待确认入库</Tag>}
                          {item.status === 'committing' && <Tag color="processing">入库中...</Tag>}
                          {item.status === 'committed' && (
                            <Tag color="green" icon={<CheckCircleOutlined />}>已入库</Tag>
                          )}
                          {item.status === 'error' && <Tag color="red">失败</Tag>}
                        </Space>
                        {item.status === 'ready' && (
                          <Text type="secondary" style={{ fontSize: 12 }}>
                            识别 {item.totalRows ?? 0} 行 · 自动映射 {item.mappedCount ?? 0} 个字段
                          </Text>
                        )}
                        {item.status === 'committed' && (
                          <Text type="secondary" style={{ fontSize: 12 }}>
                            批次 {item.batchCode} · 导入 {item.insertedRows ?? 0} 行 · 清洗别名 {item.cleanedAliases ?? 0} 条
                          </Text>
                        )}
                        {item.status === 'error' && (
                          <Text type="danger" style={{ fontSize: 12 }}>
                            {item.errorMsg}
                          </Text>
                        )}
                      </Space>

                      {item.status === 'ready' && (
                        <Button
                          type="primary"
                          size="small"
                          onClick={() => handleCommit(item)}
                        >
                          确认入库
                        </Button>
                      )}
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
