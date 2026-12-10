// Tipe data yang mencerminkan schema backend.

export type UserRole = 'admin' | 'dosen' | 'mahasiswa'

export interface User {
  id: number
  name: string
  username?: string | null
  email: string
  role: UserRole
  is_active: boolean
  is_superadmin?: boolean
  is_sso?: boolean
  is_local?: boolean
  is_google?: boolean
  access_approved?: boolean
  created_at: string
  avatar?: string | null
  last_seen_at?: string | null
  /** Izin admin "jalan terus" Devbox (ISO UTC); null/lewat = tidak berlaku. */
  devbox_hold_until?: string | null
}

export interface UserCreateResult extends User {
  // Password plaintext hasil generate — hanya ada sekali (saat create / reset).
  generated_password?: string | null
  email_sent?: boolean
}

export interface AccessRequest {
  id: number
  user_id: number
  user_name: string
  user_email: string
  created_at: string
  reason: string
  status: 'pending' | 'approved' | 'rejected'
  decided_at: string | null
  decided_by: string
  note: string
}

export interface Token {
  access_token: string
  token_type: string
  expires_in: number
  refresh_token?: string | null
  refresh_expires_in?: number | null
}

export type JobStatus =
  | 'queued'
  | 'running'
  | 'succeeded'
  | 'failed'
  | 'cancelled'

export type JobSource = 'command' | 'git' | 'upload' | 'notebook' | 'paste'

export type JobDevice = 'gpu' | 'cpu'

// ---- Lint / error lens (analisis kode statik) ----
export interface LintDiagnostic {
  line: number
  col: number
  severity: 'error' | 'warning'
  message: string
  source: string
}

export interface LintResult {
  diagnostics: LintDiagnostic[]
  error_count: number
  warning_count: number
  ok: boolean
}

// ---- Asisten AI notebook (chat ala Copilot) ----
export type AssistantRole = 'user' | 'assistant'

// Dokumen terlampir yang sudah diekstrak jadi teks (POST /assistant/extract).
export interface AssistantDocument {
  name: string
  text: string
  engine?: string
  chars?: number
  truncated?: boolean
}

// Sumber hasil "Cari di web", dirujuk di jawaban sebagai [n].
export interface AssistantSource {
  n: number
  title: string
  url: string
}

export type LibraryDocStatus = 'antre' | 'proses' | 'siap' | 'gagal'

export interface LibraryDoc {
  id: number
  name: string
  size_bytes: number
  status: LibraryDocStatus
  error: string | null
  engine: string | null
  chars: number
  chunks: number
  truncated: boolean
  created_at: string
  indexed_at: string | null
}

export interface LibraryList {
  enabled: boolean
  folder: string
  docs: LibraryDoc[]
}

export interface LibrarySource {
  n: number
  doc_id: number
  name: string
  section: string
}

export interface AssistantMessage {
  role: AssistantRole
  content: string
  // Gambar terlampir (data URL base64) untuk model vision. Umumnya hanya pesan user.
  images?: string[]
  documents?: AssistantDocument[]
  // Hanya pada jawaban asisten: sumber web yang dipakai + status proses sementara.
  sources?: AssistantSource[]
  status?: string
}

export interface AssistantStatus {
  enabled: boolean
  configured: boolean
  model: string
  provider: string
  // Model vision (input gambar); kosong = fitur gambar tak tersedia.
  vision_model?: string
  // Fitur pendukung dari layanan local-ai (false -> tombol disembunyikan).
  documents?: boolean
  doc_max_mb?: number
  web_search?: boolean
}

export interface Job {
  id: number
  name: string
  command: string
  working_dir: string | null
  source_type: JobSource
  repo_url: string | null
  repo_ref: string | null
  upload_name: string | null
  inline_code: string | null
  status: JobStatus
  priority: number
  device: JobDevice
  python_version?: string | null
  gpu_index: number | null
  requested_gpu_memory_mb: number
  max_ram_mb: number
  cpu_threads: number
  time_limit_seconds: number | null
  auto_install: boolean
  is_interactive?: boolean
  multi_gpu?: boolean
  pid: number | null
  exit_code: number | null
  error_message: string | null
  submitted_at: string
  scheduled_at?: string | null
  started_at: string | null
  finished_at: string | null
  deleted_at?: string | null
  estimated_runtime_seconds: number | null
  actual_runtime_seconds: number | null
  peak_ram_mb: number | null
  peak_vram_mb: number | null
  peak_cpu_percent: number | null
  avg_gpu_util_percent: number | null
  user_id: number
  owner_name?: string
  owner_email?: string
  owner_role?: string
}

export interface JobCreate {
  name?: string | null
  source_type?: JobSource
  device?: JobDevice | null
  python_version?: string | null
  code?: string | null
  repo_url?: string | null
  repo_ref?: string | null
  command?: string | null
  working_dir?: string | null
  priority?: number | null
  requested_gpu_memory_mb?: number | null
  time_limit_seconds?: number | null
  auto_install?: boolean | null
  scheduled_at?: string | null
  multi_gpu?: boolean
}

export interface LinuxResourceLimit {
  state: 'limited' | 'unlimited' | 'unavailable'
  value: number | null
  local_value: number | null
  source: string | null
  inherited: boolean
}

export interface LinuxAccountLimits {
  uid: number
  username: string
  active: boolean
  cgroup: string
  allowed_cpus: string | null
  limits: {
    cpu_cores: LinuxResourceLimit
    memory_high_bytes: LinuxResourceLimit
    memory_max_bytes: LinuxResourceLimit
    tasks: LinuxResourceLimit
  } | null
  managed?: { by_computehub: boolean; permanent?: boolean; external: string[] } | null
}

export interface LinuxLimitsSnapshot {
  available: boolean
  reason: string | null
  read_only: true
  writable?: boolean
  source: 'cgroup_v2'
  collected_at: string
  users: LinuxAccountLimits[]
}

export interface LinuxLimitsUpdate {
  cpu_cores?: number | null
  memory_high_bytes?: number | null
  memory_max_bytes?: number | null
  permanent?: boolean
  confirm_username: string
}

export interface LinuxLimitsWriteResult {
  unit: string
  properties: Record<string, string>
  permanent?: boolean
  dropins: string[]
  removed: string[]
  note: string | null
}

