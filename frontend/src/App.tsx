import React, { Suspense, lazy } from 'react';
import { ConfigProvider, Spin } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { AppLayout } from './components/AppLayout';
import { AuthProvider, useAuth } from './context/AuthContext';
import { AnomalyCenterPage } from './pages/AnomalyCenterPage';
import { AttributionPage } from './pages/AttributionPage';
import { BusinessCockpitPage } from './pages/BusinessCockpitPage';
import { ExecutiveBriefPage } from './pages/ExecutiveBriefPage';
import { ExternalEventsPage } from './pages/ExternalEventsPage';
import { ImprovementTrackingPage } from './pages/ImprovementTrackingPage';
import { IntelligentAnalysisPage } from './pages/IntelligentAnalysisPage';
import { LoginPage } from './pages/LoginPage';
import { OverviewPage } from './pages/OverviewPage';

const DataCenterPage = lazy(() => import('./pages/DataCenterPage').then((m) => ({ default: m.DataCenterPage })));
const DepartmentAnalyticsPage = lazy(() => import('./pages/DepartmentAnalyticsPage').then((m) => ({ default: m.DepartmentAnalyticsPage })));
const DrgIntelligenceCockpitPage = lazy(() => import('./pages/DrgIntelligenceCockpitPage').then((m) => ({ default: m.DrgIntelligenceCockpitPage })));
const DrgPage = lazy(() => import('./pages/DrgPage').then((m) => ({ default: m.DrgPage })));
const InsuranceAuditPage = lazy(() => import('./pages/InsuranceAuditPage').then((m) => ({ default: m.InsuranceAuditPage })));
const SystemPage = lazy(() => import('./pages/SystemPage').then((m) => ({ default: m.SystemPage })));

const TargetsBudgetPage = lazy(() => import('./pages/TargetsBudgetPage'));
const ForecastSimulationPage = lazy(() => import('./pages/ForecastSimulationPage'));
const KnowledgeBasePage = lazy(() => import('./pages/KnowledgeBasePage'));
const ReportCenterPage = lazy(() => import('./pages/ReportCenterPage'));
const QuickUploadPage = lazy(() => import('./pages/QuickUploadPage'));
const ClinicalCompliancePage = lazy(() => import('./pages/ClinicalCompliancePage'));
const DrgMigrationPage = lazy(() => import('./pages/DrgMigrationPage'));
const ClinicalPathwayPage = lazy(() => import('./pages/ClinicalPathwayPage'));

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
              <Route index element={<BusinessCockpitPage />} />
              <Route path="executive-briefs" element={<ExecutiveBriefPage />} />
              <Route path="analysis-workspace" element={<IntelligentAnalysisPage />} />
              <Route path="anomalies" element={<AnomalyCenterPage />} />
              <Route path="attributions" element={<AttributionPage />} />
              <Route path="external-events" element={<ExternalEventsPage />} />
              <Route path="improvements" element={<ImprovementTrackingPage />} />
              <Route path="targets-budget" element={<Suspense fallback={<Spin />}><TargetsBudgetPage /></Suspense>} />
              <Route path="forecasts" element={<Suspense fallback={<Spin />}><ForecastSimulationPage /></Suspense>} />
              <Route path="knowledge" element={<Suspense fallback={<Spin />}><KnowledgeBasePage /></Suspense>} />
              <Route path="reports" element={<Suspense fallback={<Spin />}><ReportCenterPage /></Suspense>} />
              <Route path="quick-upload" element={<Suspense fallback={<Spin />}><QuickUploadPage /></Suspense>} />
              <Route path="clinical-compliance" element={<Suspense fallback={<Spin />}><ClinicalCompliancePage /></Suspense>} />
              <Route path="drg-migration" element={<Suspense fallback={<Spin />}><DrgMigrationPage /></Suspense>} />
              <Route path="overview-classic" element={<OverviewPage />} />
              <Route path="departments" element={<Suspense fallback={<Spin />}><DepartmentAnalyticsPage /></Suspense>} />
              <Route path="drg-intelligence" element={<Suspense fallback={<Spin />}><DrgIntelligenceCockpitPage /></Suspense>} />
              <Route path="drg" element={<Suspense fallback={<Spin />}><DrgPage /></Suspense>} />
              <Route path="insurance-audit" element={<Suspense fallback={<Spin />}><InsuranceAuditPage /></Suspense>} />
              <Route path="tcm" element={<Navigate to="/drg-migration" replace />} />
              <Route path="data-center" element={<Suspense fallback={<Spin />}><DataCenterPage /></Suspense>} />
              <Route path="clinical-pathway" element={<Suspense fallback={<Spin />}><ClinicalPathwayPage /></Suspense>} />
              <Route path="reserved/pathway" element={<Navigate to="/clinical-pathway" replace />} />
              <Route path="reserved/reports" element={<Navigate to="/reports" replace />} />
              <Route path="system" element={<Suspense fallback={<Spin />}><SystemPage /></Suspense>} />
            </Route>
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </BrowserRouter>
      </AuthProvider>
    </ConfigProvider>
  );
};

export default App;
