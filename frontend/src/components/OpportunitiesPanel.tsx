import React, { useEffect, useRef, useState } from 'react';
import {
  Alert,
  Card,
  Col,
  Descriptions,
  Drawer,
  Empty,
  List,
  Row,
  Space,
  Spin,
  Statistic,
  Table,
  Tabs,
  Tag,
  Typography,
} from 'antd';
import { api } from '../services/api';

const { Text } = Typography;

interface OpportunitiesPanelProps {
  month?: string;
  departmentId?: number;
  drgVersion?: string;
  drgCode?: string;
}

const renderDeptAttribution = (r: any) => {
  if (r.department_scope === 'unknown') {
    return <Tag color="default">unknown（归属不完整）</Tag>;
  }
  if (r.department_scope === 'multi_department') {
    const names = Array.isArray(r.department_names) ? r.department_names.join('、') : '';
    return (
      <Space size={4} wrap>
        <Tag color="blue">多科室</Tag>
        <Text style={{ fontSize: 12 }}>{names || '—'}</Text>
      </Space>
    );
  }
  return <span>{r.department_name || (r.department_names?.[0] ?? '—')}</span>;
};

export const OpportunitiesPanel: React.FC<OpportunitiesPanelProps> = ({
  month,
  departmentId,
  drgVersion,
  drgCode,
}) => {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [selectedA, setSelectedA] = useState<any>(null);
  const reqSeqRef = useRef(0);

  useEffect(() => {
    const seq = ++reqSeqRef.current;
    setLoading(true);
    setErrorMsg(null);

    api
      .get('/api/v1/drg-intel/opportunities/overview', {
        params: {
          month,
          department_id: departmentId,
          drg_version: drgVersion,
          drg_code: drgCode,
        },
      })
      .then((res) => {
        if (seq !== reqSeqRef.current) return;
        setData(res.data);
      })
      .catch((err) => {
        if (seq !== reqSeqRef.current) return;
        const status = err?.response?.status;
        const detail = err?.response?.data?.detail;
        setData(null);
        if (status === 403) {
          setErrorMsg(`权限不足（403）：${detail || '当前角色无权查看所选科室数据。'}`);
        } else if (status === 401) {
          setErrorMsg('登录已过期（401），请重新登录。');
        } else {
          setErrorMsg(`机会分析接口请求失败${status ? `（HTTP ${status}）` : ''}：${detail || err?.message || '请稍后重试'}`);
        }
      })
      .finally(() => {
        if (seq === reqSeqRef.current) {
          setLoading(false);
        }
      });
  }, [month, departmentId, drgVersion, drgCode]);

  const opps = data?.opportunities || {};
  const aMod = opps.comparable_cost_opportunity || { status: 'empty', items: [], partial_items: [], count: 0, partial_count: 0 };
  const bMod = opps.high_complexity_pressure || { status: 'empty', items: [], count: 0 };
  const c1Mod = opps.data_quality_blocker || { status: 'empty', items: [], count: 0 };
  const c2Mod = opps.insufficient_evaluation_sample || { status: 'empty', items: [], count: 0 };

  return (
    <Spin spinning={loading}>
      <Space direction="vertical" size={14} style={{ width: '100%' }}>
        {/* Top Policy Disclaimer */}
        <Alert
          type="warning"
          showIcon
          message={`DRG 经营改善机会识别（Task 04.2.5 · ${data?.policy || 'DEMO_ONLY'} · 只读分析）`}
          description="DEMO_ONLY：当前仅使用演示数据。本模块用于识别经营分析机会和数据问题，不构成临床判断、绩效评价或因果结论；不自动生成整改任务、不自动执行整改，所有分析结果必须经过人工核验。"
        />

        {/* Request Error State (never disguised as empty) */}
        {errorMsg && <Alert type="error" showIcon message="数据加载失败" description={errorMsg} />}

        {/* Top 4 Independent KPI Cards */}
        {!errorMsg && (
          <>
            <Row gutter={[12, 12]}>
              <Col xs={12} md={6}>
                <Card className="meditech-card" size="small">
                  <Statistic
                    title="A. 同层可比费用机会"
                    value={aMod.count ?? 0}
                    suffix={
                      <span style={{ fontSize: 12, color: '#6b8294' }}>
                        层{aMod.partial_count > 0 ? ` (+${aMod.partial_count}部分)` : ''}
                      </span>
                    }
                    valueStyle={{ color: '#0a7e8c' }}
                  />
                </Card>
              </Col>
              <Col xs={12} md={6}>
                <Card className="meditech-card" size="small">
                  <Statistic
                    title="B. 高复杂度结构承压"
                    value={bMod.count ?? 0}
                    suffix="组"
                    valueStyle={{ color: '#cf1322' }}
                  />
                </Card>
              </Col>
              <Col xs={12} md={6}>
                <Card className="meditech-card" size="small">
                  <Statistic
                    title="C1. 数据质量与结算阻断"
                    value={c1Mod.count ?? 0}
                    suffix="组"
                    valueStyle={{ color: '#d97706' }}
                  />
                </Card>
              </Col>
              <Col xs={12} md={6}>
                <Card className="meditech-card" size="small">
                  <Statistic
                    title="C2. 评价样本不足"
                    value={c2Mod.count ?? 0}
                    suffix="层"
                    valueStyle={{ color: '#64748b' }}
                  />
                </Card>
              </Col>
            </Row>

            <Tabs
              defaultActiveKey="class-a"
              items={[
                {
                  key: 'class-a',
                  label: `A. 同层可比费用机会 (${aMod.count ?? 0})`,
                  children: (
                    <Space direction="vertical" size={12} style={{ width: '100%' }}>
                      <Alert
                        type="info"
                        showIcon
                        message="A 类正式排行榜（严格按后端未舍入 Decimal 排序，仅纳入完整四维评分项；参考差额不等于可直接实现的节约目标）"
                      />
                      {aMod.items?.length > 0 ? (
                        <Table
                          rowKey="opportunity_id"
                          size="small"
                          pagination={{ pageSize: 10 }}
                          scroll={{ x: 960 }}
                          dataSource={aMod.items}
                          columns={[
                            { title: '排名', dataIndex: 'rank', width: 64, align: 'center', render: (v) => <Tag color="cyan">#{v}</Tag> },
                            {
                              title: 'DRG 组及名称',
                              render: (_, r: any) => (
                                <div>
                                  <strong>{r.drg_code}</strong> {r.drg_name}
                                  <div style={{ fontSize: 11, color: '#6b8294' }}>{r.comparison_stratum_key}</div>
                                </div>
                              ),
                            },
                            { title: '所属科室', render: (_, r: any) => renderDeptAttribution(r) },
                            { title: '可比样本量', dataIndex: 'valid_sample_size', align: 'right', width: 96, render: (v) => `${v} 例` },
                            {
                              title: '参考差额(元)',
                              dataIndex: 'reference_gap_amount',
                              align: 'right',
                              width: 120,
                              render: (v) => (v != null ? <span className="tabular-nums">{v}</span> : '—'),
                            },
                            {
                              title: '优先级评分',
                              dataIndex: 'priority_score',
                              align: 'right',
                              width: 100,
                              render: (v) => <strong className="tabular-nums" style={{ color: '#0a7e8c' }}>{v ?? '—'}</strong>,
                            },
                            {
                              title: '详情',
                              width: 80,
                              align: 'center',
                              render: (_, r: any) => (
                                <a onClick={() => setSelectedA(r)}>查看</a>
                              ),
                            },
                          ]}
                        />
                      ) : (
                        <Empty description="当前筛选范围内无完整评分的 A 类费用机会" />
                      )}

                      {aMod.partial_items?.length > 0 && (
                        <Card size="small" title={`部分维度不可计算项（${aMod.partial_items.length} 项 · 不补分、不归一化、不参与正式排名）`}>
                          <Table
                            rowKey="opportunity_id"
                            size="small"
                            pagination={false}
                            scroll={{ x: 860 }}
                            dataSource={aMod.partial_items}
                            columns={[
                              { title: 'DRG 组', render: (_, r: any) => `${r.drg_code} ${r.drg_name}` },
                              { title: '所属科室', render: (_, r: any) => renderDeptAttribution(r) },
                              { title: '状态', render: () => <Tag color="orange">不可完整计算</Tag> },
                              { title: '排除原因', dataIndex: 'ranking_exclusion_reason' },
                            ]}
                          />
                        </Card>
                      )}
                    </Space>
                  ),
                },
                {
                  key: 'class-b',
                  label: `B. 高复杂度结构承压 (${bMod.count ?? 0})`,
                  children: (
                    <Space direction="vertical" size={12} style={{ width: '100%' }}>
                      <Alert
                        type="info"
                        showIcon
                        message="15% 仅为 DEMO_ONLY 初始观察阈值；高复杂度比例与负结余为并列事实，不构成因果关系，不用于医生个人绩效评价。"
                      />
                      {bMod.items?.length > 0 ? (
                        <Table
                          rowKey={(r: any) => `${r.drg_version}|${r.drg_code}`}
                          size="small"
                          pagination={{ pageSize: 10 }}
                          scroll={{ x: 960 }}
                          dataSource={bMod.items}
                          columns={[
                            { title: 'DRG 组', render: (_, r: any) => <span><strong>{r.drg_code}</strong> {r.drg_name} <Tag>{r.drg_version}</Tag></span> },
                            { title: '科室归属', render: (_, r: any) => renderDeptAttribution(r) },
                            { title: '高复杂度病例数', dataIndex: 'high_complexity_case_count', align: 'right' },
                            { title: '已判定复杂度病例数', dataIndex: 'classified_case_count', align: 'right' },
                            { title: '高复杂度比例', dataIndex: 'high_complexity_ratio_pct', align: 'right', render: (v) => (v != null ? `${v}%` : '不可计算') },
                            { title: '已结算病例数', dataIndex: 'settled_case_count', align: 'right' },
                            {
                              title: '已结算结余(元)',
                              dataIndex: 'settled_balance',
                              align: 'right',
                              render: (v) => <span className="tabular-nums" style={{ color: '#cf1322' }}>{v ?? '—'}</span>,
                            },
                            { title: '分析状态', render: () => <Tag color="red">high_complexity_pressure</Tag> },
                          ]}
                        />
                      ) : (
                        <Empty description="当前筛选范围内无高复杂度结构承压病组" />
                      )}
                    </Space>
                  ),
                },
                {
                  key: 'class-c1',
                  label: `C1. 数据质量与结算阻断 (${c1Mod.count ?? 0})`,
                  children: (
                    <Space direction="vertical" size={12} style={{ width: '100%' }}>
                      <Alert
                        type="info"
                        showIcon
                        message="严格区分 CAT_OTHER（正式费用类别）与 category_id IS NULL（未映射费用）；C1 不参与评分排序，且不与 C2 样本不足合并计数。"
                      />
                      {c1Mod.items?.length > 0 ? (
                        <Table
                          rowKey={(r: any) => `${r.drg_version}|${r.drg_code}`}
                          size="small"
                          pagination={{ pageSize: 10 }}
                          scroll={{ x: 1060 }}
                          dataSource={c1Mod.items}
                          columns={[
                            { title: 'DRG 组', render: (_, r: any) => <span><strong>{r.drg_code}</strong> {r.drg_name}</span> },
                            { title: '科室归属', render: (_, r: any) => renderDeptAttribution(r) },
                            { title: '缺失必填字段', align: 'right', render: (_, r: any) => r.reason_counts?.missing_required_field ?? 0 },
                            { title: '非法枚举值', align: 'right', render: (_, r: any) => r.reason_counts?.invalid_enum_value ?? 0 },
                            { title: '不支持组合', align: 'right', render: (_, r: any) => r.reason_counts?.unsupported_combination ?? 0 },
                            { title: '拨付缺失', align: 'right', render: (_, r: any) => r.reason_counts?.missing_payable ?? 0 },
                            { title: '零拨付', align: 'right', render: (_, r: any) => r.reason_counts?.zero_payable ?? 0 },
                            { title: '未映射费用(行/例)', align: 'right', render: (_, r: any) => `${r.unmapped_expense_count ?? 0} / ${r.unmapped_expense_case_count ?? 0}` },
                            { title: '受影响病例(去重)', dataIndex: 'affected_case_count', align: 'right' },
                          ]}
                        />
                      ) : (
                        <Empty description="当前筛选范围内无 C1 数据质量阻断病组" />
                      )}
                    </Space>
                  ),
                },
                {
                  key: 'class-c2',
                  label: `C2. 评价样本不足 (${c2Mod.count ?? 0})`,
                  children: (
                    <Space direction="vertical" size={12} style={{ width: '100%' }}>
                      <Alert
                        type="info"
                        showIcon
                        message="评价样本不足仅表示当前可比样本量低于最低阈值（5 例）、无法形成稳定评价结论，不代表该 DRG 组经营表现异常。"
                      />
                      {c2Mod.items?.length > 0 ? (
                        <Table
                          rowKey="comparison_stratum_key"
                          size="small"
                          pagination={{ pageSize: 10 }}
                          scroll={{ x: 920 }}
                          dataSource={c2Mod.items}
                          columns={[
                            { title: 'DRG 组', render: (_, r: any) => <span><strong>{r.drg_code}</strong> {r.drg_name}</span> },
                            { title: '比较分层键', dataIndex: 'comparison_stratum_key' },
                            { title: '科室归属', render: (_, r: any) => renderDeptAttribution(r) },
                            { title: '当前有效样本量', dataIndex: 'valid_sample_size', align: 'right', render: (v) => `${v} 例` },
                            { title: '最低样本阈值', dataIndex: 'min_sample_threshold', align: 'right', render: (v) => `${v} 例` },
                            { title: '评价状态', dataIndex: 'conclusion_status', render: (v) => <Tag color="default">{v}</Tag> },
                          ]}
                        />
                      ) : (
                        <Empty description="当前筛选范围内无评价样本不足分层" />
                      )}
                    </Space>
                  ),
                },
              ]}
            />
          </>
        )}
      </Space>

      {/* Class A Read-Only Detail Drawer */}
      <Drawer
        title={`A 类机会详情 · ${selectedA?.drg_code || ''} ${selectedA?.drg_name || ''}`}
        open={!!selectedA}
        onClose={() => setSelectedA(null)}
        width={640}
      >
        {selectedA && (
          <Space direction="vertical" size={14} style={{ width: '100%' }}>
            <Alert
              type="warning"
              showIcon
              message="参考差额非节约目标声明"
              description={selectedA.reference_gap_semantics}
            />
            <Descriptions size="small" bordered column={2}>
              <Descriptions.Item label="比较分层键" span={2}>{selectedA.comparison_stratum_key}</Descriptions.Item>
              <Descriptions.Item label="优先级评分">{selectedA.priority_score}</Descriptions.Item>
              <Descriptions.Item label="参考差额(元)">{selectedA.reference_gap_amount}</Descriptions.Item>
              <Descriptions.Item label="正向集中度">
                {selectedA.positive_concentration_pct != null ? `${selectedA.positive_concentration_pct}%` : '不可计算'}
                {selectedA.primary_driver_category ? `（主导：${selectedA.primary_driver_category.category_name}）` : ''}
              </Descriptions.Item>
              <Descriptions.Item label="质量留档完整率">
                {selectedA.quality_completeness_rate != null ? `${selectedA.quality_completeness_rate}%` : '不可计算'}（{selectedA.quality_completeness_status}）
              </Descriptions.Item>
            </Descriptions>

            <Card size="small" title="四项评分明细与权重">
              <Descriptions size="small" column={1} bordered>
                {Object.entries(selectedA.score_breakdown || {}).map(([k, v]: [string, any]) => (
                  <Descriptions.Item key={k} label={`${k}（权重 ${v.weight}）`}>
                    状态：{v.status} | 封顶前：{v.uncapped_score ?? '—'} | 封顶后：<strong>{v.capped_score ?? '—'}</strong>
                  </Descriptions.Item>
                ))}
              </Descriptions>
            </Card>

            <Card size="small" title="证据与分析局限">
              <p><strong>证据摘要：</strong>{selectedA.evidence_summary}</p>
              <p><strong>分析局限：</strong>{selectedA.limitations}</p>
            </Card>

            <Card size="small" title="人工核验清单（只读）">
              <List
                size="small"
                dataSource={selectedA.manual_verification_checklist || []}
                renderItem={(item: string, idx: number) => <List.Item>{idx + 1}. {item}</List.Item>}
              />
            </Card>
          </Space>
        )}
      </Drawer>
    </Spin>
  );
};