export interface SystemSettings {
  enforce_gpu: boolean
  max_concurrent_jobs: number
  student_max_concurrent_jobs: number
  student_daily_gpu_seconds_quota: number
  default_job_time_limit_seconds: number
  min_job_time_limit_seconds: number
  max_job_time_limit_seconds: number
  runtime_safety_factor: number
  student_max_gpu_memory_mb: number
  student_max_ram_mb: number
  student_max_cpu_threads: number
  student_max_storage_mb: number
  dosen_max_concurrent_jobs: number
  dosen_daily_gpu_seconds_quota: number
  dosen_max_gpu_memory_mb: number
  dosen_max_ram_mb: number
  dosen_max_cpu_threads: number
  dosen_max_storage_mb: number
  admin_max_concurrent_jobs: number
  admin_daily_gpu_seconds_quota: number
  admin_max_gpu_memory_mb: number
  admin_max_ram_mb: number
  admin_max_cpu_threads: number
  admin_max_storage_mb: number
  class_gpu_bonus_max_seconds: number
  auto_pip_install: boolean
  student_max_web_apps: number
  dosen_max_web_apps: number
  admin_max_web_apps: number
  web_cpu: number
  web_ram_mb: number
  web_valid_days: number
  web_max_total: number
  web_allow_lan_egress: boolean
  assistant_model_student: string
  assistant_model_dosen: string
  assistant_model_admin: string
  assistant_model_vision: string
  announcement_text: string
  announcement_level: string
}

export interface AssistantModelInfo {
  name: string
  size_gb: number
  parameter_size: string
  quantization: string
  capabilities?: string[]
  context_length?: number
}

export interface UserPolicyOverrides {
  daily_gpu_seconds_quota: number | null
  max_concurrent_jobs: number | null
  max_time_limit_seconds: number | null
  max_gpu_memory_mb: number | null
  max_ram_mb: number | null
  max_cpu_threads: number | null
  max_storage_mb: number | null
  assistant_model: string | null
  allow_multi_gpu: boolean | null
  max_web_apps: number | null
  web_cpu: number | null
  web_ram_mb: number | null
  web_valid_days: number | null
}

export interface EffectivePolicy {
  daily_gpu_seconds_quota: number
  max_concurrent_jobs: number
  max_time_limit_seconds: number
  max_gpu_memory_mb: number
  max_ram_mb: number
  max_cpu_threads: number
  max_storage_mb: number
  assistant_model: string
  allow_multi_gpu: boolean
  max_web_apps: number
  web_cpu: number
  web_ram_mb: number
  web_valid_days: number
}

export interface UserPolicy {
  user_id: number
  overrides: UserPolicyOverrides
  effective: EffectivePolicy
}

export type UserPolicyUpdate = Partial<UserPolicyOverrides>

export interface UserUsage {
  user_id: number
  name: string
  email: string
  role: UserRole
  jobs_total: number
  jobs_succeeded: number
  jobs_failed: number
  gpu_seconds_24h: number
  gpu_seconds_total: number
}

// ---- Laporan penggunaan resource (admin) ----
export interface ReportSystem {
  hostname: string
  os: string
  cpu_cores: number
  cpu_physical_cores: number
  cpu_percent: number
  load_avg: number[]
  memory_total_mb: number
  memory_used_mb: number
  memory_available_mb: number
  swap_total_mb: number
  swap_used_mb: number
  disk_total_gb: number
  disk_used_gb: number
  disk_percent: number
  gpus: Gpu[]
  driver_version: string
  cuda_version: string
  uptime_seconds: number
  boot_time: string
  platform_users: number
  now: string
  sampled_at?: string | null
}

export interface GpuProcess {
  gpu_index: number
  pid: number
  username: string
  name: string
  command: string
  vram_mb: number
  workload: string
  container?: ContainerInfo | null
  is_platform_job: boolean
  job_id: number | null
}

export interface ContainerInfo {
  id: string
  name: string
  project: string
  service: string
  label: string
}

export interface SystemProcess {
  pid: number
  username: string
  name: string
  cpu_percent: number
  cpu_cores_eq: number
  memory_mb: number
  command: string
  workload: string
  container?: ContainerInfo | null
  is_system?: boolean
}

export interface OsUserUsage {
  username: string
  cpu_percent: number
  cpu_cores_eq: number
  memory_mb: number
  vram_mb: number
  gpu_indices: number[]
  processes: number
  activity: string
  is_system?: boolean
}

export interface ReportRunningJob {
  id: number
  name: string
  owner_name: string
  owner_email: string
  role: UserRole
  is_local?: boolean
  is_sso?: boolean
  gpu_index: number | null
  pid: number | null
  source_type: JobSource
  runtime_seconds: number | null
  peak_ram_mb: number | null
  peak_vram_mb: number | null
  peak_cpu_percent?: number | null
  avg_gpu_util_percent: number | null
  started_at: string | null
  is_devbox?: boolean
  resource_sample?: ResourceSample | null
  metrics_stale?: boolean
}

export interface PlatformUserUsage {
  user_id: number
  name: string
  email: string
  role: UserRole
  is_local?: boolean
  is_sso?: boolean
  jobs_total: number
  jobs_succeeded: number
  jobs_failed: number
  jobs_cancelled: number
  jobs_running: number
  jobs_queued: number
  gpu_seconds_24h: number
  gpu_seconds_total: number
  peak_ram_mb: number | null
  peak_vram_mb: number | null
  peak_cpu_percent: number | null
  last_activity: string | null
  last_seen_at?: string | null
  /** Pemakaian /persist (MB); null = belum dipindai sejak backend menyala. */
  storage_used_mb?: number | null
  /** Kuota /persist (MB); null/0 = tanpa batas. */
  storage_quota_mb?: number | null
  /** Waktu folder akun terakhir selesai dipindai (ISO). */
  storage_scanned_at?: string | null
  /** Folder sedang/akan segera dipindai ulang (ada perubahan atau akun aktif). */
  storage_scanning?: boolean
}

/** Ringkasan penyimpanan /persist semua akun ComputeHub. */
export interface StorageSummary {
  total_bytes: number
  accounts: number
  orphan_bytes: number
  orphan_count: number
  folders: number | null
  full_running: boolean
  full_finished_at: string | null
}

