// Klien API terpusat untuk backend UNISMUH AI Cloud.

import type {
  AccessRequest,
  AssistantDocument,
  AssistantMessage,
  LibraryDoc,
  LibraryList,
  LibrarySource,
  AssistantModelInfo,
  AssistantSource,
  AssistantStatus,
  Capabilities,
  Job,
  MfaEnableResult,
  MfaSetup,
  MfaStatus,
  JobCreate,
  JobLogs,
  JobStatus,
  LintResult,
  LinuxLimitsSnapshot,
  LinuxLimitsUpdate,
  LinuxLimitsWriteResult,
  MonitoringOverview,
  PoolStatus,
  QueueItem,
  ResourceSample,
  SystemSettings,
  SystemSnapshot,
  Token,
  Usage,
  User,
  UserCreateResult,
  UserPolicy,
  UserPolicyUpdate,
  UserRole,
  UserUsage,
  FullReport,
  DiskGrowth,
  VramPocketStatus,
  AdminWebAppsResponse,
  WebApp,
  WebAppCreate,
  WebAppLogs,
  WebAppsResponse,
  WebAppUpdate,
  DiskReport,
  UserReport,
  AccountReport,
  AlertConfig,
  AlertConfigUpdate,
  AlertItem,
  AlertRunResult,
  EmailTestResult,
  InteractiveSession,
  InteractiveSessionAdmin,
  CreateSessionResult,
  InteractiveQueueStatus,
  DevboxStatus,
  DevboxDiskUsage,
  DevboxWebTicket,
  TensorBoardRuns,
  TensorBoardSource,
  TensorBoardStart,
  TensorBoardStatus,
  FileNode,
  InteractiveFile,
  InteractivePushResult,
  WorkspaceOverview,
  WorkspaceDirectoryPage,
  WorkspaceTrash,
  AuditEntry,
  AuditFilter,
  AuditSummary,
  OllamaKey,
  OllamaKeyCreated,
  OllamaActivity,
  OllamaKeyCreate,
  OllamaKeyUpdate,
  BackupStatus,
  BackupTrend,
  MonitoringSummary,
  MonitoringSeries,
  MonitoringMetricsList,
  MonitoringMetricSeries,
  BackupSources,
  OpsAgentStatus,
  OpsEvent,
  OpsEventKind,
  OpsPrecheck,
  OpsRequest,
  OpsRequestDetail,
  RestoreScope,
  RestoreSourceType,
  StorageQuotaRequest,
  StorageQuotaStatus,
  Announcement,
  MaintenanceMode,
  NotificationItem,
  FeedbackItem,
  RiwayatPemakaian,
  GpuMonthly,
  DailyUsagePoint,
  CompletionItem,
  ClassroomSummary,
  ClassroomDetail,
  ClassWorkspace,
  ClassMonitorStudent,
  ClassMonitorEntry,
  ClassMonitorFile,
  ClassMaterial,
  ClassMembersAddResult,
  ClassCandidate,
  ClassMemberRole,
} from './types'

// Base URL backend. Default kosong = relatif (same-origin, saat frontend disajikan
// oleh backend di domain kampus). Untuk deploy frontend terpisah set VITE_API_BASE_URL ke URL
// backend publik, contoh: https://computehub.contoh.com
const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/+$/, '')
const API_PREFIX = `${API_BASE}/api/v1`
const TOKEN_KEY = 'unismuh_token'
export const LOCAL_LOGIN_KEY = 'unismuh_local_login'
const REFRESH_KEY = 'unismuh_refresh'
// OBS-4: bila deploy SAME-ORIGIN + HTTPS, refresh token cukup disimpan di cookie HttpOnly
// oleh backend (tak terbaca JavaScript -> aman dari pencurian via XSS). Untuk cross-origin
// (frontend terpisah) atau HTTP dev, cookie pihak-ketiga bisa diblokir browser -> simpan refresh
// di localStorage sebagai fallback agar sesi tetap bisa diperpanjang (tanpa regresi).
const REFRESH_IN_COOKIE =
  API_BASE === '' && typeof location !== 'undefined' && location.protocol === 'https:'

// ---------------------------------------------------------------- token utils
// SESI PER-TAB (permintaan keamanan): token disimpan di sessionStorage sehingga
// MENUTUP TAB/JENDELA = sesi browser hilang -> wajib login ulang. Refresh (F5)
// di tab yang sama tetap aman. localStorage hanya DIBACA sebagai fallback
// (transisi sesi lama + injeksi state uji otomatis) dan ikut dibersihkan saat
// logout supaya tak ada jejak abadi.
export function getToken(): string | null {
  return sessionStorage.getItem(TOKEN_KEY) ?? localStorage.getItem(TOKEN_KEY)
}
export function setToken(token: string): void {
  sessionStorage.setItem(TOKEN_KEY, token)
}
export function getRefreshToken(): string | null {
  return sessionStorage.getItem(REFRESH_KEY) ?? localStorage.getItem(REFRESH_KEY)
}
// Simpan pasangan token (access + refresh) hasil login / refresh.
export function setSession(t: Token): void {
  sessionStorage.setItem(TOKEN_KEY, t.access_token)
  // Mode cookie HttpOnly (same-origin+HTTPS): JANGAN simpan refresh di storage JS.
  if (t.refresh_token && !REFRESH_IN_COOKIE) sessionStorage.setItem(REFRESH_KEY, t.refresh_token)
}
export function clearToken(): void {
  sessionStorage.removeItem(TOKEN_KEY)
  sessionStorage.removeItem(REFRESH_KEY)
  localStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(REFRESH_KEY)
}

// ---------------------------------------------------------------- SSO Unismuh
// URL untuk MEMULAI login SSO (navigasi penuh, bukan fetch — backend redirect ke Keycloak).
export function ssoLoginUrl(gantiAkun = false): string {
  return `${API_PREFIX}/auth/sso/login${gantiAkun ? '?ganti=1' : ''}`
}

export function googleLoginUrl(): string {
  return `${API_PREFIX}/auth/google/login`
}

// Logout yang JUGA mengakhiri sesi di server SSO. Tanpa ini, login berikutnya
// di komputer yang sama lolos diam-diam sebagai pemakai sebelumnya.
export function ssoLogoutUrl(): string {
  return `${API_PREFIX}/auth/sso/logout`
}
// Mode satu pintu akun kampus; akun lokal terpisah memakai /auth/local/login.
export type SsoStatus = { enabled: boolean; sso_only: boolean }
export async function ssoStatus(): Promise<SsoStatus> {
  try {
    const res = await fetch(`${API_PREFIX}/auth/sso/status`)
    if (!res.ok) return { enabled: false, sso_only: false }
    const data = (await res.json()) as { enabled?: boolean; sso_only?: boolean }
    return { enabled: Boolean(data.enabled), sso_only: Boolean(data.sso_only) }
  } catch {
    return { enabled: false, sso_only: false }
  }
}

// ---------------------------------------------------------------- error type
export class ApiError extends Error {
  status: number
  mfaRequired: boolean
  constructor(status: number, message: string, mfaRequired = false) {
    super(message)
    this.status = status
    this.name = 'ApiError'
    this.mfaRequired = mfaRequired
  }
}

// Event global saat token tidak valid (didengar AuthProvider).
export const UNAUTHORIZED_EVENT = 'auth:unauthorized'

// Kunci sessionStorage berisi ALASAN logout terakhir (mis. sesi diambil alih di
// perangkat lain). Ditampilkan sekali di halaman Login lalu dihapus.
export const LOGOUT_REASON_KEY = 'unismuh_logout_reason'

// Penanda bahwa sesi tab ini dimulai lewat SSO -> saat logout, sesi di server SSO
// ikut diakhiri. Login lokal (pintu admin) tidak perlu itu.
export const SSO_SESSION_KEY = 'unismuh_sso_session'

// --- Silent refresh: tukar refresh token -> access token baru saat access
// kedaluwarsa (HTTP 401). Single-flight: banyak request 401 berbarengan hanya
// memicu SATU panggilan /auth/refresh.
let refreshInFlight: Promise<string | null> | null = null

async function doRefresh(): Promise<string | null> {
  const refresh = getRefreshToken()
  // Cookie refresh HttpOnly hanya boleh dipakai bila TAB INI pernah punya sesi
  // (ada token di sessionStorage). Tanpa syarat ini, tab baru / laptop baru
  // menyala akan di-login-kan diam-diam oleh cookie -> melanggar aturan
  // "tutup tab = wajib login ulang".
  const tabPernahLogin = Boolean(sessionStorage.getItem(TOKEN_KEY))
  if (!refresh && !(REFRESH_IN_COOKIE && tabPernahLogin)) return null
  try {
    const res = await fetch(`${API_PREFIX}/auth/refresh`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include', // kirim cookie refresh HttpOnly (bila ada)
      body: JSON.stringify(refresh ? { refresh_token: refresh } : {}),
    })
    if (!res.ok) return null
    const data = (await res.json()) as Token
    setSession(data)
    return data.access_token
  } catch {
    return null
  }
}

function refreshAccessToken(): Promise<string | null> {
  if (!refreshInFlight) {
    refreshInFlight = doRefresh().finally(() => {
      refreshInFlight = null
    })
  }
  return refreshInFlight
}

