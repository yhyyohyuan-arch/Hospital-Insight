import React, { useEffect, useState } from 'react';
import { PlusOutlined, SettingOutlined } from '@ant-design/icons';
import {
  Alert,
  Button,
  Card,
  Descriptions,
  Form,
  Input,
  InputNumber,
  Modal,
  Select,
  Space,
  Switch,
  Table,
  Tabs,
  Tag,
  Typography,
  message,
} from 'antd';
import { useAuth } from '../context/AuthContext';
import { api } from '../services/api';

const { Title, Text } = Typography;

export const SystemPage: React.FC = () => {
  const { hasPermission } = useAuth();
  const canEditSettings = hasPermission('settings:write');
  const canManageUsers = hasPermission('users:manage');

  const [settingsForm] = Form.useForm();
  const [userForm] = Form.useForm();
  const [indicators, setIndicators] = useState<any[]>([]);
  const [roles, setRoles] = useState<any[]>([]);
  const [users, setUsers] = useState<any[]>([]);
  const [logs, setLogs] = useState<any[]>([]);
  const [departments, setDepartments] = useState<any[]>([]);
  const [integrations, setIntegrations] = useState<any>(null);
  const [userModalOpen, setUserModalOpen] = useState(false);

  const loadData = () => {
    api.get('/api/v1/system/settings').then((r) => settingsForm.setFieldsValue(r.data));
    api.get('/api/v1/system/indicators').then((r) => setIndicators(r.data));
    api.get('/api/v1/system/roles').then((r) => setRoles(r.data));
    api.get('/api/v1/system/departments').then((r) => setDepartments(r.data));
    api.get('/api/v1/system/integrations/reserved').then((r) => setIntegrations(r.data));
    if (canManageUsers) {
      api.get('/api/v1/system/users').then((r) => setUsers(r.data));
      api.get('/api/v1/system/audit-logs').then((r) => setLogs(r.data));
    }
  };

  useEffect(() => {
    loadData();
  }, []);

  const saveSettings = async (vals: any) => {
    await api.put('/api/v1/system/settings', vals);
    message.success('医院配置与异常阈值已保存');
  };

  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      <Card size="small">
        <Title level={4} style={{ margin: 0, color: '#0b2e33' }}>
          <SettingOutlined /> 系统管理（阈值配置 · 指标口径卡 · RBAC 权限 · 审计日志 · 外部接口预留）
        </Title>
      </Card>

      <Card size="small">
        <Tabs
          items={[
            {
              key: 'settings',
              label: '医院参数与异常阈值',
              children: (
                <Form
                  form={settingsForm}
                  layout="vertical"
                  style={{ maxWidth: 540 }}
                  onFinish={saveSettings}
                  disabled={!canEditSettings}
                >
                  <Form.Item name="name" label="医院展示名称（遵循脱敏规范默认“本院”）" rules={[{ required: true }]}>
                    <Input />
                  </Form.Item>
                  <Form.Item name="hospital_level" label="医院等级类别" rules={[{ required: true }]}>
                    <Input />
                  </Form.Item>
                  <Form.Item name="attention_threshold_pct" label="环比“关注”预警阈值（±%）" rules={[{ required: true }]}>
                    <InputNumber min={1} max={100} style={{ width: '100%' }} />
                  </Form.Item>
                  <Form.Item name="anomaly_threshold_pct" label="环比“异常”预警阈值（±%）" rules={[{ required: true }]}>
                    <InputNumber min={1} max={200} style={{ width: '100%' }} />
                  </Form.Item>
                  <Form.Item name="consecutive_decline_periods" label="连续恶化触发预警周期数" rules={[{ required: true }]}>
                    <InputNumber min={2} max={6} style={{ width: '100%' }} />
                  </Form.Item>
                  <Form.Item name="tcm_reimbursement_target_pct" label="中医特色政策参考目标（%）" rules={[{ required: true }]}>
                    <InputNumber min={1} max={100} style={{ width: '100%' }} />
                  </Form.Item>
                  <Form.Item name="audit_exam_ratio_pct" label="医保五合理·检查费占比预警线（%）" rules={[{ required: true }]}>
                    <InputNumber min={5} max={90} style={{ width: '100%' }} />
                  </Form.Item>
                  <Form.Item name="audit_drug_ratio_pct" label="医保五合理·药占比预警线（%）" rules={[{ required: true }]}>
                    <InputNumber min={5} max={90} style={{ width: '100%' }} />
                  </Form.Item>
                  <Form.Item name="audit_consumable_ratio_pct" label="医保五合理·耗材占比预警线（%）" rules={[{ required: true }]}>
                    <InputNumber min={5} max={90} style={{ width: '100%' }} />
                  </Form.Item>
                  <Form.Item name="region_climate_profile" label="区域气候与农忙节律配置" rules={[{ required: true }]}>
                    <Select
                      options={[
                        { value: 'default', label: '通用地区（中原/江淮农忙与节假日）' },
                        { value: 'north', label: '北方地区（春耕 / 秋收 / 供暖季呼吸高峰）' },
                        { value: 'south', label: '南方地区（双抢农忙 / 梅雨汛期 / 高温）' },
                        { value: 'southwest', label: '西南地区（插秧 / 秋收 / 湿冷冬春季）' },
                      ]}
                    />
                  </Form.Item>
                  {canEditSettings && (
                    <Button type="primary" htmlType="submit">
                      保存配置
                    </Button>
                  )}
                </Form>
              ),
            },
            {
              key: 'indicators',
              label: '8 大核心指标口径卡',
              children: (
                <Table
                  rowKey="code"
                  size="small"
                  pagination={false}
                  scroll={{ x: 960 }}
                  dataSource={indicators}
                  columns={[
                    { title: '指标名称', dataIndex: 'name', width: 120 },
                    { title: '维度', dataIndex: 'dimension', width: 100 },
                    { title: '单位', dataIndex: 'unit', width: 70 },
                    { title: '计算公式', dataIndex: 'formula', render: (v) => <code>{v}</code> },
                    { title: '责任部门', dataIndex: 'owner_department', width: 110 },
                    { title: '质检校验规则', dataIndex: 'validation_rule' },
                    { title: '版本', dataIndex: 'version', width: 70 },
                  ]}
                />
              ),
            },
            {
              key: 'integrations',
              label: '外部系统预留接口（HIS / 钉钉 / AI / TraceLens）',
              children: integrations ? (
                <Space direction="vertical" size="middle" style={{ width: '100%' }}>
                  <Alert type="info" showIcon message="以下外部系统均已在后端建立标准抽象接口与数据契约，当前阶段不发起真实外网调用，保障本地安全与零耦合。" />
                  <Descriptions bordered column={1} size="small">
                    <Descriptions.Item label="HIS 只读适配器 (HISAdapter)">
                      <Tag color="default">预留 Mock</Tag> {integrations.his?.message}
                    </Descriptions.Item>
                    <Descriptions.Item label="钉钉自动汇报 (DingTalkNotifier)">
                      <Tag color="default">预留未启用</Tag> {integrations.dingtalk?.message}
                    </Descriptions.Item>
                    <Descriptions.Item label="AI 大模型接口 (AIProvider)">
                      <Tag color="default">预留未启用</Tag> {integrations.ai_provider?.message}
                    </Descriptions.Item>
                    <Descriptions.Item label="TraceLens 质量验证 (TraceLensClient)">
                      <Tag color="purple">独立项目契约已预留</Tag> {integrations.tracelens?.message}
                    </Descriptions.Item>
                  </Descriptions>
                </Space>
              ) : null,
            },
            ...(canManageUsers
              ? [
                  {
                    key: 'users',
                    label: '用户与 RBAC 权限管理',
                    children: (
                      <Space direction="vertical" size="middle" style={{ width: '100%' }}>
                        <Button type="primary" icon={<PlusOutlined />} onClick={() => setUserModalOpen(true)}>
                          新增平台用户
                        </Button>
                        <Table
                          rowKey="id"
                          size="small"
                          pagination={false}
                          dataSource={users}
                          columns={[
                            { title: '账号', dataIndex: 'username' },
                            { title: '姓名', dataIndex: 'full_name' },
                            { title: '角色', dataIndex: 'role_label', render: (v) => <Tag color="geekblue">{v}</Tag> },
                            { title: '绑定科室（科主任行级隔离）', dataIndex: 'department_name', render: (v) => v || '全院范围' },
                            {
                              title: '状态',
                              dataIndex: 'is_active',
                              render: (v, r: any) => (
                                <Switch
                                  checked={v}
                                  onChange={async (checked) => {
                                    await api.put(`/api/v1/system/users/${r.id}`, { is_active: checked });
                                    message.success('账号状态已更新');
                                    loadData();
                                  }}
                                />
                              ),
                            },
                          ]}
                        />
                        <Card title="RBAC 5 类角色权限矩阵" size="small">
                          <Table
                            rowKey="role"
                            size="small"
                            pagination={false}
                            dataSource={roles}
                            columns={[
                              { title: '角色', dataIndex: 'label', width: 130 },
                              { title: '科室行级隔离', dataIndex: 'row_level_isolation', width: 120, render: (v) => (v ? <Tag color="orange">强制隔离</Tag> : '全院') },
                              { title: '权限清单', dataIndex: 'permissions', render: (arr: string[]) => arr.map((p) => <Tag key={p}>{p}</Tag>) },
                            ]}
                          />
                        </Card>
                      </Space>
                    ),
                  },
                  {
                    key: 'audit',
                    label: '安全审计日志',
                    children: (
                      <Table
                        rowKey="id"
                        size="small"
                        pagination={{ pageSize: 12 }}
                        dataSource={logs}
                        columns={[
                          { title: '时间', dataIndex: 'created_at', width: 170, render: (v: string) => v.slice(0, 19).replace('T', ' ') },
                          { title: '操作账号', dataIndex: 'username', width: 120 },
                          { title: '角色', dataIndex: 'role_label', width: 110 },
                          { title: '动作', dataIndex: 'action', width: 150 },
                          { title: '资源对象', dataIndex: 'resource', width: 180 },
                          { title: '详情', dataIndex: 'detail_json' },
                        ]}
                      />
                    ),
                  },
                ]
              : []),
          ]}
        />
      </Card>

      <Modal
        title="新增平台用户"
        open={userModalOpen}
        onCancel={() => setUserModalOpen(false)}
        onOk={async () => {
          const vals = await userForm.validateFields();
          await api.post('/api/v1/system/users', vals);
          message.success('用户创建成功');
          userForm.resetFields();
          setUserModalOpen(false);
          loadData();
        }}
      >
        <Form form={userForm} layout="vertical">
          <Form.Item name="username" label="登录账号" rules={[{ required: true, min: 3 }]}>
            <Input />
          </Form.Item>
          <Form.Item name="full_name" label="显示姓名" rules={[{ required: true }]}>
            <Input />
          </Form.Item>
          <Form.Item name="password" label="初始密码（至少6位）" rules={[{ required: true, min: 6 }]}>
            <Input.Password />
          </Form.Item>
          <Form.Item name="role" label="RBAC 角色" rules={[{ required: true }]}>
            <Select options={roles.map((r) => ({ label: r.label, value: r.role }))} />
          </Form.Item>
          <Form.Item name="department_id" label="所属科室（科主任必填，用于行级数据隔离）">
            <Select allowClear options={departments.map((d) => ({ label: d.name, value: d.id }))} />
          </Form.Item>
        </Form>
      </Modal>
    </Space>
  );
};