export interface FullReport {
  system: ReportSystem
  gpu_processes: GpuProcess[]
  top_processes: SystemProcess[]
  os_users: OsUserUsage[]
  running_jobs: ReportRunningJob[]
  users: PlatformUserUsage[]
  llm_connections?: LlmConnections
  llm_users?: LlmUserUsage[]
  storage?: StorageSummary
}

// ---- Pemakaian disk server (du -bx /home + Docker/Ollama, di-cache + dihitung di latar) ----
export interface DiskUserUsage {
  user: string
  bytes: number
}

export interface DiskOutsideHome {
  key: string
  label: string
  path: string
  bytes: number
}

export interface DiskGrowthPoint {
  t: string
  free_gb: number
  used_pct: number | null
  drop_gb_per_h: number | null
}

export interface DiskGrowthSpike {
  name: string
  t: string
  drop_gb: number | null
  rate_gb_per_h: number | null
  top_writer: string
}

export interface VramPocketGpu {
  index: number
  total_mb: number
  used_mb: number
  free_mb: number
  held_mb: number
  target_mb: number
  share_mb: number
  ch_used_mb: number
  ch_holders: number
}

export interface VramPocketStatus {
  enabled: boolean
  size_mb: number
  updated_by: string
  updated_at: number | null
  daemon_alive: boolean
  daemon_note: string
  held_total_mb: number
  ch_used_total_mb: number
  buffer_mb: number
  keep_free_mb: number
  gpus: VramPocketGpu[]
  borrow?: VramBorrowStatus
}

export interface VramBorrowLease {
  id: string
  project: string
  gpu_index: number
  mb: number
  by: string
  since: number
  dipakai: boolean
  diam_detik: number
}

export interface VramBorrowProject {
  project: string
  owner: string
  containers: string[]
  used_mb: Record<string, number>
  used_total_mb: number
  leases: VramBorrowLease[]
  guide?: {
    containers_all: string[]
    gpu_containers: string[]
    gateway: string
    api_base: string
  }
}

export interface VramBorrowStatus {
  projects: VramBorrowProject[]
  idle_return_seconds?: number
  start_grace_seconds?: number
}

export interface DiskGrowth {
  days: number
  available: boolean
  points: DiskGrowthPoint[]
  spikes: DiskGrowthSpike[]
  max_drop_gb_per_h: number
  latest: DiskGrowthPoint | null
}

export interface DiskReport {
  total_bytes: number
  used_bytes: number
  free_bytes: number
  used_percent: number
  reserved_bytes?: number
  users: DiskUserUsage[]
  home_total_bytes?: number
  outside_home?: DiskOutsideHome[]
  complete?: boolean
  computed_at: string | null
  /** "Terpakai" saat rincian per user dihitung (total/terpakai/sisa di atas = saat ini). */
  scan_used_bytes?: number | null
  /** Perubahan "Terpakai" sejak rincian dihitung (negatif = berkurang). */
  changed_since_scan_bytes?: number
  computing: boolean
}

// ---- Peringatan (alert) batas resource ----
export interface AlertConfig {
  enabled: boolean
  cpu_cores: number
  ram_gb: number
  vram_gb: number
  disk_percent: number
  gpu_temp_c: number
  cooldown_minutes: number
  admin_alert_mult: number
  email_on_breach: boolean
  email_to: string
  updated_at: string | null
  smtp_configured: boolean
  smtp_from: string
  recipients: string[]
  smtp_status?: SmtpStatus | null
}

export type SmtpStatus = {
  configured: boolean
  last_ok_at: string | null
  last_error: string
  last_error_at: string | null
  consecutive_failures: number
  last_check_at: string | null
  last_check_ok: boolean | null
}

export type GpuMonthlyUser = {
  user_id: number
  username: string
  name: string
  email: string
  role: string
  sessions: number
  gpu_seconds: number
  batch_seconds: number
  interactive_seconds: number
  devbox_seconds: number
  peak_vram_mb: number
}

export type GpuMonthly = {
  month: string
  timezone: string
  total_gpu_seconds: number
  users: GpuMonthlyUser[]
  by_role: { role: string; users: number; gpu_seconds: number }[]
}

export type AlertConfigUpdate = Partial<{
  enabled: boolean
  cpu_cores: number
  ram_gb: number
  vram_gb: number
  disk_percent: number
  gpu_temp_c: number
  cooldown_minutes: number
  admin_alert_mult: number
  email_on_breach: boolean
  email_to: string
}>

export interface AlertItem {
  id: number
  created_at: string
  scope: string
  subject: string
  metric: string
  value: number
  threshold: number
  message: string
  emailed: boolean
  email_error: string | null
  pdf_path: string | null
}

export interface AlertRunResult {
  created: number
  smtp_configured: boolean
  alerts: AlertItem[]
}

export interface EmailTestResult {
  ok: boolean
  recipients: string[]
  detail: string
  smtp_status?: SmtpStatus | null
}

// ---- Laporan detail per-user OS ----
export interface ReportProcess {
  pid: number
  username: string
  name: string
  cpu_percent: number
  cpu_cores_eq: number
  memory_mb: number
  cpu_time: number
  status: string
  command: string
  workload: string
  container?: ContainerInfo | null
  workload_type: string
  gpu_index: number | null
  gpu_vram_mb: number
  started: string
  runtime_seconds: number | null
  is_system?: boolean
}

export interface UserReportGpu {
  index: number
  name: string
  util_percent: number
  temperature_c: number
  power_w: number
  user_vram_mb: number
  total_vram_mb: number
}

export interface UserReport {
  username: string
  generated_at: string
  generated_at_iso: string
  profile: {
    username: string
    uid: number | null
    home: string
    shell: string
    sessions: { terminal: string; host: string; started: string }[]
    processes_count: number
  }
  system: ReportSystem
  status: {
    gpu: UserReportGpu[]
    ram: {
      user_rss_mb: number
      percent_of_total: number
      system_total_mb: number
      system_used_mb: number
      system_available_mb: number
      swap_used_mb: number
    }
    cpu: {
      user_cpu_percent: number
      cores_eq: number
      cpu_time_seconds: number
      load_avg: number[]
      system_cores: number
    }
    disk: { fs_total_gb: number; fs_used_gb: number; fs_percent: number; home: string }
  }
  workload: { primary: string; primary_type: string; hint: string; signals: string[] }
  processes: { main: ReportProcess | null; supporting: ReportProcess[] }
  gpu_processes: GpuProcess[]
  findings: { level: string; text: string }[]
  recommendations: { high: string[]; medium: string[]; low: string[] }
  summary: {
    processes: number
    cpu_percent: number
    cpu_cores_eq: number
    cpu_time_seconds: number
    memory_mb: number
    vram_mb: number
    gpu_indices: number[]
  }
  comparison: OsUserUsage[]
  conclusion: string
}

