import React from 'react';
import { ConfigProvider, Spin } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { AppLayout } from './components/AppLayout';
import { AuthProvider, useAuth } from './context/AuthContext';
import { DataCenterPage } from './pages/DataCenterPage';
import { DepartmentAnalyticsPage } from './pages/DepartmentAnalyticsPage';
import { DrgIntelligenceCockpitPage } from './pages/DrgIntelligenceCockpitPage';
import { DrgPage } from './pages/DrgPage';
import { InsuranceAuditPage } from './pages/InsuranceAuditPage';
import { LoginPage } from './pages/LoginPage';
import { OverviewPage } from './pages/OverviewPage';
import { ReservedPage } from './pages/ReservedPage';
import { SystemPage } from './pages/SystemPage';
import { TcmPage } from './pages/TcmPage';

const ProtectedRoute: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { user, loading } = useAuth();
  if (loading) {
    return <Spin size="large" fullscreen tip="正在校验登录会话..." />;
  }
  if (!user) return <Navigate to="/login" replace />;
  return <>{children}</>;
};

export const App: React.FC = () => {
  return (
    <ConfigProvider
      locale={zhCN}
      theme={{
        token: {
          colorPrimary: '#0a7e8c',
          colorInfo: '#0a7e8c',
          colorBgLayout: '#f3f7fa',
          colorTextBase: '#0f2537',
          borderRadius: 10,
          fontFamily: "'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif",
        },
        components: {
          Card: {
            borderRadiusLG: 14,
            headerBg: '#ffffff',
          },
          Table: {
            headerBg: '#f6fafc',
            headerColor: '#486578',
            borderColor: '#edf3f6',
          },
        },
      }}
    >
      <AuthProvider>
        <BrowserRouter>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route
              path="/"
              element={
                <ProtectedRoute>
                  <AppLayout />
                </ProtectedRoute>
              }
            >
              <Route index element={<OverviewPage />} />
              <Route path="departments" element={<DepartmentAnalyticsPage />} />
              <Route path="drg-intelligence" element={<DrgIntelligenceCockpitPage />} />
              <Route path="drg" element={<DrgPage />} />
              <Route path="insurance-audit" element={<InsuranceAuditPage />} />
              <Route path="tcm" element={<TcmPage />} />
              <Route path="data-center" element={<DataCenterPage />} />
              <Route path="reserved/pathway" element={<ReservedPage moduleKey="pathway" />} />
              <Route path="reserved/reports" element={<ReservedPage moduleKey="reports" />} />
              <Route path="system" element={<SystemPage />} />
            </Route>
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </BrowserRouter>
      </AuthProvider>
    </ConfigProvider>
  );
};

export default App;
