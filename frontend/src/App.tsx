import { lazy, Suspense } from 'react'
import { Route, Routes } from 'react-router-dom'

import Layout from './components/Layout'
import { TransitionProvider } from './components/PageTransition'
import ProtectedRoute from './components/ProtectedRoute'
import Spinner from './components/Spinner'

// Code-splitting per halaman: tiap halaman dimuat saat diakses (bundle awal kecil).
const Dashboard = lazy(() => import('./pages/Dashboard'))
const Devbox = lazy(() => import('./pages/Devbox'))
const Feedback = lazy(() => import('./pages/Feedback'))
const Help = lazy(() => import('./pages/Help'))
const Kelas = lazy(() => import('./pages/Kelas'))
const TanyaDokumen = lazy(() => import('./pages/TanyaDokumen'))
const Admin = lazy(() => import('./pages/Admin'))
const Alerts = lazy(() => import('./pages/Alerts'))
const Backup = lazy(() => import('./pages/Backup'))
const JobDetail = lazy(() => import('./pages/JobDetail'))
const Jobs = lazy(() => import('./pages/Jobs'))
const Login = lazy(() => import('./pages/Login'))
const Landing = lazy(() => import('./pages/Landing'))
const Legal = lazy(() => import('./pages/Legal'))
const Monitor = lazy(() => import('./pages/Monitor'))
const NotFound = lazy(() => import('./pages/NotFound'))
const Profile = lazy(() => import('./pages/Profile'))
const Releases = lazy(() => import('./pages/Releases'))
const Report = lazy(() => import('./pages/Report'))
const Storage = lazy(() => import('./pages/Storage'))
const SsoCallback = lazy(() => import('./pages/SsoCallback'))
const Submit = lazy(() => import('./pages/Submit'))
const Templates = lazy(() => import('./pages/Templates'))
const UserReportPage = lazy(() => import('./pages/UserReportPage'))
const AccountReportPage = lazy(() => import('./pages/AccountReportPage'))
const Users = lazy(() => import('./pages/Users'))
const AccessRequests = lazy(() => import('./pages/AccessRequests'))
const LinuxLimits = lazy(() => import('./pages/LinuxLimits'))
const OllamaAccess = lazy(() => import('./pages/OllamaAccess'))
const AdminAudit = lazy(() => import('./pages/AdminAudit'))
const WebApps = lazy(() => import('./pages/WebApps'))
const AdminWebApps = lazy(() => import('./pages/AdminWebApps'))

function FullScreenLoader() {
  return (
    <div className="grid min-h-screen place-items-center">
      <Spinner label="Memuat…" />
    </div>
  )
}

export default function App() {
  return (
    <TransitionProvider>
      <Suspense fallback={<FullScreenLoader />}>
        <Routes>
          <Route path="/welcome" element={<Landing />} />
          <Route path="/welcome/user" element={<Login local />} />
          {/* Pintu login pengelola: /welcome/<kunci> menampilkan form login lokal.
              Kunci hanya diteruskan ke backend untuk dicocokkan - bukan rahasia FE. */}
          <Route path="/welcome/:gate" element={<Login />} />
          <Route path="/login" element={<Login />} />
        <Route path="/sso/callback" element={<SsoCallback />} />
        <Route path="/google/callback" element={<SsoCallback google />} />
        <Route path="/legal/:doc" element={<Legal />} />
        <Route path="/rilis" element={<Releases />} />

        <Route
          element={
            <ProtectedRoute>
              <Layout />
            </ProtectedRoute>
          }
        >
          <Route path="/" element={<Dashboard />} />
          <Route path="/monitor" element={<Monitor />} />
          <Route path="/jobs" element={<Jobs />} />
          <Route path="/jobs/:id" element={<JobDetail />} />
          <Route path="/storage" element={<Storage />} />
          <Route path="/kelas" element={<Kelas />} />
          <Route path="/kelas/:id" element={<Kelas />} />
          <Route path="/bantuan" element={<Help />} />
          <Route path="/tanya-dokumen" element={<TanyaDokumen />} />
          <Route path="/saran" element={<Feedback />} />
          <Route path="/submit/:source" element={<Submit />} />
          <Route path="/devbox" element={<Devbox />} />
          <Route path="/web" element={<WebApps />} />
          <Route path="/admin/web" element={<AdminWebApps />} />
          <Route path="/templates" element={<Templates />} />
          <Route path="/users" element={<Users />} />
          <Route path="/report" element={<Report />} />
          <Route path="/report/user/:username" element={<UserReportPage />} />
          <Route path="/report/account/:userId" element={<AccountReportPage />} />
          <Route path="/alerts" element={<Alerts />} />
          <Route path="/backup" element={<Backup />} />
          <Route path="/linux-limits" element={<LinuxLimits />} />
          <Route path="/ollama-access" element={<OllamaAccess />} />
          <Route path="/admin-log" element={<AdminAudit />} />
          <Route path="/admin" element={<Admin />} />
          <Route path="/profile" element={<Profile />} />
          <Route path="/minta-akses" element={<AccessRequests />} />
          <Route path="/permintaan-akses" element={<AccessRequests />} />
        </Route>

          <Route path="*" element={<NotFound />} />
        </Routes>
      </Suspense>
    </TransitionProvider>
  )
}