export interface QueueItem {
  job_id: number
  name: string
  user_id: number
  owner_name: string
  position: number
  priority: number
  estimated_runtime_seconds: number
  estimate_source: 'riwayat' | 'pengguna' | 'umum' | 'bawaan'
  /** null = menunggu sesi interaktif pemilik selesai (tak bisa diperkirakan). */
  eta_seconds: number | null
  device: JobDevice
  waiting_reason: 'quota' | 'scheduled' | 'own_limit' | 'cpu_full' | 'gpu_full' | null
}

// Status pool resource (CPU core pool + GPU VRAM pool) untuk indikator penuh/tersedia.
export interface CpuPoolStatus {
  total: number
  used: number
  free: number
  full: boolean
}

export interface GpuPoolEntry {
  index: number
  workloads: number
  max_workloads: number
  planned_mb: number
  usable_mb: number
  free_mb: number
  fits: boolean
}

export interface GpuPoolStatus {
  gpus: GpuPoolEntry[]
  count: number
  ready: number
  available: boolean
  full: boolean
}

export interface PoolStatus {
  cpu: CpuPoolStatus
  gpu: GpuPoolStatus
  allow_cpu_jobs: boolean
}

// Pengumuman platform (banner)
export interface Announcement {
  text: string
  level: string
  /** true = teks di atas berasal dari mode pemeliharaan, bukan pengumuman biasa. */
  maintenance?: boolean
}

// Mode pemeliharaan (panel admin)
export interface MaintenanceMode {
  active: boolean
  message: string
  since: string | null
}

// Siapa yang memakai layanan LLM bersama (Ollama)
export interface LlmKlien {
  user: string
  uid: number
  koneksi: number
}

export interface LlmAsal {
  asal: string
  koneksi: number
}

export interface LlmConnections {
  ports: number[]
  total: number
  klien: LlmKlien[]
  server: LlmAsal[]
}

export interface LlmUserUsage {
  user_id: number
  nama: string
  email: string
  permintaan: number
  vision: number
  prompt_chars: number
  reply_chars: number
  detik: number
  terakhir: string
  sumber?: Record<string, number>
}

// ---- Laporan DETAIL satu akun ComputeHub ----
export interface AccountReport {
  generated_at: string
  days: number
  akun: {
    id: number
    nama: string
    email: string
    username_os: string
    role: string
    aktif: boolean
    pintu_admin: boolean
    sso: boolean
    lokal: boolean
    dibuat: string
  }
  kuota: {
    gpu_detik_harian: number
    job_serempak: number
    batas_waktu_detik: number
    vram_mb: number
    ram_mb: number
    cpu_threads: number
    storage_mb: number
    model_asisten: string
    boleh_multi_gpu: boolean
  }
  job: {
    total: number
    sukses: number
    gagal: number
    batal: number
    jalan: number
    antre: number
    gpu_detik: number
    total_detik: number
    vram_max_mb: number
    ram_max_mb: number
    cpu_max_percent: number
    pertama: string
    terakhir: string
  }
  penyimpanan: { dipakai_mb: number; kuota_mb: number }
  sekarang: {
    id: number
    nama: string
    status: string
    interaktif: boolean
    device: string
    gpu_index: number | null
    pid: number | null
    mulai: string
    vram_mb: number
    ram_mb: number
    cpu_percent: number
  }[]
  harian: RiwayatComputeHubUser[]
  asisten: Partial<LlmUserUsage>
  perbandingan: {
    user_id: number
    nama: string
    jobs: number
    gpu_detik: number
    ini: boolean
  }[]
  temuan: { level: string; text: string }[]
  rekomendasi: { high: string[]; medium: string[]; low: string[] }
  kesimpulan: string
  job_terakhir: {
    id: number
    nama: string
    status: string
    device: string
    gpu_index: number | null
    interaktif: boolean
    detik: number
    vram_mb: number
    ram_mb: number
    selesai: string
  }[]
}

// Riwayat pemakaian HARIAN per user (arsip; sumber laporan berkala)
export interface RiwayatOsUser {
  tanggal: string
  username: string
  is_system: boolean
  cuplikan: number
  cpu_avg_percent: number
  cpu_max_percent: number
  cpu_cores_avg: number
  ram_avg_mb: number
  ram_max_mb: number
  ram_model_max_mb: number
  vram_max_mb: number
  proses_max: number
  aktivitas: string
  menit_aktif: number
}

export interface RiwayatComputeHubUser {
  tanggal: string
  user_id: number
  nama: string
  email: string
  is_local?: boolean
  is_sso?: boolean
  jobs: number
  sukses: number
  gagal: number
  gpu_detik: number
  total_detik: number
  vram_max_mb: number
  ram_max_mb: number
  cpu_max_percent: number
}

export interface RiwayatJamOs {
  tanggal: string
  jam: string
  rentang: string
  cuplikan: number
  cpu_avg_percent: number
  cpu_max_percent: number
  cpu_cores_avg: number
  ram_max_mb: number
  ram_model_max_mb: number
  vram_max_mb: number
  proses_max: number
  aktivitas: string
  menit_aktif: number
}

export interface RiwayatJamComputeHub {
  tanggal: string
  jam: string
  rentang: string
  jobs: number
  sukses: number
  gagal: number
  gpu_detik: number
  total_detik: number
  vram_max_mb: number
}

export interface RiwayatLlmHarian {
  tanggal: string
  nama: string
  sumber: string
  uid: number
  cuplikan: number
  koneksi_avg: number
  koneksi_max: number
  pangsa_avg: number
  detik_aktif: number
  layanan_vram_max_mb: number
  layanan_cpu_avg_percent: number
  layanan_ram_max_mb: number
  est_vram_max_mb: number
  est_cpu_avg_percent: number
  est_ram_max_mb: number
  menit_aktif: number
}

