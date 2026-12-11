import React, { useEffect, useMemo, useRef, useState } from 'react';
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
  RobotOutlined,
  SearchOutlined,
  SettingOutlined,
  TeamOutlined,
  UserOutlined,
} from '@ant-design/icons';
import { AutoComplete, Avatar, Badge, Button, Input, Layout, Menu, Segmented, Space, Tag, Tooltip, Typography, message } from 'antd';
import { Outlet, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { api } from '../services/api';

const { Header, Sider, Content } = Layout;
const { Text } = Typography;

export const AppLayout: React.FC = () => {
  const [collapsed, setCollapsed] = useState(false);
  const [navQuery, setNavQuery] = useState('');
  const [navLoading, setNavLoading] = useState(false);
  const searchInputRef = useRef<any>(null);
  const { user, health, healthError, moneyUnit, setMoneyUnit, logout, hasPermission } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const isWorkbenchRoute = location.pathname === '/anomalies' || location.pathname === '/attributions';

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        searchInputRef.current?.focus?.();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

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
    { key: '/clinical-pathway', icon: <BranchesOutlined />, label: '临床路径变异监控' },
    ...(hasPermission('settings:read') || hasPermission('users:manage')
      ? [{ key: '/system', icon: <SettingOutlined />, label: '系统管理' }]
      : []),
  ];

  const quickNavItems = useMemo(
    () => [
      { route: '/', label: '医院经营驾驶舱', hints: '首页 总览 收入 结余 最近一周 节令预警' },
      { route: '/executive-briefs', label: '院长经营速报', hints: '院长 汇报 一页纸 简报' },
      { route: '/analysis-workspace', label: '智能经营分析', hints: '同比 环比 口径 证据链' },
      { route: '/anomalies', label: '异常发现中心', hints: '异常 预警 骤降 异动' },
      { route: '/attributions', label: '多维归因分析', hints: '为什么 原因 亏钱 拆解 收入下降' },
      { route: '/drg-intelligence', label: 'DRG 智能分析', hints: '复杂度 离散度 CV 控费' },
      { route: '/clinical-compliance', label: '医疗过程合规中心', hints: '医嘱 执行 合规 抗菌药' },
      { route: '/external-events', label: '外部环境关联分析', hints: '春节 过年 流感 春耕 秋收 农忙 Trace' },
      { route: '/improvements', label: '改进追踪与效果验证', hints: '整改 追踪 闭环 效果' },
      { route: '/targets-budget', label: '经营目标与预算执行', hints: '目标 预算 完成率' },
      { route: '/forecasts', label: '经营预测与情景模拟', hints: '预测 模拟 推演 下个月' },
      { route: '/knowledge', label: '医院经营知识库', hints: '口径 词典 公式 规则' },
      { route: '/reports', label: '经营分析报告中心', hints: '报告 月报 季报 年报' },
      { route: '/departments', label: '科室经营分析中心', hints: '科室 排名 内科 外科' },
      { route: '/drg', label: 'DRG 明细与六步法', hints: '病案号 单病例 六步法 亏损病组 导出' },
      { route: '/insurance-audit', label: '医保五合理核查', hints: '五合理 飞检 乱收费 乱住院 高风险' },
      { route: '/drg-migration', label: 'DRG 2.0 / 3.0 对比与迁移', hints: '2.0 3.0 政策 差异 删DRG 官方文件' },
      { route: '/clinical-pathway', label: '临床路径变异监控', hints: '路径 变异 住院日 超时 超费' },
      ...(hasPermission('data_center:read')
        ? [
            { route: '/data-center', label: '数据中心', hints: '批次 删除数据 清空 质检 别名 映射' },
            { route: '/quick-upload', label: '数据导入', hints: '导入 上传 Excel 表格 拖入 Qwen' },
          ]
        : []),
      ...(hasPermission('settings:read') || hasPermission('users:manage')
        ? [{ route: '/system', label: '系统管理', hints: '账号 密码 权限 角色 阈值 审计日志' }]
        : []),
    ],
    [hasPermission]
  );

  const navOptions = useMemo(() => {
    const q = navQuery.trim().toLowerCase();
    const matched = q
      ? quickNavItems.filter(
          (i) => i.label.toLowerCase().includes(q) || i.hints.toLowerCase().includes(q)
        )
      : quickNavItems.slice(0, 6);
    const list = matched.slice(0, 7).map((i) => ({
      value: `__ROUTE__:${i.route}`,
      label: (
        <Space style={{ justifyContent: 'space-between', width: '100%' }}>
          <Text strong style={{ fontSize: 13 }}>{i.label}</Text>
          <Text type="secondary" style={{ fontSize: 11 }}>{i.hints.split(' ').slice(0, 3).join(' · ')}</Text>
        </Space>
      ),
    }));
    if (q) {
      list.unshift({
        value: `__AI__:${navQuery.trim()}`,
        label: (
          <Space>
            <RobotOutlined style={{ color: '#0a7e8c' }} />
            <Text style={{ fontSize: 13 }}>
              按回车让 AI 推测「<Text strong>{navQuery.trim()}</Text>」并直达页面
            </Text>
          </Space>
        ),
      });
    }
    return list;
  }, [navQuery, quickNavItems]);

  const runSmartNavigate = async (raw: string) => {
    const q = raw.trim();
    if (!q) return;
    setNavLoading(true);
    try {
      const res = await api.post('/api/v1/system/smart-nav', { query: q });
      const { route, label, reason, routed_by, params } = res.data;
      const qs = new URLSearchParams();
      if (params?.dept) qs.set('dept', params.dept);
      if (params?.month) qs.set('month', params.month);
      const targetUrl = qs.toString() ? `${route}?${qs.toString()}` : route;
      navigate(targetUrl);
      setNavQuery('');
      const paramHint = [params?.dept, params?.month].filter(Boolean).join(' · ');
      message.success(
        `${routed_by === 'qwen' ? 'Qwen 智能跳转' : '已跳转'}至「${label}」${paramHint ? ` [${paramHint}]` : ''}${reason ? `（${reason}）` : ''}`
      );
    } catch {
      const fallback = quickNavItems.find(
        (i) => i.label.includes(q) || i.hints.toLowerCase().includes(q.toLowerCase())
      );
      if (fallback) {
        navigate(fallback.route);
        setNavQuery('');
        message.success(`已跳转至「${fallback.label}」`);
      } else {
        message.warning('未识别到目标页面，请换个说法试试');
      }
    } finally {
      setNavLoading(false);
    }
  };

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

          <div style={{ flex: '1 1 280px', maxWidth: 420, minWidth: 210 }}>
            <AutoComplete
              style={{ width: '100%' }}
              value={navQuery}
              options={navOptions}
              onChange={(val) => {
                if (!val.startsWith('__ROUTE__:') && !val.startsWith('__AI__:')) {
                  setNavQuery(val);
                }
              }}
              onSelect={(val: string) => {
                if (val.startsWith('__ROUTE__:')) {
                  const target = val.slice('__ROUTE__:'.length);
                  const found = quickNavItems.find((i) => i.route === target);
                  navigate(target);
                  setNavQuery('');
                  if (found) message.success(`已跳转至「${found.label}」`);
                } else if (val.startsWith('__AI__:')) {
                  runSmartNavigate(val.slice('__AI__:'.length));
                }
              }}
            >
              <Input.Search
                ref={searchInputRef}
                size="middle"
                allowClear
                loading={navLoading}
                prefix={<SearchOutlined style={{ color: '#6b8294' }} />}
                placeholder="智能跳转（Ctrl+K）：如「为什么亏钱」「查五合理」「传表格」"
                onSearch={(val) => runSmartNavigate(val)}
              />
            </AutoComplete>
          </div>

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
