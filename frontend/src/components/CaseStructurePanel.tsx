import React, { useEffect, useMemo, useState } from 'react';
import { Alert, Card, Col, Row, Space, Spin, Statistic, Table, Tag, Typography } from 'antd';
import { EChartBox } from './EChartBox';
import { api } from '../services/api';
import { formatNum } from '../utils/format';

const { Text } = Typography;

interface CaseStructurePanelProps {
  month?: string;
  departmentId?: number;
  drgVersion?: string;
  drgCode?: string;
}

export const CaseStructurePanel: React.FC<CaseStructurePanelProps> = ({
  month,
  departmentId,
  drgVersion,
  drgCode,
}) => {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    setLoading(true);
    api
      .get('/api/v1/drg-intel/case-structure/overview', {
        params: {
          month,
          department_id: departmentId,
          drg_version: drgVersion,
          drg_code: drgCode,
        },
      })
      .then((res) => setData(res.data))
      .finally(() => setLoading(false));
  }, [month, departmentId, drgVersion, drgCode]);

  const ageBarOption = useMemo(() => {
    const items = data?.demographics?.age_distribution || [];
    return {
      tooltip: { trigger: 'axis' },
      grid: { left: 48, right: 20, top: 20, bottom: 32 },
      xAxis: { type: 'category', data: items.map((x: any) => x.label) },
      yAxis: { type: 'value', name: '病例数' },
      series: [
        {
          type: 'bar',
          barMaxWidth: 26,
          data: items.map((x: any) => ({
            value: x.count,
            itemStyle: { color: x.label === '缺失' ? '#d97706' : '#0a7e8c', borderRadius: [4, 4, 0, 0] },
          })),
        },
      ],
    };
  }, [data]);

  const surgeryPieOption = useMemo(() => {
    const items = data?.surgery_structure?.surgery_complexity_distribution || [];
    const colorMap: Record<string, string> = {
      无手术: '#64748b',
      常规手术: '#0a7e8c',
      复杂手术: '#cf1322',
      缺失: '#d97706',
    };
    return {
      tooltip: { trigger: 'item', formatter: '{b}: {c} 例 ({d}%)' },
      legend: { bottom: 0, icon: 'circle' },
      series: [
        {
          type: 'pie',
          radius: ['44%', '70%'],
          center: ['50%', '43%'],
          data: items
            .filter((x: any) => x.count > 0)
            .map((x: any) => ({
              name: x.label,
              value: x.count,
              itemStyle: { color: colorMap[x.label] || '#94a3b8' },
            })),
        },
      ],
    };
  }, [data]);

  const compBarOption = useMemo(() => {
    const items = data?.complication_structure?.distribution || [];
    return {
      tooltip: { trigger: 'axis' },
      grid: { left: 78, right: 24, top: 16, bottom: 28 },
      xAxis: { type: 'value', name: '病例数' },
      yAxis: { type: 'category', data: items.map((x: any) => x.label) },
      series: [
        {
          type: 'bar',
          barMaxWidth: 20,
          data: items.map((x: any) => ({
            value: x.count,
            itemStyle: {
              color:
                x.label === '严重并发症'
                  ? '#cf1322'
                  : x.label === '缺失'
                  ? '#d97706'
                  : x.label === '一般并发症'
                  ? '#3b82f6'
                  : '#0a7e8c',
              borderRadius: [0, 4, 4, 0],
            },
          })),
        },
      ],
    };
  }, [data]);

  const otherDiagsOption = useMemo(() => {
    const items = data?.other_diags_structure?.distribution || [];
    const colorMap: Record<string, string> = {
      has_other_diags: '#0a7e8c',
      confirmed_none: '#10b981',
      unrecorded_unconfirmed: '#d97706',
    };
    return {
      tooltip: { trigger: 'item', formatter: '{b}: {c} 例 ({d}%)' },
      legend: { bottom: 0, icon: 'circle' },
      series: [
        {
          type: 'pie',
          radius: ['44%', '70%'],
          center: ['50%', '43%'],
          data: items.map((x: any) => ({
            name: x.label,
            value: x.count,
            itemStyle: { color: colorMap[x.key] || '#94a3b8' },
          })),
        },
      ],
    };
  }, [data]);

  const losBarOption = useMemo(() => {
    const items = data?.los_distribution?.distribution || [];
    return {
      tooltip: { trigger: 'axis' },
      grid: { left: 48, right: 20, top: 20, bottom: 32 },
      xAxis: { type: 'category', data: items.map((x: any) => x.label) },
      yAxis: { type: 'value', name: '病例数' },
      series: [
        {
          type: 'bar',
          barMaxWidth: 26,
          data: items.map((x: any) => ({
            value: x.count,
            itemStyle: { color: x.label === '缺失' ? '#d97706' : '#3b82f6', borderRadius: [4, 4, 0, 0] },
          })),
        },
      ],
    };
  }, [data]);

  const surgApp = data?.surgery_structure?.surgery_code_applicability || {};
  const genderList = data?.demographics?.gender_distribution || [];
  const insList = data?.demographics?.insurance_distribution || [];

  return (
    <Spin spinning={loading}>
      <Space direction="vertical" size={14} style={{ width: '100%' }}>
        <Alert
          type="warning"
          showIcon
          message={`病例结构全景（Task 04.2.1 · ${data?.grouping_scheme || 'CHS-DRG 2.0'} · ${data?.policy_status || 'DEMO_ONLY'}）`}
          description={data?.policy_disclaimer || '当前仅展示病例结构客观分布，未执行复杂程度特征分层或临床风险调整。'}
        />

        {/* Top Summary KPIs */}
        <Row gutter={[12, 12]}>
          <Col xs={12} md={6}>
            <Card className="meditech-card" size="small">
              <Statistic title="筛选范围内病例数" value={data?.total_cases ?? 0} suffix="例" />
              <div style={{ fontSize: 11, color: '#6b8294', marginTop: 4 }}>
                {genderList.map((g: any) => `${g.label} ${g.count}`).join(' · ')}
              </div>
            </Card>
          </Col>
          <Col xs={12} md={6}>
            <Card className="meditech-card" size="small">
              <Statistic
                title="手术 / 非手术病组病例"
                value={data?.surgery_structure?.surgical_group_cases ?? 0}
                suffix={<span style={{ fontSize: 12, color: '#6b8294' }}>/ {data?.surgery_structure?.non_surgical_group_cases ?? 0} 例</span>}
              />
              <div style={{ fontSize: 11, color: '#6b8294', marginTop: 4 }}>
                手术编码完整率：{surgApp.surgical_code_completeness_pct != null ? `${formatNum(surgApp.surgical_code_completeness_pct, 2)}%` : '不适用'}（非手术组不适用）
              </div>
            </Card>
          </Col>
          <Col xs={12} md={6}>
            <Card className="meditech-card" size="small">
              <Statistic
                title="有其他诊断记录病例"
                value={data?.other_diags_structure?.has_other_diags ?? 0}
                suffix="例"
              />
              <div style={{ fontSize: 11, color: '#6b8294', marginTop: 4 }}>
                无记录/无法确认 {data?.other_diags_structure?.unrecorded_unconfirmed ?? 0} 例 · 明确无 {data?.other_diags_structure?.confirmed_none ?? 0} 例
              </div>
            </Card>
          </Col>
          <Col xs={12} md={6}>
            <Card className="meditech-card" size="small">
              <div style={{ fontSize: 12, color: '#6b8294', marginBottom: 6 }}>医保支付类型构成</div>
              <Space wrap size={4}>
                {insList.map((x: any) => (
                  <Tag key={x.label} color={x.label === '缺失' ? 'orange' : 'blue'} style={{ margin: 0 }}>
                    {x.label} {x.count}
                  </Tag>
                ))}
              </Space>
            </Card>
          </Col>
        </Row>

        {/* Row 1 Charts: Demographics Age + Surgery Complexity */}
        <Row gutter={[14, 14]}>
          <Col xs={24} lg={12}>
            <Card className="meditech-card" size="small" title="人口学结构：年龄分布（含缺失独立展示）">
              <EChartBox option={ageBarOption} height={220} />
              <Text type="secondary" style={{ fontSize: 11 }}>{data?.demographics?.notice}</Text>
            </Card>
          </Col>
          <Col xs={24} lg={12}>
            <Card className="meditech-card" size="small" title="手术结构：手术复杂程度分布">
              <EChartBox option={surgeryPieOption} height={220} />
              <Text type="secondary" style={{ fontSize: 11 }}>
                手术病组编码已填 {surgApp.surgical_code_present ?? 0} 例、缺失 {surgApp.surgical_code_missing ?? 0} 例；非手术病组 {surgApp.non_surgical_not_applicable ?? 0} 例标记“不适用”。
              </Text>
            </Card>
          </Col>
        </Row>

        {/* Row 2 Charts: Complication + Other Diags 3-State + LOS */}
        <Row gutter={[14, 14]}>
          <Col xs={24} lg={8}>
            <Card className="meditech-card" size="small" title="并发症等级分布（缺失独立展示）">
              <EChartBox option={compBarOption} height={210} />
              <Text type="secondary" style={{ fontSize: 11 }}>{data?.complication_structure?.notice}</Text>
            </Card>
          </Col>
          <Col xs={24} lg={8}>
            <Card className="meditech-card" size="small" title="其他诊断记录三态分布">
              <EChartBox option={otherDiagsOption} height={210} />
              <Text type="secondary" style={{ fontSize: 11 }}>{data?.other_diags_structure?.notice}</Text>
            </Card>
          </Col>
          <Col xs={24} lg={8}>
            <Card className="meditech-card" size="small" title="住院日分布（过程指标，不作风险判定）">
              <EChartBox option={losBarOption} height={210} />
              <Text type="secondary" style={{ fontSize: 11 }}>{data?.los_distribution?.notice}</Text>
            </Card>
          </Col>
        </Row>

        {/* Field Completeness Panel */}
        <Card className="meditech-card" size="small" title="病例结构字段完整性总览（区分缺失值与不适用）">
          <Table
            rowKey="field"
            size="small"
            pagination={false}
            dataSource={data?.field_completeness || []}
            columns={[
              { title: '字段名称', dataIndex: 'label', width: 190 },
              { title: '有效/有记录', dataIndex: 'non_null', align: 'right', width: 100 },
              {
                title: '缺失/未确认',
                dataIndex: 'missing',
                align: 'right',
                width: 100,
                render: (v: number) => <Tag color={v > 0 ? 'orange' : 'green'}>{v}</Tag>,
              },
              {
                title: '完整率 / 记录率',
                dataIndex: 'completeness_pct',
                align: 'right',
                width: 120,
                render: (v: number | null) => (v != null ? `${formatNum(v, 2)}%` : '不适用'),
              },
              { title: '口径与使用说明', dataIndex: 'note' },
            ]}
          />
        </Card>

        {/* Main Diagnosis vs DRG Table */}
        <Card className="meditech-card" size="small" title="主要诊断与 DRG 病组对照表">
          <Alert
            type="info"
            showIcon
            style={{ marginBottom: 10 }}
            message={data?.main_diagnosis_structure?.binding_notice}
          />
          <Table
            rowKey={(r: any) => `${r.drg_version}-${r.drg_code}-${r.main_diag_code}`}
            size="small"
            pagination={{ pageSize: 8 }}
            dataSource={data?.main_diagnosis_structure?.items || []}
            columns={[
              { title: '主诊断编码', dataIndex: 'main_diag_code', width: 110 },
              { title: '主诊断名称', dataIndex: 'main_diag_name', width: 180 },
              { title: '绑定 DRG 编码', dataIndex: 'drg_code', width: 120, render: (v: string) => <Tag color="cyan">{v}</Tag> },
              { title: 'DRG 版本', dataIndex: 'drg_version', width: 120 },
              { title: '病例数', dataIndex: 'case_count', align: 'right', width: 84 },
              {
                title: '占比',
                dataIndex: 'ratio_pct',
                align: 'right',
                width: 84,
                render: (v: number | null) => (v != null ? `${formatNum(v, 2)}%` : '—'),
              },
            ]}
          />
        </Card>
      </Space>
    </Spin>
  );
};