export interface DaftarUserRiwayat {
  os: { username: string; is_system: boolean }[]
  computehub: { user_id: number; nama: string; email: string; jobs: number; is_local?: boolean; is_sso?: boolean }[]
}

export interface RiwayatPemakaian {
  days: number
  os_users: RiwayatOsUser[]
  computehub_users: RiwayatComputeHubUser[]
  llm_harian: RiwayatLlmHarian[]
  daftar_user: DaftarUserRiwayat
  daftar_llm: { nama: string; sumber: string }[]
  os_jam: RiwayatJamOs[]
  computehub_jam: RiwayatJamComputeHub[]
}

// Notifikasi in-app (ikon lonceng)
export interface NotificationItem {
  id: number
  created_at: string
  type: string
  title: string
  body: string
  link: string | null
  read: boolean
}

// Saran/masukan pengguna (menu Saran)
export type FeedbackCategory = 'saran' | 'masalah' | 'lainnya'
export type FeedbackStatus = 'baru' | 'ditinjau' | 'selesai'
export interface FeedbackItem {
  id: number
  created_at: string
  user_id: number
  user_name: string
  user_role: string
  category: FeedbackCategory | string
  message: string
  status: FeedbackStatus | string
}

// Pemakaian GPU per-hari (grafik)
export interface DailyUsagePoint {
  date: string
  gpu_seconds: number
  jobs: number
}

// Autocomplete (jedi)
export interface CompletionItem {
  label: string
  type: string
  insert: string
}

export interface Usage {
  window_hours: number
  used_seconds: number
  quota_seconds: number
  remaining_seconds: number | null
  quota_enabled: boolean
}

export interface InteractiveSession {
  session_id: string
  gpu_index: number
  python_version?: string
  busy: boolean
  execution_count: number
  idle_seconds: number
  age_seconds?: number
  expires_in_seconds?: number | null
  vram_used_mb?: number
  vram_budget_mb?: number
  ram_used_mb?: number
}

// Balasan saat semua kapasitas GPU penuh -> user masuk antrian (auto-mulai nanti).
export interface InteractiveQueued {
  queued: true
  ticket_id: string
  position: number
  eta_seconds: number | null
}

export type CreateSessionResult = InteractiveSession | InteractiveQueued

// Devbox: ngoding di VS Code sendiri, sumber daya dari server (ala Codespaces).
export type DevboxState =
  | 'stopped'
  | 'starting'
  | 'needs_login'
  | 'running'
  | 'queued'
  | 'error'

export interface DevboxStatus {
  user_id: number
  state: DevboxState
  /** Jalur utama: VS Code di browser lewat domain kampus (tanpa relay Microsoft). */
  web_enabled?: boolean
  /** Path IDE (relatif domain), terisi hanya saat running & VS Code web siap. */
  web_url?: string
  /** Sub-status tunnel Microsoft (VS Code Desktop, opsional). */
  tunnel_state?: 'off' | 'starting' | 'needs_login' | 'running' | 'error'
  tunnel_message?: string
  /** Remote-SSH: VS Code Desktop lewat domain kampus (tanpa relay Microsoft). */
  ssh_enabled?: boolean
  ssh_ready?: boolean
  ssh_host?: string
  enabled?: boolean
  allow_gpu?: boolean
  container?: string
  tunnel_name?: string
  tunnel_url?: string
  folder?: string
  device_code?: string
  verification_url?: string
  message?: string
  device?: 'cpu' | 'gpu'
  gpu_index?: number | null
  cpu_threads?: number
  ram_mb?: number
  vram_mb?: number
  job_id?: number | null
  uptime_seconds?: number
  idle_seconds?: number
  idle_timeout_seconds?: number
  client_connected?: boolean | null
  disconnect_timeout_seconds?: number
  disconnect_remaining_seconds?: number | null
  /** VS Code terputus, tetapi pemilik masih membuka ComputeHub: hitung mundur ditahan. */
  disconnect_held_online?: boolean
  max_lifetime_seconds?: number
  /** Izin admin "jalan terus" berlaku sampai waktu ini (ISO UTC); null = tidak ada. */
  hold_until?: string | null
  hold_remaining_seconds?: number | null
  queue_position?: number
  queue_waiting?: number
  queue_ready?: boolean
}

/** Balasan POST /devbox/web-ticket: URL sekali-pakai (umur pendek) + path IDE. */
export interface DevboxWebTicket {
  url: string
  path: string
}

export type TensorBoardSource = 'persist' | 'job'

export interface TensorBoardStatus {
  running: boolean
  source?: string
  path?: string
  url?: string
  started_at?: number
  idle_seconds?: number
  idle_timeout_seconds?: number
}

export interface TensorBoardRuns {
  source: string
  path: string
  runs: { path: string; modified: number }[]
  truncated: boolean
}

export interface TensorBoardStart extends TensorBoardStatus {
  ticket_url: string
}

// Pemakaian disk HOME devbox (server VS Code + extension), di luar kuota /persist.
export interface DevboxDiskUsage {
  total_bytes: number
  users: { user_id: number; bytes: number }[]
  retention_days: number
  computing?: boolean
}

// Status antrian sesi interaktif (dipantau frontend saat menunggu giliran).
export interface InteractiveQueueStatus {
  state: 'none' | 'queued' | 'ready'
  ticket_id?: string
  position?: number
  waiting?: number
  eta_seconds?: number | null
  gpu_index?: number | null
}

// Node pohon file project (sesi interaktif zip/github).
export interface FileNode {
  name: string
  path: string
  type: 'dir' | 'file'
  size?: number
  children?: FileNode[]
}

export interface InteractiveFile {
  path: string
  content: string
  language: string
  truncated: boolean
}

// Workspace persisten per-user (/persist) — file browser ala Colab Drive.
export interface AuditEntry {
  id: number
  created_at: string
  actor_id: number | null
  actor_email: string
  action: string
  target_type: string
  target_id: string
  detail: string
}

export interface AuditFilter {
  action?: string
  actor?: string
  q?: string
  date_from?: string
  date_to?: string
}

export interface AuditSummary {
  total: number
  actions: { action: string; count: number }[]
  actors: string[]
}

