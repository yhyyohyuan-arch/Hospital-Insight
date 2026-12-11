import React, { useEffect, useState } from 'react';
import { Alert, Button, Card, Col, Row, Select, Space, Spin, Statistic, Table, Tabs, Tag, Typography } from 'antd';
import { BranchesOutlined, DownloadOutlined } from '@ant-design/icons';
import { useSearchParams } from 'react-router-dom';
import { api } from '../services/api';
import { exportToCsv } from '../utils/exportCsv';

const { Title, Text } = Typography;

export const ClinicalPathwayPage: React.FC = () => {
  const [searchParams] = useSearchParams();
  const [loading, setLoading] = useState(true);
  const [deptId, setDeptId] = useState<number | undefined>(undefined);
  const [depts, setDepts] = useState<Array<{ id: number; name: string }>>([]);
  const [data, setData] = useState<any>(null);

  useEffect(() => {
    api.get('/api/v1/system/departments').then((r) => setDepts(r.data || [])).catch(() => {});
  }, []);

  useEffect(() => {
    const deptParam = searchParams.get('dept');
    if (deptParam && depts.length > 0) {
      const matched = depts.find((d) => d.name === deptParam || d.name.includes(deptParam));
      if (matched && matched.id !== deptId) setDeptId(matched.id);
    }
  }, [searchParams, depts]);

  useEffect(() => {
    setLoading(true);
    api
      .get('/api/v1/drg/clinical-pathway/variance', { params: deptId ? { department_id: deptId } : {} })
      .then((r) => setData(r.data))
      .finally(() => setLoading(false));
  }, [deptId]);

  const summary = data?.summary || {};

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Row justify="space-between" align="middle" gutter={[12, 12]}>
        <Col>
          <Space>
            <BranchesOutlined style={{ fontSize: 20, color: '#0a7e8c' }} />
            <Title level={4} style={{ margin: 0, color: '#0f2537' }}>
              临床路径变异与控费监控
            </Title>
          </Space>
          <div>
            <Text type="secondary">
              基于本院已导入 DRG 病例实时测算同病组住院日与费用中位基准，自动识别超时/超费路径变异病例
            </Text>
          </div>
        </Col>
        <Col>
          <Space wrap>
            <Select
              allowClear
              placeholder="按科室筛选（默认全院）"
              style={{ width: 200 }}
              value={deptId}
              onChange={setDeptId}
              options={depts.map((d) => ({ value: d.id, label: d.name }))}
            />
            <Button
              icon={<DownloadOutlined />}
              disabled={!data?.variance_cases?.length}
              onClick={() =>
                exportToCsv(
                  '临床路径变异病例清单.csv',
                  [
                    { key: 'case_no', label: '病案号' },
                    { key: 'department_name', label: '科室' },
                    { key: 'drg_code', label: 'DRG组代码' },
                    { key: 'drg_name', label: 'DRG组名称' },
                    { key: 'physician_name', label: '住院医师' },
                    { key: 'los_days', label: '实际住院日' },
                    { key: 'group_median_los', label: '病组中位住院日' },
                    { key: 'total_cost', label: '总费用(元)' },
                    { key: 'group_median_cost', label: '病组中位费用(元)' },
                    { key: 'profit_loss', label: 'DRG盈亏(元)' },
                    { key: 'variance_reason', label: '变异原因' },
                  ],
                  data?.variance_cases || []
                )
              }
            >
              导出变异病例 CSV
            </Button>
          </Space>
        </Col>
      </Row>

      <Alert
        type="info"
        showIcon
        message="统计口径说明"
        description="对病例数 ≥ 3 的 DRG 病组自动计算组内中位住院日与中位费用；超过 1.5 倍中位住院日（且至少超出 3 天）标记为住院日变异，超过 1.3 倍中位费用标记为费用变异，供临床路径质控复核。"
      />

      {loading ? (
        <Spin style={{ display: 'block', margin: '60px auto' }} />
      ) : (
        <>
          <Row gutter={[16, 16]}>
            <Col xs={12} md={6}>
              <Card bordered={false}>
                <Statistic title="纳入监测病例数" value={summary.total_cases || 0} suffix="例" />
              </Card>
            </Col>
            <Col xs={12} md={6}>
              <Card bordered={false}>
                <Statistic title="监测 DRG 病组数" value={summary.monitored_groups || 0} suffix="组" />
              </Card>
            </Col>
            <Col xs={12} md={6}>
              <Card bordered={false}>
                <Statistic
                  title="路径规范达标率"
                  value={summary.compliant_rate_pct || 0}
                  precision={1}
                  suffix="%"
                  valueStyle={{ color: (summary.compliant_rate_pct || 0) >= 80 ? '#15803d' : '#d97706' }}
                />
              </Card>
            </Col>
            <Col xs={12} md={6}>
              <Card bordered={false}>
                <Statistic
                  title="超标变异病例数"
                  value={summary.variance_cases || 0}
                  suffix={`例（日超 ${summary.los_variance_cases || 0} / 费超 ${summary.cost_variance_cases || 0}）`}
                  valueStyle={{ color: '#cf1322', fontSize: 20 }}
                />
              </Card>
            </Col>
          </Row>

          <Card bordered={false}>
            <Tabs
              items={[
                {
                  key: 'groups',
                  label: `病组路径基准与达标率 (${(data?.group_benchmarks || []).length})`,
                  children: (
                    <Table
                      size="small"
                      rowKey="drg_code"
                      dataSource={data?.group_benchmarks || []}
                      pagination={{ pageSize: 12 }}
                      scroll={{ x: 860 }}
                      columns={[
                        { title: 'DRG 编码', dataIndex: 'drg_code', width: 110 },
                        { title: 'DRG 组名称', dataIndex: 'drg_name' },
                        { title: '病例数', dataIndex: 'case_count', width: 80 },
                        { title: '中位/均住院日(天)', width: 140, render: (_: any, r: any) => `${r.median_los} / ${r.avg_los}` },
                        { title: '中位费用(元)', dataIndex: 'median_cost', width: 120, render: (v) => `¥${Number(v).toLocaleString()}` },
                        { title: '变异例数', dataIndex: 'variance_count', width: 90, render: (v) => <Tag color={v > 0 ? 'orange' : 'green'}>{v}</Tag> },
                        {
                          title: '路径达标率',
                          dataIndex: 'compliant_rate_pct',
                          width: 110,
                          render: (v) => <Tag color={v >= 85 ? 'green' : v >= 70 ? 'gold' : 'red'}>{v}%</Tag>,
                        },
                      ]}
                    />
                  ),
                },
                {
                  key: 'cases',
                  label: `路径变异病例明细 (${(data?.variance_cases || []).length})`,
                  children: (
                    <Table
                      size="small"
                      rowKey="case_no"
                      dataSource={data?.variance_cases || []}
                      pagination={{ pageSize: 12 }}
                      scroll={{ x: 980 }}
                      columns={[
                        { title: '病案号', dataIndex: 'case_no', width: 120 },
                        { title: '科室', dataIndex: 'department_name', width: 110 },
                        { title: 'DRG 组', render: (_: any, r: any) => `${r.drg_code} ${r.drg_name}`, width: 220 },
                        { title: '住院日(基准)', width: 110, render: (_: any, r: any) => `${r.los_days}天 (${r.group_median_los})` },
                        { title: '总费用(基准)', width: 150, render: (_: any, r: any) => `¥${Number(r.total_cost).toLocaleString()} (¥${Number(r.group_median_cost).toLocaleString()})` },
                        {
                          title: 'DRG 盈亏',
                          dataIndex: 'profit_loss',
                          width: 110,
                          render: (v) => <Text type={v < 0 ? 'danger' : 'success'}>{v >= 0 ? `+${v}` : v}</Text>,
                        },
                        { title: '变异原因', dataIndex: 'variance_reason' },
                      ]}
                    />
                  ),
                },
              ]}
            />
          </Card>
        </>
      )}
    </Space>
  );
};

export default ClinicalPathwayPage;
