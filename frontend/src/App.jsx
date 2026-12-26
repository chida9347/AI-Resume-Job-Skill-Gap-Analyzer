import React, { Suspense, lazy } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import AppLayout from './components/layout/AppLayout.jsx'
import PageLoader from './components/ui/PageLoader.jsx'
import ErrorBoundary from './components/ui/ErrorBoundary.jsx'
import ProtectedRoute from './components/ui/ProtectedRoute.jsx'
import { useAuth } from './context/AuthContext.jsx'

const BuilderPage = lazy(() => import('./pages/BuilderPage.jsx'))
const AnalyzePage = lazy(() => import('./pages/AnalyzePage.jsx'))
const DashboardPage = lazy(() => import('./pages/DashboardPage.jsx'))
const EditorPage = lazy(() => import('./pages/EditorPage.jsx'))
const HistoryPage = lazy(() => import('./pages/HistoryPage.jsx'))
const InterviewPage = lazy(() => import('./pages/InterviewPage.jsx'))
const JobMatchPage = lazy(() => import('./pages/JobMatchPage.jsx'))
const LoginPage = lazy(() => import('./pages/LoginPage.jsx'))
const NotFoundPage = lazy(() => import('./pages/NotFoundPage.jsx'))
const ProfilePage = lazy(() => import('./pages/ProfilePage.jsx'))
const RegisterPage = lazy(() => import('./pages/RegisterPage.jsx'))
const ResultsPage = lazy(() => import('./pages/ResultsPage.jsx'))
const RoadmapPage = lazy(() => import('./pages/RoadmapPage.jsx'))
const SavedAnalysisPage = lazy(() => import('./pages/SavedAnalysisPage.jsx'))
const SettingsPage = lazy(() => import('./pages/SettingsPage.jsx'))

function RootRedirect() {
  const { user, loading } = useAuth()
  if (loading) return <PageLoader label="Opening your workspace..." />
  return <Navigate to={user ? '/dashboard' : '/login'} replace />
}

export default function App() {
  return (
    <ErrorBoundary>
    <Suspense fallback={<PageLoader label="Loading page..." />}>
    <Routes>
      <Route path="/" element={<RootRedirect />} />
      <Route path="login" element={<LoginPage />} />
      <Route path="register" element={<RegisterPage />} />

      <Route element={<ProtectedRoute><AppLayout /></ProtectedRoute>}>
        <Route path="dashboard" element={<DashboardPage />} />
        <Route path="builder" element={<BuilderPage />} />
        <Route path="analyze" element={<AnalyzePage />} />
        <Route path="results" element={<ResultsPage />} />
        <Route path="editor" element={<EditorPage />} />
        <Route path="roadmap" element={<RoadmapPage />} />
        <Route path="interview" element={<InterviewPage />} />
        <Route path="interviews/:id" element={<InterviewPage />} />
        <Route path="jobs" element={<JobMatchPage />} />
        <Route path="history" element={<HistoryPage />} />
        <Route path="analyses/:id" element={<SavedAnalysisPage />} />
        <Route path="profile" element={<ProfilePage />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
    </Suspense>
    </ErrorBoundary>
  )
}