export interface OllamaKey {
  id: number
  created_at: string
  name: string
  key_prefix: string
  allowed_models: string[]
  max_concurrent: number
  rate_per_min: number
  max_tokens: number
  enabled: boolean
  expires_at: string | null
  last_used_at: string | null
  request_count: number
  created_by_email: string
  note: string
  owner_user_id?: number | null
  owner_name?: string
  owner_email?: string
  owner_role?: string
  owner_nim?: string
}

export interface OllamaKeyCreated extends OllamaKey {
  key: string
}

export interface OllamaKeyCreate {
  name: string
  owner_user_id?: number | null
  allowed_models: string[]
  max_concurrent: number
  rate_per_min: number
  max_tokens: number
  expires_at?: string | null
  note?: string
}

export interface OllamaKeyUpdate {
  name?: string
  allowed_models?: string[]
  max_concurrent?: number
  rate_per_min?: number
  max_tokens?: number
  enabled?: boolean
  expires_at?: string | null
  note?: string
}

export interface OllamaActivity {
  server: {
    reachable: boolean
    version: string
    models_loaded: { name: string; size_vram: number }[]
  }
  keys: { id: number; inflight: number }[]
  total_inflight: number
}

// Bukti operasional (backup / restore / restore drill / offsite) yang tersimpan di DB.
export type OpsEventKind = 'backup' | 'restore' | 'restore_drill' | 'offsite' | 'watchdog'
export type OpsEventStatus = 'ok' | 'warn' | 'fail'
export interface OpsEvent {
  id: number
  created_at: string
  kind: OpsEventKind
  status: OpsEventStatus
  title: string
  detail: string
  data: Record<string, unknown>
  duration_seconds: number | null
  source: string
}
export interface LocalArchive {
  name: string
  bytes: number
  mtime: string
}
export interface BackupStatus {
  generated_at: string
  last_backup: OpsEvent | null
  last_backup_ok: OpsEvent | null
  last_restore_drill: OpsEvent | null
  last_restore_drill_ok: OpsEvent | null
  restic_snapshots_recorded: number
  restic_latest_at: string | null
  events_total: number
  local: { archives: LocalArchive[]; weekly: number; monthly: number }
  retention: BackupRetention | null
  policy: Record<string, string>
}

export interface BackupTrendPoint {
  at: string
  bytes: number
  status: OpsEventStatus
}

export interface BackupTrend {
  generated_at: string
  days: number
  count: number
  first_bytes: number | null
  last_bytes: number | null
  delta_bytes: number | null
  growth_bytes_per_day: number | null
  projection: { in_30_days: number; in_90_days: number } | null
  points: BackupTrendPoint[]
}

export interface MonitoringTarget {
  job: string | null
  health: string | null
  last_error: string
  last_scrape: string | null
}

export interface MonitoringSummary {
  generated_at: string
  prometheus_reachable: boolean
  grafana_url: string | null
  values: {
    req_rate: number | null
    error_rate: number | null
    in_progress: number | null
    latency_p50: number | null
    latency_p95: number | null
    latency_p99: number | null
    cpu_cores: number | null
    rss_bytes: number | null
    open_fds: number | null
    uptime_seconds: number | null
  }
  targets: MonitoringTarget[]
}

export interface MonitoringSeriesPoint {
  t: number
  v: number
}

export interface MonitoringSeries {
  generated_at: string
  prometheus_reachable: boolean
  minutes: number
  step: number
  series: {
    req_rate: MonitoringSeriesPoint[]
    error_rate: MonitoringSeriesPoint[]
    latency_p95: MonitoringSeriesPoint[]
    rss_bytes: MonitoringSeriesPoint[]
  }
}

export interface MonitoringMetricsList {
  generated_at: string
  prometheus_reachable: boolean
  grafana_url: string | null
  count: number
  metrics: string[]
}

export interface MonitoringMetricSeriesItem {
  label: string
  points: MonitoringSeriesPoint[]
}

export interface MonitoringMetricSeries {
  generated_at: string
  prometheus_reachable: boolean
  name: string
  minutes: number
  step: number
  truncated: boolean
  series: MonitoringMetricSeriesItem[]
}

export interface BackupRetention {
  generated_at: string
  generated_epoch: number
  stale?: boolean
  overall: 'ok' | 'warn' | 'unknown'
  restic: {
    verdict: 'ok' | 'warn' | 'unknown'
    snapshots: number
    unique_days: number
    oldest: string
    newest: string
    ceiling: number
    keep_daily: number
    keep_weekly: number
    keep_monthly: number
  }
  full_archive: { verdict: 'ok' | 'warn' | 'unknown'; count: number; keep: number }
  core_archive: {
    verdict: 'ok' | 'warn' | 'unknown'
    count: number
    oldest_days: number
    keep_days: number
  }
  notes: string[]
}

