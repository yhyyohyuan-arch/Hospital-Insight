import React, { useEffect, useMemo, useState } from 'react';
import { MedicineBoxOutlined } from '@ant-design/icons';
import {
  Alert,
  Card,
  Col,
  Descriptions,
  Progress,
  Row,
  Select,
  Space,
  Spin,
  Statistic,
  Table,
  Tabs,
  Tag,
  Typography,
} from 'antd';
import { EChartBox } from '../components/EChartBox';
import { useAuth } from '../context/AuthContext';
import { api } from '../services/api';
import { formatMoney, formatNum, negativeStyle } from '../utils/format';

const { Title, Text } = Typography;

export const TcmPage: React.FC = () => {
  const { user, moneyUnit } = useAuth();
  const [departments, setDepartments] = useState<any[]>([]);
  const [departmentId, setDepartmentId] = useState<number | undefined>(
    user?.role === 'dept_director' && user.department_id ? user.department_id : undefined
  );
  const [tcmData, setTcmData] = useState<any>(null);
  const [drg30Data, setDrg30Data] = useState<any>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    api.get('/api/v1/system/departments').then((res) =>
      setDepartments(res.data.filter((d: any) => d.has_drg))
    );
  }, []);

  useEffect(() => {
    setLoading(true);
    Promise.all([
      api.get('/api/v1/tcm/overview', { params: { department_id: departmentId } }),
      api.get('/api/v1/tcm/drg30-simulation', { params: { department_id: departmentId } }),
    ])
      .then(([r1, r2]) => {
        setTcmData(r1.data);
        setDrg30Data(r2.data);
      })
      .finally(() => setLoading(false));
  }, [departmentId]);

  const deptTcmChart = useMemo(() => {
    const list = tcmData?.department_tcm || [];
    return {
      tooltip: { trigger: 'axis' },
      grid: { left: 56, right: 24, top: 24, bottom: 48 },
      xAxis: { type: 'category', data: list.map((d: any) => d.department_name) },
      yAxis: { type: 'value', name: '中医费用占比(%)' },
      series: [
        {
          name: '中医费用占比',
          type: 'bar',
          barMaxWidth: 28,
          itemStyle: { color: '#0d7377' },
          data: list.map((d: any) => d.tcm_ratio_pct),
          markLine: {
            silent: true,
            lineStyle: { color: '#fa8c16', type: 'dashed' },
            data: [{ yAxis: tcmData?.policy_target_checker?.target_pct || 40, name: '政策参考线' }],
          },
        },
      ],
    };
  }, [tcmData]);

  const ts = tcmData?.summary || {};
  const checker = tcmData?.policy_target_checker;
  const s30 = drg30Data?.summary || {};

  return (
    <Spin spinning={loading}>
      <Space direction="vertical" size="middle" style={{ width: '100%' }}>
        <Card size="small">
          <Row justify="space-between" align="middle" gutter={[12, 12]}>
            <Col>
              <Title level={4} style={{ margin: 0, color: '#0b2e33' }}>
                <MedicineBoxOutlined /> 中医特色运营与 DRG 3.0 版本管理
              </Title>
              <Text type="secondary" style={{ fontSize: 12 }}>
                中药饮片 / 中成药 / 中医适宜技术客观统计 · 政策目标口径核查 · CHS-DRG 2.0→3.0 模拟对照
              </Text>
            </Col>
            <Col>
              <Select
                style={{ minWidth: 180 }}
                placeholder="全部住院科室"
                allowClear={user?.role !== 'dept_director'}
                disabled={user?.role === 'dept_director'}
                value={departmentId}
                onChange={setDepartmentId}
                options={departments.map((d) => ({ label: d.name, value: d.id }))}
              />
            </Col>
          </Row>
        </Card>

        <Card size="small">
          <Tabs
            items={[
              {
                key: 'tcm',
                label: '中医特色运营与 40% 政策目标核查',
                children: (
                  <Space direction="vertical" size="middle" style={{ width: '100%' }}>
                    <Row gutter={[12, 12]}>
                      <Col xs={12} md={6}>
                        <Card size="small">
                          <Statistic title={`中药饮片(${moneyUnit === 'wan' ? '万元' : '元'})`} value={formatMoney(ts.herb_amount, moneyUnit, false)} />
                        </Card>
                      </Col>
                      <Col xs={12} md={6}>
                        <Card size="small">
                          <Statistic title={`中成药(${moneyUnit === 'wan' ? '万元' : '元'})`} value={formatMoney(ts.patent_amount, moneyUnit, false)} />
                        </Card>
                      </Col>
                      <Col xs={12} md={6}>
                        <Card size="small">
                          <Statistic title={`中医适宜技术(${moneyUnit === 'wan' ? '万元' : '元'})`} value={formatMoney(ts.tech_amount, moneyUnit, false)} />
                        </Card>
                      </Col>
                      <Col xs={12} md={6}>
                        <Card size="small">
                          <Statistic title="中医治疗病例覆盖率" value={`${formatNum(ts.tcm_coverage_pct, 2)}%`} />
                        </Card>
                      </Col>
                    </Row>

                    {checker && (
                      <Card title="中医特色政策目标核查器（严格按口径展示分子/分母与差距）" size="small">
                        <Row gutter={[16, 16]} align="middle">
                          <Col xs={24} md={8} style={{ textAlign: 'center' }}>
                            <Progress
                              type="dashboard"
                              percent={Math.min(100, Number(checker.actual_pct || 0))}
                              strokeColor={checker.is_met ? '#0d7377' : '#fa8c16'}
                              format={() => `${formatNum(checker.actual_pct, 2)}%`}
                            />
                            <div>
                              <Tag color={checker.is_met ? 'success' : 'warning'}>
                                目标值 {formatNum(checker.target_pct, 2)}% · 差距{' '}
                                <span style={negativeStyle(checker.gap_pct)}>{formatNum(checker.gap_pct, 2)}%</span>
                              </Tag>
                            </div>
                          </Col>
                          <Col xs={24} md={16}>
                            <Descriptions column={1} bordered size="small">
                              <Descriptions.Item label="分子口径">{checker.numerator_definition}</Descriptions.Item>
                              <Descriptions.Item label="分母口径">{checker.denominator_definition}</Descriptions.Item>
                              <Descriptions.Item label="统计范围">{checker.scope}</Descriptions.Item>
                              <Descriptions.Item label="合规红线">{checker.compliance_notice}</Descriptions.Item>
                            </Descriptions>
                          </Col>
                        </Row>
                      </Card>
                    )}

                    <Card title="各科室中医费用占比对比（虚线为政策目标线）" size="small">
                      <EChartBox option={deptTcmChart} height={280} />
                    </Card>

                    <Card title="中医优势病种政策目录核查（含完整病案号追溯）" size="small">
                      <Table
                        rowKey="drg_code"
                        size="small"
                        scroll={{ x: 960 }}
                        pagination={false}
                        dataSource={tcmData?.advantage_disease_check || []}
                        columns={[
                          { title: 'DRG代码', dataIndex: 'drg_code', width: 90 },
                          { title: '中医优势病种名称', dataIndex: 'disease_name' },
                          { title: '政策版本与生效日', render: (_, r: any) => `${r.policy_version} (${r.effective_date})` },
                          { title: '匹配病例数', dataIndex: 'matched_case_count', align: 'right' },
                          { title: '实际中医占比', dataIndex: 'actual_tcm_ratio_pct', align: 'right', render: (v) => (v != null ? `${formatNum(v, 2)}%` : '暂无病例') },
                          { title: '目标值', dataIndex: 'target_pct', align: 'right', render: (v) => `${formatNum(v, 2)}%` },
                          {
                            title: '差距',
                            dataIndex: 'gap_pct',
                            align: 'right',
                            render: (v) => (v != null ? <span style={negativeStyle(v)}>{formatNum(v, 2)}%</span> : '—'),
                          },
                          {
                            title: '病案号追溯',
                            dataIndex: 'case_nos',
                            render: (arr: string[]) => (arr.length > 0 ? arr.slice(0, 4).join(', ') + (arr.length > 4 ? ` 等${arr.length}例` : '') : '无'),
                          },
                        ]}
                      />
                    </Card>
                  </Space>
                ),
              },
              {
                key: 'drg30',
                label: 'DRG 3.0 版本对照与前瞻模拟（2027-01-01）',
                children: (
                  <Space direction="vertical" size="middle" style={{ width: '100%' }}>
                    <Alert type="info" showIcon message={drg30Data?.methodology_notice} />
                    <Row gutter={[12, 12]}>
                      <Col xs={12} md={6}>
                        <Card size="small">
                          <Statistic title="可可靠模拟病例" value={s30.simulated_cases || 0} suffix={`/ ${s30.total_cases || 0} 例`} />
                        </Card>
                      </Col>
                      <Col xs={12} md={6}>
                        <Card size="small">
                          <Statistic title="无法可靠模拟病例" value={s30.unsimulatable_cases || 0} suffix="例" valueStyle={{ color: '#fa8c16' }} />
                        </Card>
                      </Col>
                      <Col xs={12} md={6}>
                        <Card size="small">
                          <Statistic
                            title="2.0 实际总盈亏(元)"
                            value={formatNum(s30.v2_total_profit_loss, 2)}
                            valueStyle={negativeStyle(s30.v2_total_profit_loss)}
                          />
                        </Card>
                      </Col>
                      <Col xs={12} md={6}>
                        <Card size="small">
                          <Statistic
                            title="3.0 预估盈亏变化(元)"
                            value={formatNum(s30.estimated_delta, 2)}
                            valueStyle={negativeStyle(s30.estimated_delta)}
                          />
                        </Card>
                      </Col>
                    </Row>

                    <Card title="CHS-DRG 2.0 → 3.0 病组模拟对照表" size="small">
                      <Table
                        rowKey="old_drg_code"
                        size="small"
                        scroll={{ x: 1050 }}
                        pagination={false}
                        dataSource={drg30Data?.simulation_rows || []}
                        columns={[
                          { title: '2.0 病组', render: (_, r: any) => `${r.old_drg_code} ${r.old_drg_name}` },
                          { title: '3.0 映射病组', render: (_, r: any) => `${r.new_drg_code} ${r.new_drg_name}` },
                          { title: '权重变化系数', dataIndex: 'weight_change_ratio', align: 'right', render: (v) => formatNum(v, 2) },
                          { title: '模拟例数', dataIndex: 'simulated_case_count', align: 'right' },
                          {
                            title: '2.0 盈亏(元)',
                            dataIndex: 'v2_profit_loss',
                            align: 'right',
                            render: (v) => <span style={negativeStyle(v)}>{formatNum(v, 2)}</span>,
                          },
                          {
                            title: '3.0 预估盈亏(元)',
                            dataIndex: 'v3_estimated_profit_loss',
                            align: 'right',
                            render: (v) => <span style={negativeStyle(v)}>{formatNum(v, 2)}</span>,
                          },
                          {
                            title: '预估变化量(元)',
                            dataIndex: 'profit_loss_delta',
                            align: 'right',
                            render: (v) => <span style={negativeStyle(v)}>{formatNum(v, 2)}</span>,
                          },
                          { title: '政策变化说明', dataIndex: 'rule_note', width: 220 },
                        ]}
                      />
                    </Card>

                    {drg30Data?.unsimulatable_list?.length > 0 && (
                      <Card title="无法可靠模拟病例清单（透明标注，不做盲目推断）" size="small">
                        <Table
                          rowKey="case_no"
                          size="small"
                          pagination={{ pageSize: 8 }}
                          dataSource={drg30Data.unsimulatable_list}
                          columns={[
                            { title: '病案号', dataIndex: 'case_no', width: 150 },
                            { title: '原 DRG 编码', dataIndex: 'drg_code', width: 120 },
                            { title: '无法模拟原因', dataIndex: 'reason' },
                          ]}
                        />
                      </Card>
                    )}
                  </Space>
                ),
              },
            ]}
          />
        </Card>
      </Space>
    </Spin>
  );
};
