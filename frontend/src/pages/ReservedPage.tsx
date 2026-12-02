import React, { useEffect, useState } from 'react';
import { ApiOutlined } from '@ant-design/icons';
import { Alert, Button, Card, Descriptions, List, Space, Tag, Typography } from 'antd';
import { useNavigate } from 'react-router-dom';
import { api } from '../services/api';

const { Title, Text } = Typography;

interface ReservedPageProps {
  moduleKey: 'department' | 'pathway' | 'reports';
}

export const ReservedPage: React.FC<ReservedPageProps> = ({ moduleKey }) => {
  const [spec, setSpec] = useState<any>(null);
  const navigate = useNavigate();

  useEffect(() => {
    api.get('/api/v1/system/integrations/reserved').then((r) => setSpec(r.data));
  }, []);

  const configMap = {
    department: {
      title: '科室经营分析专页（预留接口）',
      desc: '独立科室经营分析专页已在导航与后端架构中预留。当前阶段您可直接在“全院经营驾驶舱”与“DRG 运营分析”顶部按科室筛选，并自动支持科主任行级科室隔离。',
      actionLabel: '前往全院经营驾驶舱按科室查看',
      actionPath: '/',
      detail: spec?.department_analytics_standalone,
    },
    pathway: {
      title: '临床路径管理与执行评价（预留接口）',
      desc: '临床路径库、节点管理、费用标准关联与合理变异评价已在后端模块预留标准接口契约（backend/app/modules/clinical_pathway/interface.py）。',
      actionLabel: '前往 DRG 多病例费用对比',
      actionPath: '/drg',
      detail: spec?.clinical_pathway,
    },
    reports: {
      title: '报告中心 · HTML / Excel / PPT / ZIP（预留接口）',
      desc: '多格式报告生成引擎已在后端抽象标准接口（backend/app/modules/reporting/report_interface.py），当前阶段专注数据可信与客观分析，后续阶段接入一键导出与钉钉推送。',
      actionLabel: '前往数据中心管理数据源',
      actionPath: '/data-center',
      detail: spec?.report_center,
    },
  };

  const cur = configMap[moduleKey];

  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      <Card>
        <Space direction="vertical" size="middle" style={{ width: '100%' }}>
          <Space>
            <ApiOutlined style={{ fontSize: 22, color: '#0d7377' }} />
            <Title level={4} style={{ margin: 0 }}>{cur.title}</Title>
            <Tag color="blue">架构接口已预留</Tag>
          </Space>
          <Alert type="info" showIcon message={cur.desc} />

          {moduleKey === 'reports' && cur.detail?.capabilities && (
            <List
              header={<strong>已预留报告导出格式契约</strong>}
              bordered
              dataSource={cur.detail.capabilities}
              renderItem={(item: any) => (
                <List.Item>
                  <Space>
                    <Tag color="cyan">{item.format}</Tag>
                    <Text>{item.description}</Text>
                  </Space>
                </List.Item>
              )}
            />
          )}

          {moduleKey === 'pathway' && cur.detail?.planned_capabilities && (
            <Descriptions bordered column={1} size="small">
              <Descriptions.Item label="预留 API 端点">
                {(cur.detail.planned_endpoints || []).map((ep: string) => (
                  <div key={ep}><code>{ep}</code></div>
                ))}
              </Descriptions.Item>
              <Descriptions.Item label="规划能力">
                {(cur.detail.planned_capabilities || []).map((c: string) => (
                  <div key={c}>• {c}</div>
                ))}
              </Descriptions.Item>
            </Descriptions>
          )}

          {moduleKey === 'department' && cur.detail && (
            <Descriptions bordered column={1} size="small">
              <Descriptions.Item label="预留端点"><code>{cur.detail.planned_endpoint}</code></Descriptions.Item>
              <Descriptions.Item label="说明">{cur.detail.message}</Descriptions.Item>
            </Descriptions>
          )}

          <div>
            <Button type="primary" onClick={() => navigate(cur.actionPath)}>
              {cur.actionLabel}
            </Button>
          </div>
        </Space>
      </Card>
    </Space>
  );
};