// Logout terpusat saat 401 final (refresh gagal/tak ada): bersihkan token,
// simpan alasan untuk ditampilkan di Login, beri tahu AuthProvider.
function failUnauthorized(detail?: string): never {
  clearToken()
  if (detail) {
    try {
      sessionStorage.setItem(LOGOUT_REASON_KEY, detail)
    } catch {
      /* sessionStorage tak tersedia */
    }
  }
  window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
  throw new ApiError(401, detail ?? 'Sesi berakhir. Silakan login kembali.')
}

async function request<T>(
  path: string,
  options: RequestInit = {},
  retry = true,
): Promise<T> {
  const token = getToken()
  const headers = new Headers(options.headers)
  if (token) headers.set('Authorization', `Bearer ${token}`)
  if (options.body && !(options.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }

  const res = await fetch(`${API_PREFIX}${path}`, { ...options, headers })

  if (res.status === 401) {
    // Access token kedaluwarsa -> coba perbarui diam-diam (sekali) lalu ulangi.
    if (retry) {
      const fresh = await refreshAccessToken()
      if (fresh) return request<T>(path, options, false)
    }
    let detail: string | undefined
    try {
      const data = await res.clone().json()
      if (typeof data?.detail === 'string') detail = data.detail
    } catch {
      /* abaikan body non-json */
    }
    failUnauthorized(detail)
  }

  if (!res.ok) {
    let detail = `HTTP ${res.status}`
    try {
      const data = await res.json()
      if (data?.detail) {
        detail =
          typeof data.detail === 'string'
            ? data.detail
            : JSON.stringify(data.detail)
      }
    } catch {
      /* abaikan body non-json */
    }
    throw new ApiError(res.status, detail)
  }

  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

// Ambil BYTE MENTAH (blob) dari endpoint terautentikasi (Authorization header) —
// dipakai untuk pratinjau gambar (dibungkus URL.createObjectURL, bukan <img src=url
// langsung> yang tak bisa kirim header).
async function fetchBlob(path: string): Promise<Blob> {
  const token = getToken()
  const headers = new Headers()
  if (token) headers.set('Authorization', `Bearer ${token}`)
  const res = await fetch(`${API_PREFIX}${path}`, { headers })
  if (res.status === 401) {
    clearToken()
    window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
    throw new ApiError(401, 'Sesi berakhir. Silakan login kembali.')
  }
  if (!res.ok) {
    let detail = `HTTP ${res.status}`
    try {
      const d = await res.json()
      if (d?.detail) detail = typeof d.detail === 'string' ? d.detail : JSON.stringify(d.detail)
    } catch {
      /* noop */
    }
    throw new ApiError(res.status, detail)
  }
  return await res.blob()
}

// ---------------------------------------------------------------- endpoints
function auditQuery(f: AuditFilter): URLSearchParams {
  const q = new URLSearchParams()
  for (const [k, v] of Object.entries(f)) if (v && String(v).trim()) q.set(k, String(v).trim())
  return q
}

export const api = {
  googleStatus(): Promise<{ configured: boolean }> {
    return request('/auth/google/status')
  },
  accessRequests(): Promise<AccessRequest[]> {
    return request('/access-requests')
  },
  requestAccess(reason: string): Promise<AccessRequest> {
    return request('/access-requests', { method: 'POST', body: JSON.stringify({ reason }) })
  },
  decideAccess(id: number, approved: boolean, role?: UserRole, note = ''): Promise<void> {
    return request(`/access-requests/${id}/decision`, {
      method: 'POST', body: JSON.stringify({ approved, role, note }),
    })
  },
  configureLocalAccess(id: number, approved: boolean, role: UserRole): Promise<void> {
    return request(`/access-requests/users/${id}`, {
      method: 'PUT', body: JSON.stringify({ approved, role }),
    })
  },
  // --- auth ---
  // `gate` = kunci pintu login pengelola (diambil dari segmen URL rahasia saat
  // mode satu pintu SSO aktif); dikirim lewat field client_secret form OAuth2.
  async login(email: string, password: string, gate?: string, local = false, otp?: string): Promise<Token> {
    const body = new URLSearchParams({ username: email, password })
    if (gate) body.set('client_secret', gate)
    if (otp) body.set('otp', otp)
    const res = await fetch(`${API_PREFIX}/auth/${local ? 'local/login' : 'login'}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      credentials: 'include', // terima cookie refresh HttpOnly (Set-Cookie)
      body,
    })
    if (!res.ok) {
      let detail = 'Email atau password salah.'
      try {
        const d = await res.json()
        if (d?.detail) detail = d.detail
      } catch {
        /* noop */
      }
      const mfaRequired = res.headers.get('X-MFA-Required') === '1'
      throw new ApiError(res.status, detail, mfaRequired)
    }
    return (await res.json()) as Token
  },

  me(): Promise<User> {
    return request<User>('/auth/me')
  },
  // Sinyal "web sedang terbuka" untuk status Online/Offline di sisi admin & pengajar.
  heartbeat(): Promise<void> {
    return request<void>('/auth/heartbeat', { method: 'POST' })
  },
  // Logout: hapus sesi aktif di server (session_token) -> semua token user gugur.
  logout(): Promise<void> {
    return request<void>('/auth/logout', { method: 'POST', credentials: 'include' })
  },
  changePassword(currentPassword: string, newPassword: string): Promise<void> {
    return request<void>('/auth/change-password', {
      method: 'POST',
      body: JSON.stringify({
        current_password: currentPassword,
        new_password: newPassword,
      }),
    })
  },
  // --- 2FA / TOTP (opt-in) ---
  getMfaStatus(): Promise<MfaStatus> {
    return request<MfaStatus>('/auth/mfa/status')
  },
  mfaSetup(): Promise<MfaSetup> {
    return request<MfaSetup>('/auth/mfa/setup', { method: 'POST' })
  },
  mfaEnable(code: string): Promise<MfaEnableResult> {
    return request<MfaEnableResult>('/auth/mfa/enable', {
      method: 'POST',
      body: JSON.stringify({ code }),
    })
  },
  mfaDisable(password: string, code: string): Promise<void> {
    return request<void>('/auth/mfa/disable', {
      method: 'POST',
      body: JSON.stringify({ password, code }),
    })
  },
  mfaRegenRecovery(password: string, code: string): Promise<MfaEnableResult> {
    return request<MfaEnableResult>('/auth/mfa/recovery-codes', {
      method: 'POST',
      body: JSON.stringify({ password, code }),
    })
  },
  updateAvatar(avatar: string | null): Promise<User> {
    return request<User>('/auth/avatar', {
      method: 'PUT',
      body: JSON.stringify({ avatar }),
    })
  },

  // --- users (admin) ---
  listUsers(): Promise<User[]> {
    return request<User[]>('/users?limit=200')
  },
  createUser(payload: {
    name: string
    email: string
    role: UserRole
    is_local?: boolean
  }): Promise<UserCreateResult> {
    return request<UserCreateResult>('/users', {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  },
  updateUser(
    id: number,
    payload: Partial<{
      name: string
      password: string
      role: UserRole
      is_active: boolean
    }>,
  ): Promise<User> {
    return request<User>(`/users/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    })
  },
  deleteUser(id: number): Promise<void> {
    return request<void>(`/users/${id}`, { method: 'DELETE' })
  },
  resetPassword(id: number): Promise<UserCreateResult> {
    return request<UserCreateResult>(`/users/${id}/reset-password`, {
      method: 'POST',
    })
  },

  // --- jobs ---
  listJobs(params?: {
    status?: JobStatus
    mineOnly?: boolean
    deleted?: boolean
    search?: string
    skip?: number
    limit?: number
  }): Promise<Job[]> {
    const q = new URLSearchParams()
    if (params?.status) q.set('status', params.status)
    q.set('mine_only', String(params?.mineOnly ?? true))
    if (params?.deleted) q.set('deleted', 'true')
    if (params?.search) q.set('search', params.search)
    if (params?.skip) q.set('skip', String(params.skip))
    q.set('limit', String(params?.limit ?? 200))
    return request<Job[]>(`/jobs?${q.toString()}`)
  },
  getJob(id: number): Promise<Job> {
    return request<Job>(`/jobs/${id}`)
  },
  submitJob(payload: JobCreate): Promise<Job> {
    return request<Job>('/jobs', {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  },
  async uploadJob(form: FormData): Promise<Job> {
    // Multipart: jangan set Content-Type (biar browser atur boundary).
    const token = getToken()
    const headers = new Headers()
    if (token) headers.set('Authorization', `Bearer ${token}`)
    const res = await fetch(`${API_PREFIX}/jobs/upload`, {
      method: 'POST',
      headers,
      body: form,
    })
    if (res.status === 401) {
      clearToken()
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
      throw new ApiError(401, 'Sesi berakhir. Silakan login kembali.')
    }
    if (!res.ok) {
      let detail = `HTTP ${res.status}`
      try {
        const d = await res.json()
        if (d?.detail) {
          detail = typeof d.detail === 'string' ? d.detail : JSON.stringify(d.detail)
        }
      } catch {
        /* noop */
      }
      throw new ApiError(res.status, detail)
    }
    return (await res.json()) as Job
  },
  async initFolderJob(meta: {
    name?: string
    device: string
    python_version?: string
    command?: string
    time_limit_seconds?: number
    requested_gpu_memory_mb?: number
    auto_install?: boolean
    scheduled_at?: string
    multi_gpu?: boolean
  }): Promise<{ token: string; max_bytes: number }> {
    return request<{ token: string; max_bytes: number }>('/jobs/folder/init', {
      method: 'POST',
      body: JSON.stringify(meta),
    })
  },
  async uploadFolderChunk(
    token: string,
    path: string,
    first: boolean,
    blob: Blob,
  ): Promise<{ received: number }> {
    // Raw octet-stream (tanpa multipart) -> overhead 0, tiap chunk kecil lolos batas nginx.
    const t = getToken()
    const headers = new Headers()
    headers.set('Content-Type', 'application/octet-stream')
    if (t) headers.set('Authorization', `Bearer ${t}`)
    const q = new URLSearchParams({ path, first: first ? '1' : '0' })
    const res = await fetch(`${API_PREFIX}/jobs/folder/${token}/chunk?${q.toString()}`, {
      method: 'POST',
      headers,
      body: blob,
    })
    if (res.status === 401) {
      clearToken()
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
      throw new ApiError(401, 'Sesi berakhir. Silakan login kembali.')
    }
    if (!res.ok) {
      let detail = `HTTP ${res.status}`
      try {
        const d = await res.json()
        if (d?.detail) detail = typeof d.detail === 'string' ? d.detail : JSON.stringify(d.detail)
      } catch {
        /* noop */
      }
      throw new ApiError(res.status, detail)
    }
    return (await res.json()) as { received: number }
  },
  async finalizeFolderJob(token: string): Promise<Job> {
    return request<Job>(`/jobs/folder/${token}/finalize`, { method: 'POST' })
  },
  getQueue(): Promise<QueueItem[]> {
    return request<QueueItem[]>('/jobs/queue')
  },
  getPools(): Promise<PoolStatus> {
    return request<PoolStatus>('/jobs/pools')
  },
  lint(code: string, prefix = ''): Promise<LintResult> {
    return request<LintResult>('/lint', {
      method: 'POST',
      body: JSON.stringify({ code, prefix }),
    })
  },

  complete(code: string, line: number, column: number): Promise<{ items: CompletionItem[] }> {
    return request<{ items: CompletionItem[] }>('/lint/complete', {
      method: 'POST',
      body: JSON.stringify({ code, line, column }),
    })
  },

  getAnnouncement(): Promise<Announcement> {
    return request<Announcement>('/system/announcement')
  },

  listNotifications(): Promise<NotificationItem[]> {
    return request<NotificationItem[]>('/notifications')
  },

  markNotificationRead(id: number): Promise<void> {
    return request<void>(`/notifications/${id}/read`, { method: 'POST' })
  },

  markAllNotificationsRead(): Promise<void> {
    return request<void>('/notifications/read-all', { method: 'POST' })
  },

  // --- Ruang Kelas ---
  listClassrooms(scope: 'mine' | 'all' = 'mine'): Promise<ClassroomSummary[]> {
    return request<ClassroomSummary[]>(`/classrooms?scope=${scope}`)
  },
  createClassroom(name: string, description: string): Promise<ClassroomDetail> {
    return request<ClassroomDetail>('/classrooms', {
      method: 'POST',
      body: JSON.stringify({ name, description }),
    })
  },
  joinClassroom(code: string): Promise<ClassroomSummary> {
    return request<ClassroomSummary>('/classrooms/join', {
      method: 'POST',
      body: JSON.stringify({ code }),
    })
  },
  getClassroom(id: number): Promise<ClassroomDetail> {
    return request<ClassroomDetail>(`/classrooms/${id}`)
  },
  updateClassroom(
    id: number,
    patch: Partial<{ name: string; description: string; join_enabled: boolean; archived: boolean }>,
  ): Promise<ClassroomDetail> {
    return request<ClassroomDetail>(`/classrooms/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(patch),
    })
  },
  setClassGpuBonus(
    id: number,
    body: { seconds: number; start?: string | null; end?: string | null },
  ): Promise<ClassroomDetail> {
    return request<ClassroomDetail>(`/classrooms/${id}/gpu-bonus`, {
      method: 'PUT',
      body: JSON.stringify(body),
    })
  },
  regenerateClassCode(id: number): Promise<ClassroomDetail> {
    return request<ClassroomDetail>(`/classrooms/${id}/code`, { method: 'POST' })
  },
  deleteClassroom(id: number): Promise<void> {
    return request<void>(`/classrooms/${id}`, { method: 'DELETE' })
  },
  leaveClassroom(id: number): Promise<void> {
    return request<void>(`/classrooms/${id}/leave`, { method: 'POST' })
  },
  searchClassCandidates(id: number, q: string): Promise<ClassCandidate[]> {
    return request<ClassCandidate[]>(`/classrooms/${id}/candidates?q=${encodeURIComponent(q)}`)
  },
  addClassMembers(
    id: number,
    body: { identifiers?: string[]; user_ids?: number[]; role: ClassMemberRole },
  ): Promise<ClassMembersAddResult> {
    return request<ClassMembersAddResult>(`/classrooms/${id}/members`, {
      method: 'POST',
      body: JSON.stringify(body),
    })
  },
  setClassMemberRole(id: number, userId: number, role: ClassMemberRole): Promise<ClassroomDetail> {
    return request<ClassroomDetail>(`/classrooms/${id}/members/${userId}`, {
      method: 'PATCH',
      body: JSON.stringify({ role }),
    })
  },
  removeClassMember(id: number, userId: number): Promise<void> {
    return request<void>(`/classrooms/${id}/members/${userId}`, { method: 'DELETE' })
  },
  getClassWorkspace(id: number): Promise<ClassWorkspace> {
    return request<ClassWorkspace>(`/classrooms/${id}/workspace`)
  },
  monitorClass(id: number): Promise<ClassMonitorStudent[]> {
    return request<ClassMonitorStudent[]>(`/classrooms/${id}/monitor`)
  },
  monitorClassTree(id: number, userId: number, path: string): Promise<ClassMonitorEntry[]> {
    return request<ClassMonitorEntry[]>(
      `/classrooms/${id}/monitor/${userId}/tree?path=${encodeURIComponent(path)}`,
    )
  },
  monitorClassFile(id: number, userId: number, path: string): Promise<ClassMonitorFile> {
    return request<ClassMonitorFile>(
      `/classrooms/${id}/monitor/${userId}/file?path=${encodeURIComponent(path)}`,
    )
  },
  listClassMaterials(id: number): Promise<ClassMaterial[]> {
    return request<ClassMaterial[]>(`/classrooms/${id}/materials`)
  },
  shareClassMaterial(
    id: number,
    body: { path: string; title: string; description: string },
  ): Promise<ClassMaterial> {
    return request<ClassMaterial>(`/classrooms/${id}/materials`, {
      method: 'POST',
      body: JSON.stringify(body),
    })
  },
  deleteClassMaterial(id: number, materialId: number): Promise<void> {
    return request<void>(`/classrooms/${id}/materials/${materialId}`, { method: 'DELETE' })
  },
  copyClassMaterial(id: number, materialId: number): Promise<{ path: string; material: ClassMaterial }> {
    return request<{ path: string; material: ClassMaterial }>(
      `/classrooms/${id}/materials/${materialId}/copy`,
      { method: 'POST' },
    )
  },

  // --- saran/masukan (menu Saran) ---
  createFeedback(category: string, message: string): Promise<FeedbackItem> {
    return request<FeedbackItem>('/feedback', {
      method: 'POST',
      body: JSON.stringify({ category, message }),
    })
  },
  listMyFeedback(): Promise<FeedbackItem[]> {
    return request<FeedbackItem[]>('/feedback/mine')
  },
  listAllFeedback(): Promise<FeedbackItem[]> {
    return request<FeedbackItem[]>('/feedback')
  },
  updateFeedbackStatus(id: number, status: string): Promise<FeedbackItem> {
    return request<FeedbackItem>(`/feedback/${id}`, {
      method: 'PATCH',
      body: JSON.stringify({ status }),
    })
  },
  deleteFeedback(id: number): Promise<void> {
    return request<void>(`/feedback/${id}`, { method: 'DELETE' })
  },

  getDailyUsage(days = 14, scope: 'me' | 'platform' = 'me'): Promise<DailyUsagePoint[]> {
    return request<DailyUsagePoint[]>(`/jobs/usage/daily?days=${days}&scope=${scope}`)
  },

  // --- asisten AI notebook (chat ala Copilot, provider OpenAI-compatible) ---
  assistantStatus(): Promise<AssistantStatus> {
    return request<AssistantStatus>('/assistant/status')
  },
  // Stream jawaban asisten (SSE). Panggil onDelta tiap potongan teks tiba.
  // Ekstrak teks dokumen (PDF/DOCX/PPTX/XLSX/...) untuk dilampirkan ke chat.
  async assistantExtract(file: File): Promise<AssistantDocument> {
    const form = new FormData()
    form.append('file', file)
    return request<AssistantDocument>('/assistant/extract', { method: 'POST', body: form })
  },
  async assistantChatStream(
    body: {
      messages: AssistantMessage[]
      notebook_context?: string
      cell_code?: string
      python_version?: string
      web_search?: boolean
    },
    onDelta: (text: string) => void,
    signal?: AbortSignal,
    onEvent?: (ev: { status?: string; sources?: AssistantSource[] }) => void,
  ): Promise<void> {
    const token = getToken()
    const headers = new Headers()
    headers.set('Content-Type', 'application/json')
    if (token) headers.set('Authorization', `Bearer ${token}`)
    const res = await fetch(`${API_PREFIX}/assistant/chat`, {
      method: 'POST',
      headers,
      body: JSON.stringify(body),
      signal,
    })
    if (res.status === 401) {
      clearToken()
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
      throw new ApiError(401, 'Sesi berakhir. Silakan login kembali.')
    }
    if (!res.ok || !res.body) {
      throw new ApiError(res.status, `HTTP ${res.status}`)
    }
    const reader = res.body.getReader()
    const decoder = new TextDecoder()
    let buf = ''
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      buf += decoder.decode(value, { stream: true })
      let idx: number
      while ((idx = buf.indexOf('\n\n')) !== -1) {
        const rawEvent = buf.slice(0, idx)
        buf = buf.slice(idx + 2)
        const dataLine = rawEvent.split('\n').find((l) => l.startsWith('data:'))
        if (!dataLine) continue
        const data = dataLine.slice(5).trim()
        if (data === '[DONE]') return
        try {
          const obj = JSON.parse(data) as {
            delta?: string
            status?: string
            sources?: AssistantSource[]
          }
          if (obj.delta) onDelta(obj.delta)
          if (onEvent && (obj.status !== undefined || obj.sources !== undefined)) {
            onEvent({ status: obj.status, sources: obj.sources })
          }
        } catch {
          /* abaikan baris yang belum lengkap */
        }
      }
    }
  },
  getUsage(): Promise<Usage> {
    return request<Usage>('/jobs/usage')
  },

  // --- Tanya Dokumen (pustaka dokumen pribadi + chat RAG) ---
  libraryList(): Promise<LibraryList> {
    return request<LibraryList>('/assistant/library')
  },
  libraryDelete(id: number): Promise<void> {
    return request<void>(`/assistant/library/${id}`, { method: 'DELETE' })
  },
  libraryReindex(id: number): Promise<void> {
    return request<void>(`/assistant/library/${id}/reindex`, { method: 'POST' })
  },
  libraryDownload(id: number): Promise<Blob> {
    return fetchBlob(`/assistant/library/${id}/file`)
  },
  // Unggah bertahap (potongan 8 MB, tahan batas body proxy). onProgress(0..1).
  async libraryUpload(
    file: File,
    onProgress?: (frac: number) => void,
    signal?: AbortSignal,
  ): Promise<LibraryDoc> {
    const CHUNK = 8 * 1024 * 1024
    const bytes = new Uint8Array(16)
    crypto.getRandomValues(bytes)
    const uploadId = Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')
    const total = Math.max(1, Math.ceil(file.size / CHUNK))
    let result: LibraryDoc | null = null
    for (let i = 0; i < total; i++) {
      const token = getToken()
      const headers = new Headers()
      headers.set('Content-Type', 'application/octet-stream')
      if (token) headers.set('Authorization', `Bearer ${token}`)
      const q = new URLSearchParams({
        upload_id: uploadId,
        name: file.name,
        first: i === 0 ? '1' : '0',
        last: i === total - 1 ? '1' : '0',
      })
      const res = await fetch(`${API_PREFIX}/assistant/library/upload?${q.toString()}`, {
        method: 'POST',
        headers,
        body: file.slice(i * CHUNK, (i + 1) * CHUNK),
        signal,
      })
      if (res.status === 401) {
        clearToken()
        window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
        throw new ApiError(401, 'Sesi berakhir. Silakan login kembali.')
      }
      if (!res.ok) {
        let detail = `HTTP ${res.status}`
        try {
          const d = await res.json()
          if (d?.detail) detail = typeof d.detail === 'string' ? d.detail : JSON.stringify(d.detail)
        } catch {
          /* noop */
        }
        throw new ApiError(res.status, detail)
      }
      const body = await res.json()
      if (i === total - 1) result = body as LibraryDoc
      onProgress?.((i + 1) / total)
    }
    return result as LibraryDoc
  },
  async libraryChatStream(
    body: { messages: AssistantMessage[]; doc_ids?: number[] | null },
    onDelta: (text: string) => void,
    signal?: AbortSignal,
    onEvent?: (ev: { status?: string; doc_sources?: LibrarySource[] }) => void,
  ): Promise<void> {
    const token = getToken()
    const headers = new Headers()
    headers.set('Content-Type', 'application/json')
    if (token) headers.set('Authorization', `Bearer ${token}`)
    const res = await fetch(`${API_PREFIX}/assistant/library/chat`, {
      method: 'POST',
      headers,
      body: JSON.stringify(body),
      signal,
    })
    if (res.status === 401) {
      clearToken()
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
      throw new ApiError(401, 'Sesi berakhir. Silakan login kembali.')
    }
    if (!res.ok || !res.body) {
      let detail = `HTTP ${res.status}`
      try {
        const d = await res.json()
        if (d?.detail) detail = typeof d.detail === 'string' ? d.detail : JSON.stringify(d.detail)
      } catch {
        /* noop */
      }
      throw new ApiError(res.status, detail)
    }
    const reader = res.body.getReader()
    const decoder = new TextDecoder()
    let buf = ''
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      buf += decoder.decode(value, { stream: true })
      let idx: number
      while ((idx = buf.indexOf('\n\n')) !== -1) {
        const rawEvent = buf.slice(0, idx)
        buf = buf.slice(idx + 2)
        const dataLine = rawEvent.split('\n').find((l) => l.startsWith('data:'))
        if (!dataLine) continue
        const data = dataLine.slice(5).trim()
        if (data === '[DONE]') return
        try {
          const obj = JSON.parse(data) as {
            delta?: string
            status?: string
            doc_sources?: LibrarySource[]
          }
          if (obj.delta) onDelta(obj.delta)
          if (onEvent && (obj.status !== undefined || obj.doc_sources !== undefined)) {
            onEvent({ status: obj.status, doc_sources: obj.doc_sources })
          }
        } catch {
          /* abaikan baris yang belum lengkap */
        }
      }
    }
  },
  // Asisten PANDUAN (halaman Bantuan) — sandbox topik cara pakai platform.
  async helpChatStream(
    messages: AssistantMessage[],
    onDelta: (text: string) => void,
    signal?: AbortSignal,
  ): Promise<void> {
    const token = getToken()
    const headers = new Headers()
    headers.set('Content-Type', 'application/json')
    if (token) headers.set('Authorization', `Bearer ${token}`)
    const res = await fetch(`${API_PREFIX}/assistant/help`, {
      method: 'POST',
      headers,
      body: JSON.stringify({ messages }),
      signal,
    })
    if (res.status === 401) {
      clearToken()
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
      throw new ApiError(401, 'Sesi berakhir. Silakan login kembali.')
    }
    if (!res.ok || !res.body) {
      throw new ApiError(res.status, `HTTP ${res.status}`)
    }
    const reader = res.body.getReader()
    const decoder = new TextDecoder()
    let buf = ''
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      buf += decoder.decode(value, { stream: true })
      let idx: number
      while ((idx = buf.indexOf('\n\n')) !== -1) {
        const rawEvent = buf.slice(0, idx)
        buf = buf.slice(idx + 2)
        const dataLine = rawEvent.split('\n').find((l) => l.startsWith('data:'))
        if (!dataLine) continue
        const data = dataLine.slice(5).trim()
        if (data === '[DONE]') return
        try {
          const obj = JSON.parse(data) as { delta?: string }
          if (obj.delta) onDelta(obj.delta)
        } catch {
          /* abaikan baris yang belum lengkap */
        }
      }
    }
  },
  cancelJob(id: number): Promise<Job> {
    return request<Job>(`/jobs/${id}/cancel`, { method: 'POST' })
  },
  deleteJob(id: number): Promise<void> {
    return request<void>(`/jobs/${id}`, { method: 'DELETE' })
  },
  restoreJob(id: number): Promise<Job> {
    return request<Job>(`/jobs/${id}/restore`, { method: 'POST' })
  },
  purgeJob(id: number): Promise<void> {
    return request<void>(`/jobs/${id}/purge`, { method: 'DELETE' })
  },
  rerunJob(id: number): Promise<Job> {
    return request<Job>(`/jobs/${id}/rerun`, { method: 'POST' })
  },
  jobFiles(id: number): Promise<{ tree: FileNode }> {
    return request<{ tree: FileNode }>(`/jobs/${id}/files`)
  },
  jobReadFile(id: number, path: string): Promise<InteractiveFile> {
    return request<InteractiveFile>(`/jobs/${id}/file?path=${encodeURIComponent(path)}`)
  },
  // Byte mentah file project job (pratinjau gambar). Kembalikan Blob.
  jobReadFileRaw(id: number, path: string): Promise<Blob> {
    return fetchBlob(`/jobs/${id}/raw?path=${encodeURIComponent(path)}`)
  },
  jobWriteFile(id: number, path: string, content: string): Promise<{ tree: FileNode }> {
    return request<{ tree: FileNode }>(`/jobs/${id}/file`, {
      method: 'PUT',
      body: JSON.stringify({ path, content }),
    })
  },
  jobMkdir(id: number, path: string): Promise<{ tree: FileNode }> {
    return request<{ tree: FileNode }>(`/jobs/${id}/mkdir`, {
      method: 'POST',
      body: JSON.stringify({ path }),
    })
  },
  jobRenameItem(id: number, path: string, newPath: string): Promise<{ tree: FileNode }> {
    return request<{ tree: FileNode }>(`/jobs/${id}/rename`, {
      method: 'POST',
      body: JSON.stringify({ path, new_path: newPath }),
    })
  },
  jobDeleteItem(id: number, path: string): Promise<{ tree: FileNode }> {
    return request<{ tree: FileNode }>(`/jobs/${id}/item?path=${encodeURIComponent(path)}`, {
      method: 'DELETE',
    })
  },
  getJobLogs(id: number, tail = 300): Promise<JobLogs> {
    return request<JobLogs>(`/jobs/${id}/logs?tail=${tail}`)
  },
  getJobSamples(id: number, limit = 200): Promise<ResourceSample[]> {
    return request<ResourceSample[]>(`/jobs/${id}/samples?limit=${limit}`)
  },
  async downloadNotebook(id: number): Promise<Blob> {
    const token = getToken()
    const headers = new Headers()
    if (token) headers.set('Authorization', `Bearer ${token}`)
    const res = await fetch(`${API_PREFIX}/jobs/${id}/notebook`, { headers })
    if (!res.ok) {
      let detail = `HTTP ${res.status}`
      try {
        const d = await res.json()
        if (d?.detail) detail = typeof d.detail === 'string' ? d.detail : JSON.stringify(d.detail)
      } catch {
        /* noop */
      }
      throw new ApiError(res.status, detail)
    }
    return await res.blob()
  },

  async downloadOutput(id: number): Promise<Blob> {
    const token = getToken()
    const headers = new Headers()
    if (token) headers.set('Authorization', `Bearer ${token}`)
    const res = await fetch(`${API_PREFIX}/jobs/${id}/output`, { headers })
    if (!res.ok) {
      let detail = `HTTP ${res.status}`
      try {
        const d = await res.json()
        if (d?.detail) detail = typeof d.detail === 'string' ? d.detail : JSON.stringify(d.detail)
      } catch {
        /* noop */
      }
      throw new ApiError(res.status, detail)
    }
    return await res.blob()
  },

  // --- sesi interaktif (notebook ala Colab, kernel hidup di GPU) ---
  createInteractiveSession(
    source = 'paste',
    ticketId?: string,
    pythonVersion?: string,
  ): Promise<CreateSessionResult> {
    const params = new URLSearchParams({ source })
    if (ticketId) params.set('ticket_id', ticketId)
    if (pythonVersion) params.set('python_version', pythonVersion)
    return request<CreateSessionResult>(`/interactive/sessions?${params.toString()}`, {
      method: 'POST',
    })
  },
  getInteractiveQueue(): Promise<InteractiveQueueStatus> {
    return request<InteractiveQueueStatus>('/interactive/queue')
  },
  leaveInteractiveQueue(): Promise<void> {
    return request<void>('/interactive/queue/leave', { method: 'POST' })
  },

  // --- devbox: ngoding di VS Code sendiri, sumber daya dari server ---
  getDevbox(): Promise<DevboxStatus> {
    return request<DevboxStatus>('/devbox')
  },
  startDevbox(gpu?: boolean): Promise<DevboxStatus> {
    // Tanpa argumen = biarkan server memilih (GPU bila tersedia, selain itu CPU).
    const q = gpu === undefined ? '' : `?gpu=${gpu ? 'true' : 'false'}`
    return request<DevboxStatus>(`/devbox/start${q}`, {
      method: 'POST',
    })
  },
  stopDevbox(): Promise<void> {
    return request<void>('/devbox/stop', { method: 'POST' })
  },
  resetDevbox(): Promise<void> {
    return request<void>('/devbox', { method: 'DELETE' })
  },
  /** URL sekali-pakai untuk membuka VS Code di browser lewat domain kampus. */
  devboxWebTicket(): Promise<DevboxWebTicket> {
    return request<DevboxWebTicket>('/devbox/web-ticket', { method: 'POST' })
  },
  tensorboardStatus(): Promise<TensorBoardStatus> {
    return request<TensorBoardStatus>('/tensorboard/status')
  },
  tensorboardRuns(source: TensorBoardSource, jobId?: number, path = ''): Promise<TensorBoardRuns> {
    const q = new URLSearchParams({ source, path })
    if (jobId != null) q.set('job_id', String(jobId))
    return request<TensorBoardRuns>(`/tensorboard/runs?${q}`)
  },
  /** Nyalakan (atau pakai ulang) TensorBoard milik user; balikan memuat URL tiket sekali-pakai. */
  tensorboardStart(source: TensorBoardSource, jobId?: number, path = ''): Promise<TensorBoardStart> {
    return request<TensorBoardStart>('/tensorboard/start', {
      method: 'POST',
      body: JSON.stringify({ source, job_id: jobId ?? null, path }),
    })
  },
  tensorboardTicket(): Promise<{ ticket_url: string }> {
    return request<{ ticket_url: string }>('/tensorboard/ticket', { method: 'POST' })
  },
  tensorboardStop(): Promise<void> {
    return request<void>('/tensorboard/stop', { method: 'POST' })
  },
  /** Siapkan tunnel Microsoft (VS Code Desktop) — opsional. */
  startDevboxTunnel(): Promise<DevboxStatus> {
    return request<DevboxStatus>('/devbox/tunnel/start', { method: 'POST' })
  },
  /** Pemasang VS Code Desktop (berisi kunci + konfigurasi milik user yang login). */
  downloadDevboxSetup(os: 'windows' | 'unix'): Promise<Blob> {
    return fetchBlob(`/devbox/desktop-setup?os_name=${os}`)
  },
  /** Terbitkan kunci SSH baru (laptop lama kehilangan akses). */
  rotateDevboxKey(): Promise<void> {
    return request<void>('/devbox/desktop-key/rotate', { method: 'POST' })
  },
  listDevboxes(): Promise<DevboxStatus[]> {
    return request<DevboxStatus[]>('/devbox/all')
  },
  stopUserDevbox(userId: number): Promise<void> {
    return request<void>(`/devbox/${userId}/stop`, { method: 'POST' })
  },
  /** Izin admin: devbox user tetap menyala `hours` jam (putus/menganggur/umur maks ditunda). */
  holdUserDevbox(userId: number, hours: number): Promise<DevboxStatus> {
    return request<DevboxStatus>(`/devbox/${userId}/hold`, {
      method: 'PUT',
      body: JSON.stringify({ hours }),
    })
  },
  releaseUserDevboxHold(userId: number): Promise<DevboxStatus> {
    return request<DevboxStatus>(`/devbox/${userId}/hold`, { method: 'DELETE' })
  },
  devboxDisk(): Promise<DevboxDiskUsage> {
    return request<DevboxDiskUsage>('/devbox/disk')
  },
  restartInteractiveSession(id: string): Promise<InteractiveSession> {
    return request<InteractiveSession>(`/interactive/sessions/${id}/restart`, {
      method: 'POST',
    })
  },
  interruptInteractiveSession(id: string): Promise<{ ok: boolean }> {
    return request<{ ok: boolean }>(`/interactive/sessions/${id}/interrupt`, {
      method: 'POST',
    })
  },
  deleteInteractiveSession(id: string): Promise<void> {
    return request<void>(`/interactive/sessions/${id}`, { method: 'DELETE' })
  },
  shutdownMyInteractiveSessions(): Promise<void> {
    return request<void>('/interactive/sessions/shutdown-mine', { method: 'POST' })
  },
  interactiveWsUrl(sessionId: string): string {
    const token = getToken() ?? ''
    let origin: string
    if (API_BASE) {
      origin = API_BASE.replace(/^http/, 'ws')
    } else {
      origin =
        (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host
    }
    return `${origin}/api/v1/interactive/ws/${sessionId}?token=${encodeURIComponent(token)}`
  },
  // Terminal web di dalam container kernel sesi (xterm.js <-> docker exec).
  interactiveTerminalWsUrl(sessionId: string): string {
    const token = getToken() ?? ''
    let origin: string
    if (API_BASE) {
      origin = API_BASE.replace(/^http/, 'ws')
    } else {
      origin =
        (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host
    }
    return `${origin}/api/v1/interactive/ws/${sessionId}/terminal?token=${encodeURIComponent(token)}`
  },

  // --- project sesi interaktif (zip/github + file explorer) ---
  async uploadInteractiveZip(id: string, file: File): Promise<{ tree: FileNode }> {
    // Multipart: jangan set Content-Type (biar browser atur boundary).
    const token = getToken()
    const headers = new Headers()
    if (token) headers.set('Authorization', `Bearer ${token}`)
    const form = new FormData()
    form.append('file', file)
    const res = await fetch(
      `${API_PREFIX}/interactive/sessions/${id}/upload`,
      { method: 'POST', headers, body: form },
    )
    if (res.status === 401) {
      clearToken()
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
      throw new ApiError(401, 'Sesi berakhir. Silakan login kembali.')
    }
    if (!res.ok) {
      let detail = `HTTP ${res.status}`
      try {
        const d = await res.json()
        if (d?.detail) detail = typeof d.detail === 'string' ? d.detail : JSON.stringify(d.detail)
      } catch {
        /* noop */
      }
      throw new ApiError(res.status, detail)
    }
    return (await res.json()) as { tree: FileNode }
  },
  async uploadInteractiveFolderChunk(
    id: string,
    path: string,
    first: boolean,
    reset: boolean,
    blob: Blob,
  ): Promise<void> {
    // Raw octet-stream chunk (tahan batas body nginx). reset=1 di awal upload folder.
    const token = getToken()
    const headers = new Headers()
    headers.set('Content-Type', 'application/octet-stream')
    if (token) headers.set('Authorization', `Bearer ${token}`)
    const q = new URLSearchParams({
      path,
      first: first ? '1' : '0',
      reset: reset ? '1' : '0',
    })
    const res = await fetch(
      `${API_PREFIX}/interactive/sessions/${id}/folder/chunk?${q.toString()}`,
      { method: 'POST', headers, body: blob },
    )
    if (res.status === 401) {
      clearToken()
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
      throw new ApiError(401, 'Sesi berakhir. Silakan login kembali.')
    }
    if (!res.ok) {
      let detail = `HTTP ${res.status}`
      try {
        const d = await res.json()
        if (d?.detail) detail = typeof d.detail === 'string' ? d.detail : JSON.stringify(d.detail)
      } catch {
        /* noop */
      }
      throw new ApiError(res.status, detail)
    }
  },
  finalizeInteractiveFolder(id: string): Promise<{ tree: FileNode; cwd?: string }> {
    return request<{ tree: FileNode; cwd?: string }>(
      `/interactive/sessions/${id}/folder/finalize`,
      { method: 'POST' },
    )
  },
  cloneInteractiveRepo(
    id: string,
    url: string,
    ref?: string,
  ): Promise<{ tree: FileNode; cwd?: string }> {
    return request<{ tree: FileNode; cwd?: string }>(
      `/interactive/sessions/${id}/clone`,
      { method: 'POST', body: JSON.stringify({ url, ref: ref || null }) },
    )
  },
  listInteractiveFiles(id: string): Promise<{ tree: FileNode; cwd?: string }> {
    return request<{ tree: FileNode; cwd?: string }>(`/interactive/sessions/${id}/files`)
  },
  // Unggah berkas ke folder MANA PUN di project sesi (tidak menimpa project).
  async importInteractiveChunk(
    id: string,
    path: string,
    first: boolean,
    blob: Blob,
  ): Promise<void> {
    const token = getToken()
    const headers = new Headers()
    headers.set('Content-Type', 'application/octet-stream')
    if (token) headers.set('Authorization', `Bearer ${token}`)
    const q = new URLSearchParams({ path, first: first ? '1' : '0' })
    const res = await fetch(
      `${API_PREFIX}/interactive/sessions/${id}/import/chunk?${q.toString()}`,
      { method: 'POST', headers, body: blob },
    )
    if (res.status === 401) {
      clearToken()
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
      throw new ApiError(401, 'Sesi berakhir. Silakan login kembali.')
    }
    if (!res.ok) {
      let detail = `HTTP ${res.status}`
      try {
        const d = await res.json()
        if (d?.detail) detail = typeof d.detail === 'string' ? d.detail : JSON.stringify(d.detail)
      } catch {
        /* noop */
      }
      throw new ApiError(res.status, detail)
    }
  },
  readInteractiveFile(id: string, path: string): Promise<InteractiveFile> {
    return request<InteractiveFile>(
      `/interactive/sessions/${id}/file?path=${encodeURIComponent(path)}`,
    )
  },
  // Byte mentah file project sesi interaktif (pratinjau gambar). Kembalikan Blob.
  readInteractiveFileRaw(id: string, path: string): Promise<Blob> {
    return fetchBlob(
      `/interactive/sessions/${id}/raw?path=${encodeURIComponent(path)}`,
    )
  },
  writeInteractiveFile(
    id: string,
    path: string,
    content: string,
  ): Promise<{ tree: FileNode }> {
    return request<{ tree: FileNode }>(`/interactive/sessions/${id}/file`, {
      method: 'PUT',
      body: JSON.stringify({ path, content }),
    })
  },
  mkdirInteractive(id: string, path: string): Promise<{ tree: FileNode }> {
    return request<{ tree: FileNode }>(`/interactive/sessions/${id}/mkdir`, {
      method: 'POST',
      body: JSON.stringify({ path }),
    })
  },
  renameInteractive(id: string, path: string, newPath: string): Promise<{ tree: FileNode }> {
    return request<{ tree: FileNode }>(`/interactive/sessions/${id}/rename`, {
      method: 'POST',
      body: JSON.stringify({ path, new_path: newPath }),
    })
  },
  deleteInteractiveItem(id: string, path: string): Promise<{ tree: FileNode }> {
    return request<{ tree: FileNode }>(
      `/interactive/sessions/${id}/item?path=${encodeURIComponent(path)}`,
      { method: 'DELETE' },
    )
  },

  // --- workspace persisten per-user (/persist) ala Colab Drive ---
  getWorkspace(): Promise<WorkspaceOverview> {
    return request<WorkspaceOverview>('/interactive/workspace')
  },
  getStorageQuota(): Promise<StorageQuotaStatus> {
    return request<StorageQuotaStatus>('/interactive/workspace/quota')
  },
  requestStorageQuota(requestedMb: number, reason: string): Promise<StorageQuotaRequest> {
    return request<StorageQuotaRequest>('/interactive/workspace/quota-request', {
      method: 'POST',
      body: JSON.stringify({ requested_mb: requestedMb, reason }),
    })
  },
  listStorageRequests(status: 'pending' | 'approved' | 'rejected' | 'all' = 'pending', limit = 100): Promise<StorageQuotaRequest[]> {
    return request<StorageQuotaRequest[]>(`/admin/storage-requests?status_filter=${status}&limit=${limit}`)
  },
  approveStorageRequest(id: number, grantedMb: number, note = ''): Promise<StorageQuotaRequest> {
    return request<StorageQuotaRequest>(`/admin/storage-requests/${id}/approve`, {
      method: 'POST',
      body: JSON.stringify({ granted_mb: grantedMb, note }),
    })
  },
  rejectStorageRequest(id: number, note: string): Promise<StorageQuotaRequest> {
    return request<StorageQuotaRequest>(`/admin/storage-requests/${id}/reject`, {
      method: 'POST',
      body: JSON.stringify({ note }),
    })
  },
  listWorkspaceDirectory(path = '', offset = 0): Promise<WorkspaceDirectoryPage> {
    const query = new URLSearchParams({ path, offset: String(offset) })
    return request<WorkspaceDirectoryPage>(`/interactive/workspace/directory?${query}`)
  },
  readWorkspaceFile(path: string): Promise<InteractiveFile> {
    return request<InteractiveFile>(
      `/interactive/workspace/file?path=${encodeURIComponent(path)}`,
    )
  },
  saveWorkspaceFile(
    path: string,
    content: string,
  ): Promise<{ path: string; size: number }> {
    return request<{ path: string; size: number }>('/interactive/workspace/file', {
      method: 'PUT',
      body: JSON.stringify({ path, content }),
    })
  },
  deleteWorkspaceFile(path: string): Promise<void> {
    return request<void>(
      `/interactive/workspace/file?path=${encodeURIComponent(path)}`,
      { method: 'DELETE' },
    )
  },
  renameWorkspaceEntry(path: string, name: string): Promise<{ path: string; name: string }> {
    return request<{ path: string; name: string }>('/interactive/workspace/rename', {
      method: 'POST',
      body: JSON.stringify({ path, name }),
    })
  },
  mkdirWorkspace(path: string): Promise<{ path: string }> {
    return request<{ path: string }>('/interactive/workspace/mkdir', {
      method: 'POST',
      body: JSON.stringify({ path }),
    })
  },
  moveWorkspaceEntry(path: string, destDir: string): Promise<{ path: string; name: string }> {
    return request<{ path: string; name: string }>('/interactive/workspace/move', {
      method: 'POST',
      body: JSON.stringify({ path, dest_dir: destDir }),
    })
  },
  getWorkspaceTrash(): Promise<WorkspaceTrash> {
    return request<WorkspaceTrash>('/interactive/workspace/trash')
  },
  restoreWorkspaceTrash(token: string): Promise<{ path: string; name: string }> {
    return request<{ path: string; name: string }>('/interactive/workspace/trash/restore', {
      method: 'POST',
      body: JSON.stringify({ token }),
    })
  },
  /** Hapus permanen 1 item (token) atau kosongkan tempat sampah (token kosong). */
  deleteWorkspaceTrash(token?: string): Promise<void> {
    const q = token ? `?token=${encodeURIComponent(token)}` : ''
    return request<void>(`/interactive/workspace/trash${q}`, { method: 'DELETE' })
  },
  async uploadWorkspaceFile(
    file: File,
    dir = '',
  ): Promise<{ path: string; size: number }> {
    const token = getToken()
    const headers = new Headers()
    if (token) headers.set('Authorization', `Bearer ${token}`)
    const form = new FormData()
    form.append('file', file)
    const q = dir ? `?dir=${encodeURIComponent(dir)}` : ''
    const res = await fetch(
      `${API_PREFIX}/interactive/workspace/upload${q}`,
      { method: 'POST', headers, body: form },
    )
    if (res.status === 401) {
      clearToken()
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
      throw new ApiError(401, 'Sesi berakhir. Silakan login kembali.')
    }
    if (!res.ok) {
      let detail = `HTTP ${res.status}`
      try {
        const d = await res.json()
        if (d?.detail) detail = typeof d.detail === 'string' ? d.detail : JSON.stringify(d.detail)
      } catch {
        /* noop */
      }
      throw new ApiError(res.status, detail)
    }
    return await res.json()
  },
  async uploadWorkspaceFolderChunk(
    path: string,
    first: boolean,
    reset: boolean,
    blob: Blob,
  ): Promise<void> {
    // Raw octet-stream chunk (tahan batas body nginx). reset=1 di awal unggahan folder.
    const token = getToken()
    const headers = new Headers()
    headers.set('Content-Type', 'application/octet-stream')
    if (token) headers.set('Authorization', `Bearer ${token}`)
    const q = new URLSearchParams({
      path,
      first: first ? '1' : '0',
      reset: reset ? '1' : '0',
    })
    const res = await fetch(
      `${API_PREFIX}/interactive/workspace/folder/chunk?${q.toString()}`,
      { method: 'POST', headers, body: blob },
    )
    if (res.status === 401) {
      clearToken()
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
      throw new ApiError(401, 'Sesi berakhir. Silakan login kembali.')
    }
    if (!res.ok) {
      let detail = `HTTP ${res.status}`
      try {
        const d = await res.json()
        if (d?.detail) detail = typeof d.detail === 'string' ? d.detail : JSON.stringify(d.detail)
      } catch {
        /* noop */
      }
      throw new ApiError(res.status, detail)
    }
  },
  async downloadWorkspaceFile(path: string): Promise<Blob> {
    const token = getToken()
    const headers = new Headers()
    if (token) headers.set('Authorization', `Bearer ${token}`)
    const res = await fetch(
      `${API_PREFIX}/interactive/workspace/download?path=${encodeURIComponent(path)}`,
      { headers },
    )
    if (!res.ok) {
      let detail = `HTTP ${res.status}`
      try {
        const d = await res.json()
        if (d?.detail) detail = typeof d.detail === 'string' ? d.detail : JSON.stringify(d.detail)
      } catch {
        /* noop */
      }
      throw new ApiError(res.status, detail)
    }
    return await res.blob()
  },
  async downloadWorkspaceFolder(path = ''): Promise<Blob> {
    const token = getToken()
    const headers = new Headers()
    if (token) headers.set('Authorization', `Bearer ${token}`)
    const res = await fetch(
      `${API_PREFIX}/interactive/workspace/download-folder?path=${encodeURIComponent(path)}`,
      { headers },
    )
    if (!res.ok) {
      let detail = `HTTP ${res.status}`
      try {
        const d = await res.json()
        if (d?.detail) detail = typeof d.detail === 'string' ? d.detail : JSON.stringify(d.detail)
      } catch {
        /* noop */
      }
      throw new ApiError(res.status, detail)
    }
    return await res.blob()
  },
  // Sesi interaktif aktif (admin) untuk monitoring.
  listInteractiveSessionsAdmin(): Promise<InteractiveSessionAdmin[]> {
    return request<InteractiveSessionAdmin[]>('/monitoring/interactive-sessions')
  },
  async downloadInteractiveProject(id: string): Promise<Blob> {
    const token = getToken()
    const headers = new Headers()
    if (token) headers.set('Authorization', `Bearer ${token}`)
    const res = await fetch(`${API_PREFIX}/interactive/sessions/${id}/download`, { headers })
    if (!res.ok) {
      let detail = `HTTP ${res.status}`
      try {
        const d = await res.json()
        if (d?.detail) detail = typeof d.detail === 'string' ? d.detail : JSON.stringify(d.detail)
      } catch {
        /* noop */
      }
      throw new ApiError(res.status, detail)
    }
    return await res.blob()
  },
  pushInteractiveRepo(
    id: string,
    message: string,
    token: string,
  ): Promise<InteractivePushResult> {
    return request<InteractivePushResult>(`/interactive/sessions/${id}/push`, {
      method: 'POST',
      body: JSON.stringify({ message, token }),
    })
  },

  // --- monitoring ---
  overview(): Promise<MonitoringOverview> {
    return request<MonitoringOverview>('/monitoring/overview')
  },
  system(): Promise<SystemSnapshot> {
    return request<SystemSnapshot>('/monitoring/system')
  },
  // Stream snapshot sistem real-time (SSE). onSnapshot dipanggil tiap data tiba.
  async streamSystem(
    onSnapshot: (s: SystemSnapshot) => void,
    signal?: AbortSignal,
  ): Promise<void> {
    const token = getToken()
    const headers = new Headers()
    if (token) headers.set('Authorization', `Bearer ${token}`)
    const res = await fetch(`${API_PREFIX}/monitoring/system/stream`, { headers, signal })
    if (res.status === 401) {
      clearToken()
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
      throw new ApiError(401, 'Sesi berakhir. Silakan login kembali.')
    }
    if (!res.ok || !res.body) throw new ApiError(res.status, `HTTP ${res.status}`)
    const reader = res.body.getReader()
    const decoder = new TextDecoder()
    let buf = ''
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      buf += decoder.decode(value, { stream: true })
      let idx: number
      while ((idx = buf.indexOf('\n\n')) !== -1) {
        const rawEvent = buf.slice(0, idx)
        buf = buf.slice(idx + 2)
        const dataLine = rawEvent.split('\n').find((l) => l.startsWith('data:'))
        if (!dataLine) continue
        const data = dataLine.slice(5).trim()
        if (!data) continue
        try {
          onSnapshot(JSON.parse(data) as SystemSnapshot)
        } catch {
          /* abaikan event tak lengkap */
        }
      }
    }
  },
  capabilities(): Promise<Capabilities> {
    return request<Capabilities>('/system/capabilities')
  },

  // --- admin settings (policy) ---
  getSettings(): Promise<SystemSettings> {
    return request<SystemSettings>('/admin/settings')
  },
  getLinuxAccountLimits(): Promise<LinuxLimitsSnapshot> {
    return request<LinuxLimitsSnapshot>('/admin/linux-accounts/limits')
  },
  setLinuxAccountLimits(uid: number, payload: LinuxLimitsUpdate): Promise<LinuxLimitsWriteResult> {
    return request<LinuxLimitsWriteResult>(`/admin/linux-accounts/${uid}/limits`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    })
  },
  revertLinuxAccountLimits(uid: number): Promise<LinuxLimitsWriteResult> {
    return request<LinuxLimitsWriteResult>(`/admin/linux-accounts/${uid}/limits`, { method: 'DELETE' })
  },
  updateSettings(payload: Partial<SystemSettings>): Promise<SystemSettings> {
    return request<SystemSettings>('/admin/settings', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    })
  },
  // --- mode pemeliharaan (tahan pekerjaan BARU; yang berjalan tak diganggu) ---
  getMaintenanceMode(): Promise<MaintenanceMode> {
    return request<MaintenanceMode>('/admin/maintenance-mode')
  },
  setMaintenanceMode(active: boolean, message?: string): Promise<MaintenanceMode> {
    return request<MaintenanceMode>('/admin/maintenance-mode', {
      method: 'PUT',
      body: JSON.stringify({ active, message }),
    })
  },
  // Daftar model Ollama (nama + ukuran GB) untuk pemilih model asisten (admin).
  getAssistantModels(): Promise<AssistantModelInfo[]> {
    return request<AssistantModelInfo[]>('/assistant/models')
  },

  // --- admin: kebijakan per-mahasiswa & statistik ---
  getUserPolicy(userId: number): Promise<UserPolicy> {
    return request<UserPolicy>(`/admin/users/${userId}/policy`)
  },
  updateUserPolicy(
    userId: number,
    payload: UserPolicyUpdate,
  ): Promise<UserPolicy> {
    return request<UserPolicy>(`/admin/users/${userId}/policy`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    })
  },
  // --- Web Saya (hosting web pengguna) ---
  listWebApps(): Promise<WebAppsResponse> {
    return request<WebAppsResponse>('/web-apps')
  },
  createWebApp(payload: WebAppCreate): Promise<WebApp> {
    return request<WebApp>('/web-apps', { method: 'POST', body: JSON.stringify(payload) })
  },
  updateWebApp(id: number, payload: WebAppUpdate): Promise<WebApp> {
    return request<WebApp>(`/web-apps/${id}`, { method: 'PATCH', body: JSON.stringify(payload) })
  },
  webAppAction(id: number, action: 'deploy' | 'start' | 'stop' | 'extend-request'): Promise<{ ok: boolean }> {
    return request<{ ok: boolean }>(`/web-apps/${id}/${action}`, { method: 'POST' })
  },
  deleteWebApp(id: number): Promise<void> {
    return request<void>(`/web-apps/${id}`, { method: 'DELETE' })
  },
  webAppLogs(id: number, tail = 300): Promise<WebAppLogs> {
    return request<WebAppLogs>(`/web-apps/${id}/logs?tail=${tail}`)
  },
  adminListWebApps(): Promise<AdminWebAppsResponse> {
    return request<AdminWebAppsResponse>('/admin/web-apps')
  },
  adminWebAppAction(
    id: number,
    action: 'approve' | 'reject' | 'suspend' | 'resume' | 'extend' | 'stop',
    body: Record<string, unknown> = {},
  ): Promise<WebApp> {
    return request<WebApp>(`/admin/web-apps/${id}/${action}`, { method: 'POST', body: JSON.stringify(body) })
  },
  adminUpdateWebApp(
    id: number,
    payload: { cpu?: number; ram_mb?: number; allow_lan_egress?: boolean; admin_note?: string },
  ): Promise<WebApp> {
    return request<WebApp>(`/admin/web-apps/${id}`, { method: 'PATCH', body: JSON.stringify(payload) })
  },
  adminSyncWebFirewall(): Promise<{ ok: boolean; message: string }> {
    return request<{ ok: boolean; message: string }>('/admin/web-apps/firewall/sync', { method: 'POST' })
  },
  getAdminUsage(): Promise<UserUsage[]> {
    return request<UserUsage[]>('/admin/usage')
  },
  listAudit(filter: AuditFilter = {}, skip = 0, limit = 100): Promise<AuditEntry[]> {
    const q = auditQuery(filter)
    q.set('skip', String(skip))
    q.set('limit', String(limit))
    return request<AuditEntry[]>(`/admin/audit?${q.toString()}`)
  },
  auditSummary(filter: AuditFilter = {}): Promise<AuditSummary> {
    return request<AuditSummary>(`/admin/audit/summary?${auditQuery(filter).toString()}`)
  },
  auditCsvPath(filter: AuditFilter = {}): string {
    const q = auditQuery(filter).toString()
    return `/admin/audit.csv${q ? `?${q}` : ''}`
  },
  listOllamaKeys(): Promise<OllamaKey[]> {
    return request<OllamaKey[]>('/admin/ollama-keys')
  },
  ollamaModelsAvailable(): Promise<string[]> {
    return request<string[]>('/admin/ollama-keys/models/available')
  },
  ollamaKeyActivity(): Promise<OllamaActivity> {
    return request<OllamaActivity>('/admin/ollama-keys/activity')
  },
  createOllamaKey(body: OllamaKeyCreate): Promise<OllamaKeyCreated> {
    return request<OllamaKeyCreated>('/admin/ollama-keys', {
      method: 'POST',
      body: JSON.stringify(body),
    })
  },
  updateOllamaKey(id: number, body: OllamaKeyUpdate): Promise<OllamaKey> {
    return request<OllamaKey>(`/admin/ollama-keys/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    })
  },
  deleteOllamaKey(id: number): Promise<void> {
    return request<void>(`/admin/ollama-keys/${id}`, { method: 'DELETE' })
  },
  listOpsEvents(kind?: OpsEventKind, limit = 100): Promise<OpsEvent[]> {
    const q = new URLSearchParams({ limit: String(limit) })
    if (kind) q.set('kind', kind)
    return request<OpsEvent[]>(`/admin/ops/events?${q.toString()}`)
  },
  getBackupStatus(): Promise<BackupStatus> {
    return request<BackupStatus>('/admin/ops/backup-status')
  },
  getBackupTrend(days = 90): Promise<BackupTrend> {
    return request<BackupTrend>(`/admin/ops/backup-trend?days=${days}`)
  },
  getMonitoringSummary(): Promise<MonitoringSummary> {
    return request<MonitoringSummary>('/admin/ops/monitoring/summary')
  },
  getMonitoringSeries(minutes = 360, step = 120): Promise<MonitoringSeries> {
    return request<MonitoringSeries>(
      `/admin/ops/monitoring/series?minutes=${minutes}&step=${step}`,
    )
  },
  getMonitoringMetrics(): Promise<MonitoringMetricsList> {
    return request<MonitoringMetricsList>('/admin/ops/monitoring/metrics')
  },
  getMonitoringMetricSeries(
    name: string,
    minutes = 60,
    step = 60,
  ): Promise<MonitoringMetricSeries> {
    return request<MonitoringMetricSeries>(
      `/admin/ops/monitoring/metric-series?name=${encodeURIComponent(name)}&minutes=${minutes}&step=${step}`,
    )
  },
  downloadOpsEventsCsv(kind?: OpsEventKind): Promise<Blob> {
    return fetchBlob(`/admin/ops/events.csv${kind ? `?kind=${kind}` : ''}`)
  },
  deleteOpsEvent(id: number): Promise<void> {
    return request<void>(`/admin/ops/events/${id}`, { method: 'DELETE' })
  },
  downloadOpsEventPdf(id: number): Promise<Blob> {
    return fetchBlob(`/admin/ops/events/${id}/pdf`)
  },
  deleteArchive(archive: string, confirm: string): Promise<OpsRequest> {
    return request<OpsRequest>('/admin/ops/archives/delete', { method: 'POST', body: JSON.stringify({ archive, confirm }) })
  },
  // Backup & restore dari web: permintaan dieksekusi agen host, backend hanya mengantrekan.
  getOpsAgent(): Promise<OpsAgentStatus> {
    return request<OpsAgentStatus>('/admin/ops/agent')
  },
  getBackupSources(): Promise<BackupSources> {
    return request<BackupSources>('/admin/ops/sources')
  },
  refreshBackupSources(): Promise<OpsRequest> {
    return request<OpsRequest>('/admin/ops/sources/refresh', { method: 'POST' })
  },
  getOpsPrecheck(): Promise<OpsPrecheck> {
    return request<OpsPrecheck>('/admin/ops/precheck')
  },
  listOpsRequests(limit = 30): Promise<OpsRequest[]> {
    return request<OpsRequest[]>(`/admin/ops/requests?limit=${limit}`)
  },
  getOpsRequest(id: string): Promise<OpsRequestDetail> {
    return request<OpsRequestDetail>(`/admin/ops/requests/${encodeURIComponent(id)}`)
  },
  startBackup(): Promise<OpsRequest> {
    return request<OpsRequest>('/admin/ops/backup', { method: 'POST' })
  },
  startPrune(): Promise<OpsRequest> {
    return request<OpsRequest>('/admin/ops/prune', { method: 'POST' })
  },
  startDrill(archive?: string | null): Promise<OpsRequest> {
    return request<OpsRequest>('/admin/ops/drill', { method: 'POST', body: JSON.stringify({ archive: archive ?? null }) })
  },
  startRestore(body: {
    source_type: RestoreSourceType
    source: string
    scope: RestoreScope[]
    stop_sessions: boolean
    confirm: string
    acknowledge_sessions: boolean
  }): Promise<OpsRequest> {
    return request<OpsRequest>('/admin/ops/restore', { method: 'POST', body: JSON.stringify(body) })
  },
  getReport(): Promise<FullReport> {
    return request<FullReport>('/admin/report')
  },
  getDiskReport(force = false): Promise<DiskReport> {
    return request<DiskReport>(`/admin/report/disk${force ? '?force=1' : ''}`)
  },
  getVramPocket(): Promise<VramPocketStatus> {
    return request<VramPocketStatus>('/admin/vram-pocket')
  },
  updateVramPocket(payload: { enabled?: boolean; size_gb?: number }): Promise<VramPocketStatus> {
    return request<VramPocketStatus>('/admin/vram-pocket', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    })
  },
  updateVramBorrowers(projects: string[]): Promise<VramPocketStatus> {
    return request<VramPocketStatus>('/admin/vram-pocket/borrowers', {
      method: 'PUT',
      body: JSON.stringify({ projects }),
    })
  },
  returnVramBorrow(project: string): Promise<VramPocketStatus> {
    return request<VramPocketStatus>(`/admin/vram-pocket/borrow/${encodeURIComponent(project)}`, {
      method: 'DELETE',
    })
  },
  getDiskGrowth(days = 7): Promise<DiskGrowth> {
    return request<DiskGrowth>(`/admin/report/disk-growth?days=${days}`)
  },
  getDiskGrowthSpike(name: string): Promise<{ name: string; text: string }> {
    return request(`/admin/report/disk-growth/spike/${encodeURIComponent(name)}`)
  },
  getUserReport(username: string): Promise<UserReport> {
    return request<UserReport>(`/admin/report/user/${encodeURIComponent(username)}`)
  },
  getAccountReport(userId: number, days = 30): Promise<AccountReport> {
    return request<AccountReport>(`/admin/report/account/${userId}?days=${days}`)
  },
  getUsageHistory(
    days = 30,
    includeSystem = true,
    username?: string,
    userId?: number,
    llmNama?: string,
  ): Promise<RiwayatPemakaian> {
    const q = new URLSearchParams({
      days: String(days),
      include_system: String(includeSystem),
    })
    if (username) q.set('username', username)
    if (userId) q.set('user_id', String(userId))
    if (llmNama) q.set('llm_nama', llmNama)
    return request<RiwayatPemakaian>(`/admin/report/history?${q.toString()}`)
  },
  getGpuMonthly(month: string): Promise<GpuMonthly> {
    return request<GpuMonthly>(`/admin/report/gpu-monthly?month=${encodeURIComponent(month)}`)
  },
  async downloadReportBlob(path: string): Promise<Blob> {
    const token = getToken()
    const headers = new Headers()
    if (token) headers.set('Authorization', `Bearer ${token}`)
    const res = await fetch(`${API_PREFIX}${path}`, { headers })
    if (!res.ok) throw new ApiError(res.status, `HTTP ${res.status}`)
    return await res.blob()
  },

  // --- peringatan (alert) ---
  getAlertConfig(): Promise<AlertConfig> {
    return request<AlertConfig>('/admin/alerts/config')
  },
  updateAlertConfig(payload: AlertConfigUpdate): Promise<AlertConfig> {
    return request<AlertConfig>('/admin/alerts/config', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    })
  },
  listAlerts(limit = 50): Promise<AlertItem[]> {
    return request<AlertItem[]>(`/admin/alerts?limit=${limit}`)
  },
  runAlerts(): Promise<AlertRunResult> {
    return request<AlertRunResult>('/admin/alerts/run?ignore_cooldown=true', {
      method: 'POST',
    })
  },
  testAlertEmail(): Promise<EmailTestResult> {
    return request<EmailTestResult>('/admin/alerts/test-email', { method: 'POST' })
  },
  sendUserAlert(username: string): Promise<AlertItem> {
    return request<AlertItem>(
      `/admin/alerts/user/${encodeURIComponent(username)}/send`,
      { method: 'POST' },
    )
  },
}
