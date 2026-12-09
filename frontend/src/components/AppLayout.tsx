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
  RadarChartOutlined,
  SettingOutlined,
  TeamOutlined,
  UserOutlined,
} from '@ant-design/icons';
import { Avatar, Badge, Button, Layout, Menu, Segmented, Space, Tag, Tooltip, Typography } from 'antd';
import { Outlet, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';

const { Header, Sider, Content } = Layout;
const { Text } = Typography;

export const AppLayout: React.FC = () => {
  const [collapsed, setCollapsed] = useState(false);
  const { user, health, healthError, moneyUnit, setMoneyUnit, logout, hasPermission } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const isWorkbenchRoute = location.pathname === '/anomalies' || location.pathname === '/attributions';

  const menuItems = [
    { key: '/', icon: <DashboardOutlined />, label: '医院经营驾驶舱' },
    { key: '/executive-briefs', icon: <FileTextOutlined />, label: '院长经营速报' },
    { key: '/analysis-workspace', icon: <BarChartOutlined />, label: '智能经营分析' },
    { key: '/anomalies', icon: <RadarChartOutlined />, label: '异常发现中心' },
    { key: '/attributions', icon: <BranchesOutlined />, label: '多维归因分析' },
    { key: '/drg-intelligence', icon: <RadarChartOutlined />, label: 'DRG 智能分析' },
    { key: '/clinical-compliance', icon: <AuditOutlined />, label: '医疗过程合规中心' },
    { key: '/external-events', icon: <CloudServerOutlined />, label: '外部环境关联分析' },
    { key: '/improvements', icon: <BranchesOutlined />, label: '改进追踪与效果验证' },
    { key: '/targets-budget', icon: <AuditOutlined />, label: '经营目标与预算执行' },
    { key: '/forecasts', icon: <BarChartOutlined />, label: '经营预测与情景模拟' },
    { key: '/knowledge', icon: <DatabaseOutlined />, label: '医院经营知识库' },
    { key: '/reports', icon: <FileTextOutlined />, label: '经营分析报告中心' },
    { type: 'divider' as const },
    { key: '/departments', icon: <TeamOutlined />, label: '科室经营分析中心' },
    { key: '/drg', icon: <BarChartOutlined />, label: 'DRG 明细与六步法' },
    { key: '/insurance-audit', icon: <AuditOutlined />, label: '医保五合理核查' },
    { key: '/drg-migration', icon: <BranchesOutlined />, label: 'DRG 2.0 / 3.0 对比与迁移' },
    ...(hasPermission('data_center:read')
      ? [
          { key: '/data-center', icon: <DatabaseOutlined />, label: '数据中心' },
          { key: '/quick-upload', icon: <CloudServerOutlined />, label: '数据导入' },
        ]
      : []),
    { type: 'divider' as const },
    { key: '/reserved/pathway', icon: <BranchesOutlined />, label: '临床路径（预留）' },
    { key: '/reserved/reports', icon: <FileTextOutlined />, label: '报告中心（预留）' },
    ...(hasPermission('settings:read') || hasPermission('users:manage')
      ? [{ key: '/system', icon: <SettingOutlined />, label: '系统管理' }]
      : []),
  ];

  return (
    <Layout
      style={{
        ...(isWorkbenchRoute ? { height: '100vh', overflow: 'hidden' } : { minHeight: '100vh' }),
        background: '#f3f7fa',
      }}
    >
      <Sider
        className="meditech-sider"
        theme="light"
        collapsible
        collapsed={collapsed}
        onCollapse={setCollapsed}
        breakpoint="lg"
        width={236}
        style={{
          background: '#ffffff',
          borderRight: '1px solid #e6eff4',
          boxShadow: '2px 0 12px rgba(15, 37, 55, 0.025)',
          position: 'sticky',
          top: 0,
          height: '100vh',
          overflowY: 'auto',
          alignSelf: 'flex-start',
        }}
      >
        <div
          style={{
            height: 64,
            display: 'flex',
            alignItems: 'center',
            justifyContent: collapsed ? 'center' : 'flex-start',
            padding: collapsed ? 0 : '0 18px',
            borderBottom: '1px solid #eef4f7',
          }}
        >
          <div
            style={{
              width: 34,
              height: 34,
              borderRadius: 10,
              background: 'linear-gradient(135deg, #0a7e8c 0%, #15aabf 100%)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              color: '#fff',
              boxShadow: '0 4px 10px rgba(10, 126, 140, 0.22)',
              flexShrink: 0,
            }}
          >
            <MedicineBoxOutlined style={{ fontSize: 18 }} />
          </div>
          {!collapsed && (
            <div style={{ marginLeft: 11, lineHeight: 1.25 }}>
              <div style={{ color: '#0f2537', fontWeight: 700, fontSize: 15, letterSpacing: '-0.2px' }}>
                Hospital Insight
              </div>
              <div style={{ color: '#6b8294', fontSize: 11 }}>医院经营决策工作台</div>
            </div>
          )}
        </div>

        <Menu
          theme="light"
          mode="inline"
          selectedKeys={[location.pathname]}
          items={menuItems}
          onClick={({ key }) => navigate(key)}
          style={{ borderRight: 0, paddingTop: 10 }}
        />
      </Sider>

      <Layout
        style={{
          background: '#f3f7fa',
          ...(isWorkbenchRoute ? { height: '100vh', minHeight: 0, overflow: 'hidden' } : {}),
        }}
      >
        <Header
          style={{
            background: 'rgba(255, 255, 255, 0.92)',
            backdropFilter: 'blur(8px)',
            padding: '8px 24px',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            borderBottom: '1px solid #e6eff4',
            flexWrap: 'wrap',
            height: 'auto',
            minHeight: 64,
            flexShrink: 0,
            gap: 10,
            position: isWorkbenchRoute ? 'relative' : 'sticky',
            top: 0,
            zIndex: 10,
          }}
        >
          <Space wrap size="middle">
            <Space size={8}>
              <Text strong style={{ fontSize: 15, color: '#0f2537' }}>
                {health?.hospital_name || '本院'}
              </Text>
              <Tag color="cyan" style={{ borderRadius: 20, margin: 0, border: 'none', background: '#e6f6f8', color: '#0a7e8c' }}>
                二级中医综合医院
              </Tag>
            </Space>
            <Tooltip
              title={
                healthError
                  ? '无法连接后端服务'
                  : `后端 v${health?.version} | 数据库: ${health?.database_dialect} | Trace 外部事件契约 v1 已接入（独立解耦）`
              }
            >
              <Tag
                icon={<CloudServerOutlined />}
                style={{
                  borderRadius: 20,
                  margin: 0,
                  background: healthError ? '#fff1f0' : '#f0fdf4',
                  color: healthError ? '#cf1322' : '#15803d',
                  border: `1px solid ${healthError ? '#ffccc7' : '#bbf7d0'}`,
                }}
              >
                <Badge status={healthError ? 'error' : 'success'} />{' '}
                {healthError ? '后端离线' : `服务在线 (${health?.database_dialect})`}
              </Tag>
            </Tooltip>
          </Space>

          <Space wrap size="middle">
            <Space size={6}>
              <Text type="secondary" style={{ fontSize: 12 }}>
                汇总金额:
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

            <Space size={8}>
              <Avatar size={28} icon={<UserOutlined />} style={{ background: '#e6f6f8', color: '#0a7e8c' }} />
              <div style={{ lineHeight: 1.15 }}>
                <div style={{ fontSize: 13, fontWeight: 600, color: '#0f2537' }}>{user?.full_name}</div>
                <div style={{ fontSize: 11, color: '#6b8294' }}>
                  {user?.role_label}
                  {user?.department_name ? ` · 限${user.department_name}` : ''}
                </div>
              </div>
            </Space>

            <Button size="small" icon={<LogoutOutlined />} onClick={logout} style={{ borderRadius: 8 }}>
              退出
            </Button>
          </Space>
        </Header>

        <Content
          style={
            isWorkbenchRoute
              ? {
                  flex: 1,
                  minHeight: 0,
                  margin: 0,
                  display: 'flex',
                  flexDirection: 'column',
                  overflow: 'hidden',
                }
              : { margin: '18px 22px', minHeight: 360 }
          }
        >
          <Outlet />
        </Content>
      </Layout>
    </Layout>
  );
};
