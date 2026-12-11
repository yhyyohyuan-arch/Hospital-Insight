import React, { useEffect, useMemo, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Col,
  Descriptions,
  Drawer,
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
import { DownloadOutlined } from '@ant-design/icons';
import { useSearchParams } from 'react-router-dom';
import { EChartBox } from '../components/EChartBox';
import { useAuth } from '../context/AuthContext';
import { api } from '../services/api';
import { formatMoney, formatNum, negativeStyle } from '../utils/format';
import { exportToCsv } from '../utils/exportCsv';

const { Title, Text } = Typography;

export const DrgPage: React.FC = () => {
  const { user, moneyUnit } = useAuth();
  const [searchParams] = useSearchParams();
  const [departments, setDepartments] = useState<any[]>([]);
  const [departmentId, setDepartmentId] = useState<number | undefined>(
    user?.role === 'dept_director' && user.department_id ? user.department_id : undefined
  );
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);

  const [groupCompare, setGroupCompare] = useState<any>(null);
  const [caseDetail, setCaseDetail] = useState<any>(null);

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
      .get('/api/v1/drg/overview', { params: { department_id: departmentId } })
      .then((res) => setData(res.data))
      .finally(() => setLoading(false));
  }, [departmentId]);

  const openGroupCompare = (drgCode: string) => {
    api
      .get(`/api/v1/drg/groups/${drgCode}/compare`, { params: { department_id: departmentId } })
      .then((res) => setGroupCompare(res.data));
  };

  const openCaseDetail = (caseNo: string) => {
    api.get(`/api/v1/drg/cases/${caseNo}`).then((res) => setCaseDetail(res.data));
  };

  const quadrantOption = useMemo(() => {
    const items = data?.quadrant_departments || [];
    return {
      tooltip: {
        trigger: 'item',
        formatter: (p: any) => {
          const d = p.data.raw;
          return `<b>${d.department_name}</b><br/>CMI: ${d.cmi.toFixed(2)}<br/>结余比: ${d.surplus_ratio.toFixed(2)}%<br/>病例数: ${d.case_count}<br/>盈亏: ${d.profit_loss.toFixed(2)}元`;
        },
      },
      grid: { left: 58, right: 28, top: 36, bottom: 48 },
      xAxis: { type: 'value', name: 'CMI（病例组合指数）', nameLocation: 'middle', nameGap: 28 },
      yAxis: { type: 'value', name: '结余比(%)' },
      series: [
        {
          type: 'scatter',
          symbolSize: (val: any) => Math.max(16, Math.min(44, val[2] * 1.6)),
          data: items.map((d: any) => ({
            value: [d.cmi, d.surplus_ratio, d.case_count],
            raw: d,
            itemStyle: { color: d.surplus_ratio < 0 ? '#cf1322' : '#0d7377' },
          })),
          label: {
            show: true,
            position: 'top',
            formatter: (p: any) => p.data.raw.department_name,
          },
          markLine: {
            silent: true,
            lineStyle: { type: 'dashed', color: '#8c8c8c' },
            data: [{ yAxis: 0 }, { xAxis: data?.summary?.cmi || 1.0 }],
          },
        },
      ],
    };
  }, [data]);

  const groupBarOption = useMemo(() => {
    const groups = (data?.group_profit_ranking || []).slice(0, 12);
    return {
      tooltip: { trigger: 'axis' },
      grid: { left: 86, right: 28, top: 20, bottom: 46 },
      xAxis: { type: 'value', name: '盈亏(元)', nameLocation: 'middle', nameGap: 26 },
      yAxis: { type: 'category', data: groups.map((g: any) => `${g.drg_code}`) },
      series: [
        {
          name: '病组盈亏',
          type: 'bar',
          data: groups.map((g: any) => ({
            value: g.profit_loss,
            itemStyle: { color: g.profit_loss < 0 ? '#cf1322' : '#0d7377' },
          })),
        },
      ],
    };
  }, [data]);

  const physicianOption = useMemo(() => {
    const items = data?.physician_scatter || [];
    return {
      tooltip: {
        trigger: 'item',
        formatter: (p: any) => {
          const d = p.data.raw;
          return `<b>${d.physician_name}</b>（${d.department_name}）<br/>病例数: ${d.case_count}<br/>结余比: ${d.surplus_ratio.toFixed(2)}%<br/>盈亏: ${d.profit_loss.toFixed(2)}元`;
        },
      },
      xAxis: { type: 'value', name: '病例数' },
      yAxis: { type: 'value', name: '结余比(%)' },
      series: [
        {
          type: 'scatter',
          symbolSize: 16,
          data: items.map((d: any) => ({
            value: [d.case_count, d.surplus_ratio],
            raw: d,
            itemStyle: { color: d.surplus_ratio < 0 ? '#cf1322' : '#14919b' },
          })),
          markLine: { silent: true, data: [{ yAxis: 0 }] },
        },
      ],
    };
  }, [data]);

  const s = data?.summary || {};

  return (
    <Spin spinning={loading}>
      <Space direction="vertical" size="middle" style={{ width: '100%' }}>
        <Card size="small">
          <Row justify="space-between" align="middle" gutter={[12, 12]}>
            <Col>
              <Title level={4} style={{ margin: 0, color: '#0b2e33' }}>
                DRG 精细化运营分析（六步法与完整病案号追溯）
              </Title>
              <Text type="secondary" style={{ fontSize: 12 }}>
                单病例与病组次均金额默认以“元”显示，汇总总额随顶部单位切换（当前：{moneyUnit === 'wan' ? '万元' : '元'}），负数一律红色标注
              </Text>
            </Col>
            <Col>
              <Select
                style={{ minWidth: 180 }}
                placeholder="全部住院/DRG科室（9科）"
                allowClear={user?.role !== 'dept_director'}
                disabled={user?.role === 'dept_director'}
                value={departmentId}
                onChange={setDepartmentId}
                options={departments.map((d) => ({ label: d.name, value: d.id }))}
              />
            </Col>
          </Row>
        </Card>

        <Row gutter={[12, 12]}>
          <Col xs={12} md={4}>
            <Card size="small">
              <Statistic title="DRG 结算病例数" value={s.total_cases || 0} suffix="例" />
            </Card>
          </Col>
          <Col xs={12} md={4}>
            <Card size="small">
              <Statistic title="CMI 均值" value={formatNum(s.cmi, 2)} />
            </Card>
          </Col>
          <Col xs={12} md={4}>
            <Card size="small">
              <Statistic title={`DRG 可拨付(${moneyUnit === 'wan' ? '万元' : '元'})`} value={formatMoney(s.total_payable, moneyUnit, false)} />
            </Card>
          </Col>
          <Col xs={12} md={4}>
            <Card size="small">
              <Statistic title={`实际总费用(${moneyUnit === 'wan' ? '万元' : '元'})`} value={formatMoney(s.total_cost, moneyUnit, false)} />
            </Card>
          </Col>
          <Col xs={12} md={4}>
            <Card size="small">
              <Statistic
                title={`DRG 总盈亏(${moneyUnit === 'wan' ? '万元' : '元'})`}
                value={formatMoney(s.total_profit_loss, moneyUnit, false)}
                valueStyle={negativeStyle(s.total_profit_loss)}
              />
            </Card>
          </Col>
          <Col xs={12} md={4}>
            <Card size="small">
              <Statistic
                title="综合结余比"
                value={s.surplus_ratio != null ? `${formatNum(s.surplus_ratio, 2)}%` : '-'}
                valueStyle={negativeStyle(s.surplus_ratio)}
              />
            </Card>
          </Col>
        </Row>

        <Alert type="info" showIcon message={`AI 归因与整改建议模块状态：${data?.ai_reserved_notice || '【预留：待接入 AI 与 TraceLens 质量验证后启用】'}`} />

        <Card size="small">
          <Tabs
            items={[
              {
                key: 'quadrant',
                label: '① 四象限与病组盈亏',
                children: (
                  <Row gutter={[16, 16]}>
                    <Col xs={24} lg={12}>
                      <Card title="科室四象限定位（CMI × 结余比）" size="small">
                        <EChartBox option={quadrantOption} height={340} />
                      </Card>
                    </Col>
                    <Col xs={24} lg={12}>
                      <Card title="DRG 病组盈亏排行（红色为亏损病组）" size="small">
                        <EChartBox option={groupBarOption} height={340} />
                      </Card>
                    </Col>
                  </Row>
                ),
              },
              {
                key: 'groups',
                label: '② 病组盈亏与多病例横向对比',
                children: (
                  <Table
                    rowKey="drg_code"
                    size="small"
                    scroll={{ x: 1100 }}
                    dataSource={data?.group_profit_ranking || []}
                    expandable={{
                      expandedRowRender: (r: any) => (
                        <div>
                          <Text strong>完整病案号追溯清单（共 {r.case_nos.length} 例，其中亏损 {r.loss_case_nos.length} 例）：</Text>
                          <div style={{ marginTop: 8 }}>
                            {r.case_nos.map((cn: string) => (
                              <Tag
                                key={cn}
                                color={r.loss_case_nos.includes(cn) ? 'red' : 'cyan'}
                                style={{ cursor: 'pointer', marginBottom: 4 }}
                                onClick={() => openCaseDetail(cn)}
                              >
                                {cn}
                              </Tag>
                            ))}
                          </div>
                        </div>
                      ),
                    }}
                    columns={[
                      { title: 'DRG代码', dataIndex: 'drg_code', width: 90, render: (v) => <strong>{v}</strong> },
                      { title: '病组名称', dataIndex: 'drg_name', width: 220 },
                      { title: '执行科室', dataIndex: 'departments', render: (arr: string[]) => arr.join('、') },
                      { title: '病例数', dataIndex: 'case_count', align: 'right' },
                      { title: '次均费用(元)', dataIndex: 'avg_cost', align: 'right', render: (v) => formatNum(v, 2) },
                      { title: '次均拨付(元)', dataIndex: 'avg_payable', align: 'right', render: (v) => formatNum(v, 2) },
                      {
                        title: '病组总盈亏(元)',
                        dataIndex: 'profit_loss',
                        align: 'right',
                        render: (v) => <span style={negativeStyle(v)}>{formatNum(v, 2)}</span>,
                      },
                      {
                        title: '结余比(%)',
                        dataIndex: 'surplus_ratio',
                        align: 'right',
                        render: (v) => <span style={negativeStyle(v)}>{formatNum(v, 2)}%</span>,
                      },
                      {
                        title: '操作',
                        render: (_, r: any) => (
                          <Button type="link" size="small" onClick={() => openGroupCompare(r.drg_code)}>
                            多病例费用对比
                          </Button>
                        ),
                      },
                    ]}
                  />
                ),
              },
              {
                key: 'monthly',
                label: '③ 月度环比对比（最后两月）',
                children: data?.last_two_months_comparison ? (
                  <Space direction="vertical" style={{ width: '100%' }}>
                    {data.last_two_months_comparison.consecutive_deterioration_warning && (
                      <Alert type="error" showIcon message="连续 2 个月结余比环比恶化预警！请重点核查亏损病组与耗材/药品费用结构。" />
                    )}
                    <Table
                      rowKey="metric"
                      size="small"
                      pagination={false}
                      dataSource={data.last_two_months_comparison.items}
                      columns={[
                        { title: '对比指标', dataIndex: 'metric' },
                        { title: `上月 (${data.last_two_months_comparison.prev_month})`, dataIndex: 'prev', align: 'right', render: (v, r: any) => `${formatNum(v, 2)} ${r.unit}` },
                        { title: `本月 (${data.last_two_months_comparison.curr_month})`, dataIndex: 'curr', align: 'right', render: (v, r: any) => `${formatNum(v, 2)} ${r.unit}` },
                        {
                          title: '环比变化量',
                          dataIndex: 'diff',
                          align: 'right',
                          render: (v, r: any) => <span style={negativeStyle(v)}>{formatNum(v, 2)} {r.unit}</span>,
                        },
                      ]}
                    />
                  </Space>
                ) : (
                  <Alert type="warning" message="数据月份不足 2 个月，暂无法生成月度环比对比。" />
                ),
              },
              {
                key: 'physician',
                label: '④ 医师散点与费用结构对标',
                children: (
                  <Row gutter={[16, 16]}>
                    <Col xs={24} lg={10}>
                      <Card title="医师散点图（例数与结余比）" size="small">
                        <EChartBox option={physicianOption} height={320} />
                      </Card>
                    </Col>
                    <Col xs={24} lg={14}>
                      <Card title="科室费用结构对比全院均值（超标红字标出）" size="small">
                        <Table
                          rowKey="department_id"
                          size="small"
                          pagination={false}
                          scroll={{ x: 640 }}
                          dataSource={data?.cost_structure_benchmark || []}
                          columns={[
                            { title: '科室', dataIndex: 'department_name' },
                            { title: '医疗收入占比', dataIndex: 'medical_rev_ratio', align: 'right', render: (v) => `${formatNum(v, 2)}%` },
                            {
                              title: '检查占比',
                              dataIndex: 'exam_ratio',
                              align: 'right',
                              render: (v, r: any) => (
                                <span style={r.exam_exceeded ? { color: '#cf1322', fontWeight: 600 } : undefined}>
                                  {formatNum(v, 2)}%{r.exam_exceeded ? ' ↑' : ''}
                                </span>
                              ),
                            },
                            {
                              title: '药占比',
                              dataIndex: 'drug_ratio',
                              align: 'right',
                              render: (v, r: any) => (
                                <span style={r.drug_exceeded ? { color: '#cf1322', fontWeight: 600 } : undefined}>
                                  {formatNum(v, 2)}%{r.drug_exceeded ? ' ↑' : ''}
                                </span>
                              ),
                            },
                            {
                              title: '耗材占比',
                              dataIndex: 'consumable_ratio',
                              align: 'right',
                              render: (v, r: any) => (
                                <span style={r.consumable_exceeded ? { color: '#cf1322', fontWeight: 600 } : undefined}>
                                  {formatNum(v, 2)}%{r.consumable_exceeded ? ' ↑' : ''}
                                </span>
                              ),
                            },
                            {
                              title: '异常病案数',
                              dataIndex: 'abnormal_case_nos',
                              align: 'right',
                              render: (arr: string[]) => <Tag color={arr.length > 0 ? 'red' : 'green'}>{arr.length} 例</Tag>,
                            },
                          ]}
                        />
                      </Card>
                    </Col>
                  </Row>
                ),
              },
              {
                key: 'cases',
                label: '⑤ 全量病案明细追溯',
                children: (
                  <Space direction="vertical" style={{ width: '100%' }}>
                    <Row justify="end">
                      <Button
                        size="small"
                        icon={<DownloadOutlined />}
                        disabled={!data?.cases?.length}
                        onClick={() =>
                          exportToCsv(
                            'DRG病案结算明细.csv',
                            [
                              { key: 'case_no', label: '病案号' },
                              { key: 'department_name', label: '科室' },
                              { key: 'physician_name', label: '住院医师' },
                              { key: 'drg_code', label: 'DRG组代码' },
                              { key: 'main_diag_name', label: '主要诊断' },
                              { key: 'los_days', label: '住院日' },
                              { key: 'total_cost', label: '总费用(元)' },
                              { key: 'drg_payable', label: 'DRG拨付(元)' },
                              { key: 'profit_loss', label: '个人盈亏(元)' },
                              { key: 'surplus_ratio', label: '结余比(%)' },
                            ],
                            data?.cases || []
                          )
                        }
                      >
                        导出明细 CSV
                      </Button>
                    </Row>
                    <Table
                    rowKey="case_no"
                    size="small"
                    scroll={{ x: 1100 }}
                    pagination={{ pageSize: 12 }}
                    dataSource={data?.cases || []}
                    columns={[
                      {
                        title: '病案号',
                        dataIndex: 'case_no',
                        render: (v) => (
                          <Button type="link" size="small" onClick={() => openCaseDetail(v)}>
                            {v}
                          </Button>
                        ),
                      },
                      { title: '科室', dataIndex: 'department_name' },
                      { title: '住院医师', dataIndex: 'physician_name' },
                      { title: 'DRG组', dataIndex: 'drg_code' },
                      { title: '主要诊断', dataIndex: 'main_diag_name' },
                      { title: '住院日', dataIndex: 'los_days', align: 'right' },
                      { title: '总费用(元)', dataIndex: 'total_cost', align: 'right', render: (v) => formatNum(v, 2) },
                      { title: 'DRG拨付(元)', dataIndex: 'drg_payable', align: 'right', render: (v) => formatNum(v, 2) },
                      {
                        title: '个人盈亏(元)',
                        dataIndex: 'profit_loss',
                        align: 'right',
                        render: (v) => <span style={negativeStyle(v)}>{formatNum(v, 2)}</span>,
                      },
                      {
                        title: '结余比(%)',
                        dataIndex: 'surplus_ratio',
                        align: 'right',
                        render: (v) => <span style={negativeStyle(v)}>{formatNum(v, 2)}%</span>,
                      },
                    ]}
                  />
                  </Space>
                ),
              },
            ]}
          />
        </Card>
      </Space>

      {/* Multi-case Horizontal Comparison Drawer */}
      <Drawer
        title={`同病组多病例横向对比 · ${groupCompare?.drg_code || ''} ${groupCompare?.drg_name || ''}`}
        open={!!groupCompare}
        onClose={() => setGroupCompare(null)}
        width={820}
      >
        {groupCompare && (
          <Space direction="vertical" size="middle" style={{ width: '100%' }}>
            <Alert type="info" message={`共纳入 ${groupCompare.case_count} 例同病组病例。以下自动识别出高频“共同费用项目（覆盖率≥70%）”与病例间差异较大的“离散费用项目”。`} />
            <Card title="高频共同费用科目" size="small">
              <Table
                rowKey={(r: any) => `${r.standard_category}-${r.sub_category}`}
                size="small"
                pagination={false}
                dataSource={groupCompare.common_items}
                columns={[
                  { title: '标准大类', dataIndex: 'standard_category' },
                  { title: '细分科目', dataIndex: 'sub_category' },
                  { title: '病例覆盖率', dataIndex: 'coverage_pct', align: 'right', render: (v) => `${formatNum(v, 2)}%` },
                  { title: '均值(元)', dataIndex: 'mean_amount', align: 'right', render: (v) => formatNum(v, 2) },
                  { title: '区间(元)', render: (_, r: any) => `${formatNum(r.min_amount, 2)} ~ ${formatNum(r.max_amount, 2)}` },
                ]}
              />
            </Card>
            <Card title="离散度偏高费用科目（极差大/变异系数高）" size="small">
              <Table
                rowKey={(r: any) => `${r.standard_category}-${r.sub_category}`}
                size="small"
                pagination={false}
                dataSource={groupCompare.discrete_items}
                columns={[
                  { title: '标准大类', dataIndex: 'standard_category' },
                  { title: '细分科目', dataIndex: 'sub_category' },
                  { title: '极差(元)', dataIndex: 'spread', align: 'right', render: (v) => <span style={{ color: '#cf1322', fontWeight: 600 }}>{formatNum(v, 2)}</span> },
                  { title: '变异系数CV', dataIndex: 'cv_pct', align: 'right', render: (v) => `${formatNum(v, 2)}%` },
                  {
                    title: '涉及病案号',
                    dataIndex: 'case_nos',
                    render: (arr: string[]) => arr.slice(0, 6).join(', ') + (arr.length > 6 ? ` 等${arr.length}例` : ''),
                  },
                ]}
              />
            </Card>
          </Space>
        )}
      </Drawer>

      {/* Single Case Fee Breakdown Drawer */}
      <Drawer
        title={`单病例费用拆解与追溯 · ${caseDetail?.case?.case_no || ''}`}
        open={!!caseDetail}
        onClose={() => setCaseDetail(null)}
        width={820}
      >
        {caseDetail && (
          <Space direction="vertical" size="middle" style={{ width: '100%' }}>
            <Descriptions bordered size="small" column={3}>
              <Descriptions.Item label="科室">{caseDetail.case.department_name}</Descriptions.Item>
              <Descriptions.Item label="住院医师">{caseDetail.case.physician_name}</Descriptions.Item>
              <Descriptions.Item label="DRG组">{caseDetail.case.drg_code}</Descriptions.Item>
              <Descriptions.Item label="主诊断" span={2}>{caseDetail.case.main_diag_code} {caseDetail.case.main_diag_name}</Descriptions.Item>
              <Descriptions.Item label="住院天数">{caseDetail.case.los_days} 天</Descriptions.Item>
              <Descriptions.Item label="总费用">{formatNum(caseDetail.case.total_cost, 2)} 元</Descriptions.Item>
              <Descriptions.Item label="DRG可拨付">{formatNum(caseDetail.case.drg_payable, 2)} 元</Descriptions.Item>
              <Descriptions.Item label="个人盈亏">
                <span style={negativeStyle(caseDetail.case.profit_loss)}>
                  {formatNum(caseDetail.case.profit_loss, 2)} 元 ({formatNum(caseDetail.case.surplus_ratio, 2)}%)
                </span>
              </Descriptions.Item>
              <Descriptions.Item label="原始/清洗住院次数">
                {caseDetail.case.admission_count_raw} / {caseDetail.case.admission_count_cleaned}
              </Descriptions.Item>
              <Descriptions.Item label="首页/编码质控" span={2}>
                {caseDetail.case.homepage_issue || caseDetail.case.coding_issue || '未见异常标记'}
              </Descriptions.Item>
            </Descriptions>

            <Card title="费用细分结构（药品/检查/中医/手术耗材）" size="small">
              <Table
                rowKey="sub_category"
                size="small"
                pagination={false}
                dataSource={caseDetail.sub_category_breakdown}
                columns={[
                  { title: '标准费用分类 / 细分项', dataIndex: 'sub_category' },
                  { title: '金额(元)', dataIndex: 'amount', align: 'right', render: (v) => formatNum(v, 2) },
                  { title: '占比(%)', dataIndex: 'ratio_pct', align: 'right', render: (v) => `${formatNum(v, 2)}%` },
                ]}
              />
            </Card>

            <Card title="住院病人费用明细清单" size="small">
              <Table
                rowKey="id"
                size="small"
                pagination={{ pageSize: 10 }}
                dataSource={caseDetail.fee_items}
                columns={[
                  { title: '开单日期', dataIndex: 'order_date', width: 105 },
                  { title: '财务科目', dataIndex: 'financial_subject', width: 100 },
                  { title: '项目名称', dataIndex: 'item_name' },
                  { title: '单价(元)', dataIndex: 'unit_price', align: 'right', render: (v) => formatNum(v, 2) },
                  { title: '数量', dataIndex: 'quantity', align: 'right', render: (v) => formatNum(v, 2) },
                  { title: '金额(元)', dataIndex: 'amount', align: 'right', render: (v) => formatNum(v, 2) },
                  {
                    title: '标识',
                    render: (_, r: any) => (
                      <Space size={4}>
                        {r.is_tcm_item && <Tag color="green">中医</Tag>}
                        {r.is_antibiotic && <Tag color="orange">抗菌药</Tag>}
                      </Space>
                    ),
                  },
                ]}
              />
            </Card>
          </Space>
        )}
      </Drawer>
    </Spin>
  );
};
