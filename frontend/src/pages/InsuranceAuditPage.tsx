import React, { useEffect, useState } from 'react';
import { AuditOutlined, DownloadOutlined } from '@ant-design/icons';
import {
  Alert,
  Button,
  Card,
  Col,
  Descriptions,
  Drawer,
  List,
  Row,
  Select,
  Space,
  Spin,
  Statistic,
  Switch,
  Table,
  Tag,
  Typography,
} from 'antd';
import { useSearchParams } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { api } from '../services/api';
import { formatNum, negativeStyle } from '../utils/format';
import { exportToCsv } from '../utils/exportCsv';

const { Title, Text } = Typography;

export const InsuranceAuditPage: React.FC = () => {
  const { user } = useAuth();
  const [searchParams] = useSearchParams();
  const [departments, setDepartments] = useState<any[]>([]);
  const [departmentId, setDepartmentId] = useState<number | undefined>(
    user?.role === 'dept_director' && user.department_id ? user.department_id : undefined
  );
  const [onlyFlagged, setOnlyFlagged] = useState(false);
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [selectedReport, setSelectedReport] = useState<any>(null);

  useEffect(() => {
    api.get('/api/v1/system/departments').then((res) =>
      setDepartments(res.data.filter((d: any) => d.has_drg))
    );
  }, []);

  useEffect(() => {
    if (user?.role === 'dept_director') return;
    const deptParam = searchParams.get('dept');
    if (deptParam && departments.length > 0) {
      const matched = departments.find((d) => d.name === deptParam || d.name.includes(deptParam));
      if (matched && matched.id !== departmentId) setDepartmentId(matched.id);
    }
  }, [searchParams, departments, user?.role]);

  useEffect(() => {
    setLoading(true);
    api
      .get('/api/v1/insurance-audit/cases', {
        params: { department_id: departmentId, only_flagged: onlyFlagged },
      })
      .then((res) => setData(res.data))
      .finally(() => setLoading(false));
  }, [departmentId, onlyFlagged]);

  const openAuditReport = (caseNo: string) => {
    api.get(`/api/v1/insurance-audit/cases/${caseNo}`).then((res) => setSelectedReport(res.data));
  };

  const verdictColor = (v: string) => {
    if (v === '明确异常') return 'red';
    if (v === '疑似风险') return 'orange';
    return 'default';
  };

  return (
    <Spin spinning={loading}>
      <Space direction="vertical" size="middle" style={{ width: '100%' }}>
        <Card size="small">
          <Row justify="space-between" align="middle" gutter={[12, 12]}>
            <Col>
              <Title level={4} style={{ margin: 0, color: '#0b2e33' }}>
                <AuditOutlined /> 医保五合理单病历合规核查
              </Title>
              <Text type="secondary" style={{ fontSize: 12 }}>
                合理检查 · 合理用药 · 合理治疗 · 合理收费 · 合理住院（严格区分：明确异常 / 疑似风险 / 无法判断）
              </Text>
            </Col>
            <Col>
              <Space wrap>
                <Space size={6}>
                  <Text style={{ fontSize: 13 }}>仅看异常/风险病例</Text>
                  <Switch checked={onlyFlagged} onChange={setOnlyFlagged} />
                </Space>
                <Select
                  style={{ minWidth: 180 }}
                  placeholder="全部住院科室"
                  allowClear={user?.role !== 'dept_director'}
                  disabled={user?.role === 'dept_director'}
                  value={departmentId}
                  onChange={setDepartmentId}
                  options={departments.map((d) => ({ label: d.name, value: d.id }))}
                />
              </Space>
            </Col>
          </Row>
        </Card>

        <Alert
          type="warning"
          showIcon
          message="合规红线声明：系统严禁将“疑似风险”等同于“医保违规”；缺少医嘱与病程记录的临床适应证判定已强制标示为“无法判断（缺少医嘱/病程数据）”，不输出任何猜测结论或自动建议。"
        />

        <Row gutter={[12, 12]}>
          <Col xs={8}>
            <Card size="small">
              <Statistic title="已核查病例总数" value={data?.total_audited || 0} suffix="例" />
            </Card>
          </Col>
          <Col xs={8}>
            <Card size="small">
              <Statistic
                title="含明确异常病例"
                value={data?.explicit_anomaly_cases || 0}
                suffix="例"
                valueStyle={{ color: '#cf1322' }}
              />
            </Card>
          </Col>
          <Col xs={8}>
            <Card size="small">
              <Statistic
                title="含疑似风险病例"
                value={data?.suspected_risk_cases || 0}
                suffix="例"
                valueStyle={{ color: '#fa8c16' }}
              />
            </Card>
          </Col>
        </Row>

        <Card
          title="病例核查清单（点击病案号查看五合理逐项证据）"
          size="small"
          extra={
            <Button
              size="small"
              icon={<DownloadOutlined />}
              disabled={!data?.cases?.length}
              onClick={() =>
                exportToCsv(
                  '医保五合理核查清单.csv',
                  [
                    { key: 'case_no', label: '病案号' },
                    { key: 'department_name', label: '科室' },
                    { key: 'physician_name', label: '住院医师' },
                    { key: 'drg_code', label: 'DRG组代码' },
                    { key: 'drg_name', label: 'DRG组名称' },
                    { key: 'los_days', label: '住院天数' },
                    { key: 'total_cost', label: '总费用(元)' },
                    { key: 'profit_loss', label: 'DRG盈亏(元)' },
                    { key: 'overall_level', label: '综合风险评级' },
                    { key: 'explicit_anomaly_count', label: '明确异常项数' },
                    { key: 'suspected_risk_count', label: '疑似风险项数' },
                  ],
                  data?.cases || []
                )
              }
            >
              导出 CSV
            </Button>
          }
        >
          <Table
            rowKey="case_no"
            size="small"
            scroll={{ x: 1020 }}
            pagination={{ pageSize: 12 }}
            dataSource={data?.cases || []}
            columns={[
              {
                title: '病案号',
                dataIndex: 'case_no',
                render: (v) => (
                  <Button type="link" size="small" onClick={() => openAuditReport(v)}>
                    {v}
                  </Button>
                ),
              },
              { title: '科室', dataIndex: 'department_name' },
              { title: '住院医师', dataIndex: 'physician_name' },
              { title: 'DRG组', dataIndex: 'drg_code' },
              { title: '住院日', dataIndex: 'los_days', align: 'right' },
              { title: '总费用(元)', dataIndex: 'total_cost', align: 'right', render: (v) => formatNum(v, 2) },
              {
                title: '盈亏(元)',
                dataIndex: 'profit_loss',
                align: 'right',
                render: (v) => <span style={negativeStyle(v)}>{formatNum(v, 2)}</span>,
              },
              {
                title: '明确异常',
                dataIndex: 'explicit_anomaly_count',
                align: 'center',
                render: (v) => <Tag color={v > 0 ? 'red' : 'default'}>{v} 项</Tag>,
              },
              {
                title: '疑似风险',
                dataIndex: 'suspected_risk_count',
                align: 'center',
                render: (v) => <Tag color={v > 0 ? 'orange' : 'default'}>{v} 项</Tag>,
              },
              {
                title: '核查状态',
                dataIndex: 'overall_level',
                render: (v: string) => (
                  <Tag color={v.includes('明确异常') ? 'red' : v.includes('疑似') ? 'orange' : 'cyan'}>
                    {v}
                  </Tag>
                ),
              },
              {
                title: '操作',
                render: (_, r: any) => (
                  <Button type="primary" ghost size="small" onClick={() => openAuditReport(r.case_no)}>
                    五合理报告
                  </Button>
                ),
              },
            ]}
          />
        </Card>
      </Space>

      <Drawer
        title={`单病历医保五合理核查报告 · ${selectedReport?.case_no || ''}`}
        open={!!selectedReport}
        onClose={() => setSelectedReport(null)}
        width={760}
      >
        {selectedReport && (
          <Space direction="vertical" size="middle" style={{ width: '100%' }}>
            <Alert type="warning" showIcon message={selectedReport.compliance_boundary_notice} />
            <Descriptions bordered size="small" column={3}>
              <Descriptions.Item label="病案号">{selectedReport.case_no}</Descriptions.Item>
              <Descriptions.Item label="科室">{selectedReport.department_name}</Descriptions.Item>
              <Descriptions.Item label="DRG组">{selectedReport.drg_code}</Descriptions.Item>
              <Descriptions.Item label="主诊断" span={2}>{selectedReport.main_diag_name}</Descriptions.Item>
              <Descriptions.Item label="住院天数">{selectedReport.los_days} 天</Descriptions.Item>
              <Descriptions.Item label="总费用">{formatNum(selectedReport.total_cost, 2)} 元</Descriptions.Item>
              <Descriptions.Item label="盈亏">
                <span style={negativeStyle(selectedReport.profit_loss)}>
                  {formatNum(selectedReport.profit_loss, 2)} 元
                </span>
              </Descriptions.Item>
              <Descriptions.Item label="风险等级">
                <Tag color={selectedReport.explicit_anomaly_count > 0 ? 'red' : 'orange'}>
                  {selectedReport.overall_level}
                </Tag>
              </Descriptions.Item>
            </Descriptions>

            <List
              bordered
              dataSource={selectedReport.dimensions}
              renderItem={(d: any) => (
                <List.Item>
                  <Space direction="vertical" size={4} style={{ width: '100%' }}>
                    <Space>
                      <strong style={{ fontSize: 15 }}>{d.dimension}</strong>
                      <Tag color={verdictColor(d.verdict)}>{d.verdict}</Tag>
                      <Text type="secondary">涉及金额：{formatNum(d.involved_amount, 2)} 元</Text>
                    </Space>
                    <div><strong>客观核查发现：</strong>{d.finding}</div>
                    <div><Text type="secondary">规则依据：</Text>{d.rule_reference}</div>
                    <div><Text type="secondary">证据出处：</Text>{d.evidence_provenance}</div>
                    <div><Text type="secondary">人工核实指引：</Text>{d.manual_verify_required}</div>
                  </Space>
                </List.Item>
              )}
            />

            <Alert type="info" message={`AI 整改建议与 TraceLens 验证：${selectedReport.ai_reserved_notice}`} />
          </Space>
        )}
      </Drawer>
    </Spin>
  );
};
