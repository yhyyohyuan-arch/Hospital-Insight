import React, { useState } from 'react';
import {
  AuditOutlined,
  BarChartOutlined,
  BranchesOutlined,
  CloudServerOutlined,
  DashboardOutlined,
  DatabaseOutlined,
  FileTextOutlined,
  LogoutOutlined,
  MedicineBoxOutlined,
  SettingOutlined,
  TeamOutlined,
  UserOutlined,
} from '@ant-design/icons';
import { Badge, Button, Layout, Menu, Segmented, Space, Tag, Tooltip, Typography } from 'antd';
import { Outlet, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';

const { Header, Sider, Content } = Layout;
const { Text } = Typography;

export const AppLayout: React.FC = () => {
  const [collapsed, setCollapsed] = useState(false);
  const { user, health, healthError, moneyUnit, setMoneyUnit, logout, hasPermission } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();

  const menuItems = [
    { key: '/', icon: <DashboardOutlined />, label: '全院经营驾驶舱' },
    { key: '/drg', icon: <BarChartOutlined />, label: 'DRG 运营分析' },
    { key: '/insurance-audit', icon: <AuditOutlined />, label: '医保五合理核查' },
    { key: '/tcm', icon: <MedicineBoxOutlined />, label: '中医特色与 DRG 3.0' },
    ...(hasPermission('data_center:read')
      ? [{ key: '/data-center', icon: <DatabaseOutlined />, label: '数据中心' }]
      : []),
    { type: 'divider' as const },
    { key: '/reserved/department', icon: <TeamOutlined />, label: '科室经营分析（预留）' },
    { key: '/reserved/pathway', icon: <BranchesOutlined />, label: '临床路径管理（预留）' },
    { key: '/reserved/reports', icon: <FileTextOutlined />, label: '报告中心（预留）' },
    ...(hasPermission('settings:read') || hasPermission('users:manage')
      ? [{ key: '/system', icon: <SettingOutlined />, label: '系统管理' }]
      : []),
  ];

  return (
    <Layout style={{ minHeight: '100vh' }}>
      <Sider
        collapsible
        collapsed={collapsed}
        onCollapse={setCollapsed}
        breakpoint="lg"
        width={230}
        style={{ background: '#0b2e33' }}
      >
        <div
          style={{
            height: 60,
            display: 'flex',
            alignItems: 'center',
            justifyContent: collapsed ? 'center' : 'flex-start',
            padding: collapsed ? 0 : '0 16px',
            borderBottom: '1px solid rgba(255,255,255,0.1)',
          }}
        >
          <MedicineBoxOutlined style={{ fontSize: 22, color: '#36cfc9' }} />
          {!collapsed && (
            <div style={{ marginLeft: 10, lineHeight: 1.2 }}>
              <div style={{ color: '#fff', fontWeight: 700, fontSize: 15 }}>Hospital Insight</div>
              <div style={{ color: 'rgba(255,255,255,0.65)', fontSize: 11 }}>医院经营与 DRG 平台</div>
            </div>
          )}
        </div>
        <Menu
          theme="dark"
          mode="inline"
          selectedKeys={[location.pathname]}
          items={menuItems}
          onClick={({ key }) => navigate(key)}
          style={{ background: '#0b2e33', borderRight: 0 }}
        />
      </Sider>

      <Layout>
        <Header
          style={{
            background: '#fff',
            padding: '0 20px',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            borderBottom: '1px solid #e6f0f0',
            flexWrap: 'wrap',
            height: 'auto',
            minHeight: 56,
            gap: 8,
          }}
        >
          <Space wrap>
            <Text strong style={{ fontSize: 15, color: '#0d7377' }}>
              {health?.hospital_name || '本院'} · 二级中医综合医院
            </Text>
            <Tooltip
              title={
                healthError
                  ? '无法连接后端服务'
                  : `后端 v${health?.version} | 数据库: ${health?.database_dialect} | AI建议: 未启用(待接入TraceLens)`
              }
            >
              <Tag icon={<CloudServerOutlined />} color={healthError ? 'error' : 'cyan'}>
                <Badge status={healthError ? 'error' : 'success'} />{' '}
                {healthError ? '后端离线' : `后端正常 (${health?.database_dialect})`}
              </Tag>
            </Tooltip>
          </Space>

          <Space wrap size="middle">
            <Space size={4}>
              <Text type="secondary" style={{ fontSize: 12 }}>
                汇总金额单位:
              </Text>
              <Segmented
                size="small"
                value={moneyUnit}
                onChange={(v) => setMoneyUnit(v as 'wan' | 'yuan')}
                options={[
                  { label: '万元', value: 'wan' },
                  { label: '元', value: 'yuan' },
                ]}
              />
            </Space>

            <Space size={6}>
              <UserOutlined style={{ color: '#0d7377' }} />
              <Text strong>{user?.full_name}</Text>
              <Tag color="geekblue">{user?.role_label}</Tag>
              {user?.department_name && <Tag color="teal">限本科：{user.department_name}</Tag>}
            </Space>

            <Button size="small" icon={<LogoutOutlined />} onClick={logout}>
              退出
            </Button>
          </Space>
        </Header>

        <Content style={{ margin: '16px', minHeight: 360 }}>
          <Outlet />
        </Content>
      </Layout>
    </Layout>
  );
};