// ----- Backup & restore dari web (antrean ke agen host) -----
export type OpsAction = 'backup' | 'restore' | 'drill' | 'refresh_sources' | 'delete_archive' | 'prune'
export type OpsRequestStatus = 'pending' | 'running' | 'ok' | 'fail'
export type RestoreSourceType = 'archive' | 'snapshot' | 'pre_restore' | 'offsite'
export type RestoreScope = 'db' | 'users' | 'env'
export interface OpsAgentStatus {
  alive: boolean
  last_seen: string | null
  age_seconds: number | null
  version: string | null
  busy_request: string | null
  pending: number
  hostname: string | null
}
export interface OpsRequest {
  id: string
  action: OpsAction
  params: {
    source_type?: RestoreSourceType
    source?: string
    scope?: RestoreScope[]
    stop_sessions?: boolean
    archive?: string | null
  }
  requested_by: { id: number | null; username: string | null }
  created_at: string
  started_at: string | null
  finished_at: string | null
  updated_at: string | null
  status: OpsRequestStatus
  exit_code: number | null
  message: string | null
  last_line: string | null
  result: Record<string, unknown>
}
export interface OpsRequestDetail extends OpsRequest {
  log: string
}
export interface OpsPrecheck {
  jobs_running: number
  kernels_active: number
  devboxes_running: number
  sessions_total: number
  maintenance_active: boolean
  agent: OpsAgentStatus
  active_request: OpsRequest | null
}
/** Rincian isi satu backup (ditulis scripts/backup_manifest.py; ikut ke dalam arsip). */
export type ArchiveKind = 'core' | 'full'
export interface BackupManifest {
  manifest_version?: number
  label?: string
  archive_kind?: ArchiveKind
  trigger?: 'web' | 'timer' | string
  requested_by?: string | null
  request_id?: string | null
  started_at?: string
  finished_at?: string
  duration_seconds?: number
  status?: OpsEventStatus
  environment?: { hostname?: string; mode?: string; tool?: string }
  database?: {
    name?: string
    size_bytes?: number
    tables?: number
    estimated_rows?: number
    dump_bytes?: number
    dump_lines?: number
    globals_included?: boolean
    pg_dump_version?: string
    server_version?: string
    dump_warnings?: string
    largest_tables?: { table: string; rows: number }[]
    reachable?: boolean
  }
  workspaces?: {
    accounts: { user_id: number | null; dir: string; username: string | null; role: string | null; files: number; bytes: number }[]
    accounts_total: number
    files_total: number
    bytes_total: number
    note?: string
  }
  components?: Record<string, { included: boolean; bytes?: number; files?: number; note?: string }>
  files?: { path: string; bytes: number; files?: number; mtime?: string }[]
  archive?: { name: string; bytes: number; sha256: string | null; form: string; verified: boolean }
  offsite?: { tar: string; remote: string | null; archive_name: string | null }
  restic?: { status: string; snapshot: string | null; check: string; offsite: string }
}
export interface SourceArchive {
  name: string
  tier: 'utama' | 'weekly' | 'monthly' | 'polos' | string
  kind?: ArchiveKind
  bytes: number
  encrypted: boolean
  mtime: string
  sha256: string | null
  manifest: BackupManifest | null
}
export interface ResticSnapshot {
  id: string
  short_id: string
  time: string
  hostname?: string
  tags: string[]
  paths: number
  summary?: { total_files_processed?: number | null; total_bytes_processed?: number | null; data_added?: number | null }
}
export interface OffsiteArchive {
  name: string
  kind?: ArchiveKind
  bytes: number | null
  mtime: string | null
  sha256?: string | null
  manifest?: BackupManifest | null
}
export interface PreRestorePoint {
  name: string
  created_at: string | null
  bytes: number
  files: { path: string; bytes: number }[]
  source: string | null
  scope: string | null
  request_id: string | null
}
export interface BackupSources {
  available: boolean
  generated_at: string | null
  archives: SourceArchive[]
  plain_archives: SourceArchive[]
  pre_restore: PreRestorePoint[]
  restic: { available: boolean; repo?: string; location?: 'drive' | 'server'; snapshots: ResticSnapshot[]; error?: string | null }
  offsite: { available: boolean; remote?: string; archives: OffsiteArchive[]; error?: string | null }
  disk: { free_bytes?: number; total_bytes?: number }
}

export interface WorkspaceUsage {
  bytes: number
  files: number
}

export interface WorkspaceDirectoryPage extends FileNode {
  type: 'dir'
  children: FileNode[]
  next_offset: number | null
}

export interface WorkspaceOverview {
  tree: WorkspaceDirectoryPage
  usage: WorkspaceUsage
  quota_mb: number
}

/** Permintaan tambahan kuota penyimpanan (user -> admin). */
export interface StorageQuotaRequest {
  id: number
  created_at: string
  user_id: number
  user_name: string
  user_email: string
  user_role: string
  current_quota_mb: number
  used_mb: number
  requested_mb: number
  reason: string
  status: 'pending' | 'approved' | 'rejected'
  decided_at: string | null
  decided_by_email: string
  granted_mb: number | null
  decision_note: string
}

/** Status kuota ringan untuk banner global (GET /interactive/workspace/quota). */
export interface StorageQuotaStatus {
  /** null = belum dipindai sejak backend menyala (maks 5 menit). */
  used_mb: number | null
  /** 0 = tanpa batas. */
  quota_mb: number
  percent: number
  over: boolean
  /** true = kuota penuh MENOLAK unggahan & job/sesi baru. */
  hard_limit: boolean
  stages: number[]
  request_max_mb: number
  latest_request: StorageQuotaRequest | null
}

/** Satu item di tempat sampah Penyimpanan (masih terhitung kuota). */
export interface WorkspaceTrashItem {
  token: string
  path: string
  name: string
  type: 'file' | 'dir'
  deleted_at: number
  size: number
}

export interface WorkspaceTrash {
  items: WorkspaceTrashItem[]
  retention_days: number
}

export interface InteractivePushResult {
  branch: string
  committed: boolean
  detail: string
}

export interface ResourceSample {
  id: number
  ts: string
  job_id: number | null
  cpu_percent: number | null
  memory_used_mb: number | null
  gpu_index: number | null
  gpu_util_percent: number | null
  gpu_mem_used_mb: number | null
  gpu_mem_total_mb: number | null
  gpu_temperature_c: number | null
  gpu_power_w: number | null
  unavailable_metrics?: string[] | null
}

export interface Gpu {
  index: number
  name: string
  uuid: string
  util_percent: number
  mem_used_mb: number
  mem_total_mb: number
  mem_free_mb: number
  temperature_c: number
  power_w: number
}

export interface SystemSnapshot {
  timestamp: string
  cpu_percent: number
  cpu_cores: number
  memory_used_mb: number
  memory_total_mb: number
  gpu_available: boolean
  gpus: Gpu[]
}

export interface MonitoringOverview {
  system: SystemSnapshot
  jobs_queued: number
  jobs_running: number
  jobs_succeeded: number
  jobs_failed: number
  enforce_gpu: boolean
  max_concurrent_jobs: number
  interactive_sessions?: number
  queue_position?: number | null
  queue_total?: number | null
}

// Sesi interaktif aktif (untuk monitoring admin).
export interface InteractiveSessionAdmin {
  session_id: string
  gpu_index: number
  busy: boolean
  execution_count: number
  idle_seconds: number
  age_seconds?: number
  expires_in_seconds?: number | null
  user_id: number
  created_at: number
  has_project: boolean
  owner_name: string | null
  owner_email: string | null
  vram_used_mb?: number
  vram_budget_mb?: number
  ram_used_mb?: number
}

export interface JobLogs {
  job_id: number
  total_lines?: number
  lines: string[]
  message?: string
}

export interface Capabilities {
  enforce_gpu: boolean
  allow_cpu_fallback: boolean
  require_cuda_preflight: boolean
  gpu_min_free_memory_mb: number
  max_concurrent_jobs: number
  scheduler_mode: string
  job_execution_enabled: boolean
  gpu_count: number
  gpus: Gpu[]
  busy_gpus: number[]
  running_jobs: number[]
  secret_key_safe: boolean
  python_versions?: string[]
  python_default?: string
  multi_gpu_allowed?: boolean
  policy?: {
    student_max_concurrent_jobs: number
    student_max_gpu_memory_mb: number
    student_max_time_limit_seconds: number
    student_daily_gpu_seconds_quota: number
    default_time_limit_seconds: number
    max_upload_size_mb: number
    auto_pip_install: boolean
    dosen_default_priority: number
    dosen_max_priority: number
    student_priority_locked: boolean
    allowed_git_hosts: string[]
  }
}

// ----- 2FA / TOTP (opt-in) -----
export interface MfaStatus {
  enabled: boolean
  enrolled_at: string | null
  recovery_remaining: number
  supported: boolean
}

export interface MfaSetup {
  secret: string
  otpauth_uri: string
  qr_svg: string
}

export interface MfaEnableResult {
  enabled: boolean
  recovery_codes: string[]
}

// --- Ruang Kelas ---
export type ClassMemberRole = 'pengajar' | 'mahasiswa'

export interface ClassroomSummary {
  id: number
  name: string
  description: string
  my_role: ClassMemberRole | 'admin'
  can_manage: boolean
  code: string | null
  join_enabled: boolean
  archived: boolean
  teachers: string[]
  student_count: number
  teacher_count: number
  created_at: string
  gpu_bonus_seconds: number
  gpu_bonus_start: string | null
  gpu_bonus_end: string | null
  gpu_bonus_active: boolean
  gpu_bonus_max_seconds: number | null
}

export interface ClassMemberItem {
  user_id: number
  name: string
  username: string | null
  email: string | null
  account_role: UserRole
  role: ClassMemberRole
  joined_at: string
}

export interface ClassroomDetail extends ClassroomSummary {
  members: ClassMemberItem[]
}

export interface ClassMembersAddResult {
  added: string[]
  already: string[]
  not_found: string[]
  ambiguous: string[]
}

export interface ClassMaterial {
  id: number
  title: string
  description: string
  kind: 'file' | 'dir'
  name: string
  size_bytes: number
  file_count: number
  created_by: string | null
  created_at: string
  my_copy_path: string | null
  my_copied_at: string | null
  copy_count: number | null
}

/** Folder Kelas/<nama>/ milik user di Penyimpanan (ruang kerja kelas). */
export interface ClassWorkspace {
  path: string
  folder: string
  monitored: boolean
}

/** Ubin Pantau Kelas: ringkasan isi folder kelas seorang mahasiswa. */
export interface ClassMonitorStudent {
  user_id: number
  name: string
  username: string | null
  devbox_state: DevboxState
  last_seen_at?: string | null
  exists: boolean
  file_count: number
  total_bytes: number
  last_file: string | null
  /** Epoch detik. */
  last_modified: number | null
  snippet: string | null
  truncated: boolean
}

export interface ClassMonitorEntry {
  name: string
  type: 'dir' | 'file'
  size: number
  modified: number
}

export interface ClassMonitorFile {
  path: string
  size: number
  modified: number
  language: string
  content: string | null
  reason: 'too_large' | 'binary' | null
}

export interface ClassCandidate {
  id: number
  name: string
  username: string | null
  email: string
  account_role: UserRole
}


// --- Hosting Web pengguna ("Web Saya") ---
export type WebRuntime = 'node' | 'python' | 'static'
export type WebStatus = 'pending' | 'approved' | 'rejected' | 'suspended' | 'expired'
export type WebRunState = 'stopped' | 'deploying' | 'running' | 'error'

export interface WebApp {
  id: number
  user_id: number
  name: string
  slug: string
  description: string
  runtime: WebRuntime
  source_dir: string
  install_cmd: string
  start_cmd: string
  app_port: number
  lan_enabled: boolean
  lan_port: number | null
  lan_url: string
  tunnel_enabled: boolean
  tunnel_configured: boolean
  /** Nilai "Service" di Public Hostname Cloudflare, mis. http://app:8080. */
  tunnel_service: string
  env_keys: string[]
  cpu: number
  ram_mb: number
  allow_lan_egress: boolean
  status: WebStatus
  run_state: WebRunState
  want_running: boolean
  admin_note: string
  last_error: string
  approved_at: string | null
  expires_at: string | null
  extension_requested_at: string | null
  last_deploy_at: string | null
  created_at: string | null
  stats: { cpu: string; mem: string } | null
  owner?: { id: number; name: string; username: string | null; email: string; role: UserRole }
}

export interface WebRuntimeDefault {
  label: string
  install_cmd: string
  start_cmd: string
  app_port: number
}

export interface WebLimits {
  enabled: boolean
  max_web_apps: number
  used: number
  cpu: number
  ram_mb: number
  valid_days: number
  lan_available: boolean
  lan_host: string
  port_range: [number, number]
  firewall_ok: boolean
}

export interface WebAppsResponse {
  apps: WebApp[]
  limits: WebLimits
  runtimes: Record<WebRuntime, WebRuntimeDefault>
  terms: string[]
  terms_version: string
}

export interface WebAppCreate {
  name: string
  description?: string
  runtime: WebRuntime
  source_dir?: string
  install_cmd?: string
  start_cmd?: string
  app_port?: number
  lan_enabled: boolean
  tunnel_enabled: boolean
  accept_terms: boolean
}

export interface WebAppUpdate {
  description?: string
  runtime?: WebRuntime
  source_dir?: string
  install_cmd?: string
  start_cmd?: string
  app_port?: number
  lan_enabled?: boolean
  tunnel_enabled?: boolean
  tunnel_token?: string
  env_set?: Record<string, string>
  env_unset?: string[]
}

export interface WebAppLogs {
  app: string
  install: string
  tunnel: string
}

export interface AdminWebAppsResponse {
  apps: WebApp[]
  approved_total: number
  max_total: number
  allow_lan_egress: boolean
  lan_available: boolean
  lan_host: string
  firewall: { ok: boolean; message: string }
}
