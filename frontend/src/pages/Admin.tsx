import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'

import ModelMultiSelect, { parseModelList } from '../components/ModelMultiSelect'
import RefreshButton from '../components/RefreshButton'
import Spinner from '../components/Spinner'
import { IconActivity, IconShield, IconTerminal } from '../components/icons'
import { ApiError, api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { cn, formatDateTime } from '../lib/format'
import type { AssistantModelInfo, AuditFilter, OllamaKey, OllamaKeyCreated, SystemSettings, User, UserRole, VramBorrowProject, VramPocketStatus } from '../lib/types'

// Sama dengan batas backend (schemas/admin.py: announcement_text max_length=2000). Dihitung
// per karakter Unicode seperti Python, jadi emoji dihitung 1.
const ANNOUNCEMENT_MAX = 2000
const panjangTeks = (s: string) => [...s].length

type FieldType = 'number' | 'bool'
type FieldUnit = 'time' | 'mem'
type FieldGroup = 'umum' | 'mahasiswa' | 'dosen' | 'admin' | 'web'

const FIELDS: {
  key: keyof SystemSettings
  label: string
  type: FieldType
  unit?: FieldUnit
  group: FieldGroup
}[] = [
  // Umum & sistem
  { key: 'enforce_gpu', label: 'Wajib GPU (tolak CPU)', type: 'bool', group: 'umum' },
  {
    key: 'auto_pip_install',
    label: 'Auto install requirements.txt',
    type: 'bool',
    group: 'umum',
  },
  {
    key: 'max_concurrent_jobs',
    label: 'Maks job paralel (total sistem)',
    type: 'number',
    group: 'umum',
  },
  {
    key: 'default_job_time_limit_seconds',
    label: 'Batas waktu default',
    type: 'number',
    unit: 'time',
    group: 'umum',
  },
  {
    key: 'min_job_time_limit_seconds',
    label: 'Batas waktu minimum',
    type: 'number',
    unit: 'time',
    group: 'umum',
  },
  {
    key: 'max_job_time_limit_seconds',
    label: 'Batas waktu maksimum',
    type: 'number',
    unit: 'time',
    group: 'umum',
  },
  {
    key: 'runtime_safety_factor',
    label: 'Faktor pengaman estimasi (×)',
    type: 'number',
    group: 'umum',
  },
  // Mahasiswa
  {
    key: 'student_max_concurrent_jobs',
    label: 'Maks job/sesi paralel',
    type: 'number',
    group: 'mahasiswa',
  },
  {
    key: 'student_daily_gpu_seconds_quota',
    label: 'Kuota GPU / hari (0 = off)',
    type: 'number',
    unit: 'time',
    group: 'mahasiswa',
  },
  {
    key: 'student_max_gpu_memory_mb',
    label: 'Plafon VRAM (0 = penuh)',
    type: 'number',
    unit: 'mem',
    group: 'mahasiswa',
  },
  {
    key: 'student_max_ram_mb',
    label: 'Plafon RAM (0 = penuh)',
    type: 'number',
    unit: 'mem',
    group: 'mahasiswa',
  },
  {
    key: 'student_max_cpu_threads',
    label: 'Maks thread CPU (0 = default)',
    type: 'number',
    group: 'mahasiswa',
  },
  {
    key: 'student_max_storage_mb',
    label: 'Kuota penyimpanan (0 = tanpa batas)',
    type: 'number',
    unit: 'mem',
    group: 'mahasiswa',
  },
  {
    key: 'student_max_web_apps',
    label: 'Maks web di Web Saya (0 = tanpa batas)',
    type: 'number',
    group: 'mahasiswa',
  },
  // Dosen
  {
    key: 'dosen_max_concurrent_jobs',
    label: 'Maks job/sesi paralel',
    type: 'number',
    group: 'dosen',
  },
  {
    key: 'dosen_daily_gpu_seconds_quota',
    label: 'Kuota GPU / hari (0 = off)',
    type: 'number',
    unit: 'time',
    group: 'dosen',
  },
  {
    key: 'class_gpu_bonus_max_seconds',
    label: 'Maks tambahan GPU kelas / hari yang boleh diberi dosen (0 = tidak boleh)',
    type: 'number',
    unit: 'time',
    group: 'dosen',
  },
  {
    key: 'dosen_max_gpu_memory_mb',
    label: 'Plafon VRAM (0 = penuh)',
    type: 'number',
    unit: 'mem',
    group: 'dosen',
  },
  {
    key: 'dosen_max_ram_mb',
    label: 'Plafon RAM (0 = penuh)',
    type: 'number',
    unit: 'mem',
    group: 'dosen',
  },
  {
    key: 'dosen_max_cpu_threads',
    label: 'Maks thread CPU (0 = default)',
    type: 'number',
    group: 'dosen',
  },
  {
    key: 'dosen_max_storage_mb',
    label: 'Kuota penyimpanan (0 = tanpa batas)',
    type: 'number',
    unit: 'mem',
    group: 'dosen',
  },
  {
    key: 'dosen_max_web_apps',
    label: 'Maks web di Web Saya (0 = tanpa batas)',
    type: 'number',
    group: 'dosen',
  },
  // Admin biasa (super admin selalu bebas)
  {
    key: 'admin_max_concurrent_jobs',
    label: 'Maks job/sesi paralel (0 = off)',
    type: 'number',
    group: 'admin',
  },
  {
    key: 'admin_daily_gpu_seconds_quota',
    label: 'Kuota GPU / hari (0 = off)',
    type: 'number',
    unit: 'time',
    group: 'admin',
  },
  {
    key: 'admin_max_gpu_memory_mb',
    label: 'Plafon VRAM (0 = penuh)',
    type: 'number',
    unit: 'mem',
    group: 'admin',
  },
  {
    key: 'admin_max_ram_mb',
    label: 'Plafon RAM (0 = penuh)',
    type: 'number',
    unit: 'mem',
    group: 'admin',
  },
  {
    key: 'admin_max_cpu_threads',
    label: 'Maks thread CPU (0 = default)',
    type: 'number',
    group: 'admin',
  },
  {
    key: 'admin_max_storage_mb',
    label: 'Kuota penyimpanan (0 = tanpa batas)',
    type: 'number',
    unit: 'mem',
    group: 'admin',
  },
  {
    key: 'admin_max_web_apps',
    label: 'Maks web di Web Saya (0 = tanpa batas)',
    type: 'number',
    group: 'admin',
  },
  // Hosting Web ("Web Saya")
  {
    key: 'web_allow_lan_egress',
    label: 'Web boleh menghubungi jaringan kampus & layanan internal server',
    type: 'bool',
    group: 'web',
  },
  {
    key: 'web_max_total',
    label: 'Maks web disetujui di seluruh server (0 = tanpa batas)',
    type: 'number',
    group: 'web',
  },
  {
    key: 'web_valid_days',
    label: 'Masa berlaku bawaan (hari, 0 = tanpa batas)',
    type: 'number',
    group: 'web',
  },
  {
    key: 'web_cpu',
    label: 'CPU per web (vCPU, 0 = tanpa batas)',
    type: 'number',
    group: 'web',
  },
  {
    key: 'web_ram_mb',
    label: 'RAM per web (0 = tanpa batas)',
    type: 'number',
    unit: 'mem',
    group: 'web',
  },
]

const GROUPS: { id: FieldGroup; title: string; note?: string }[] = [
  { id: 'umum', title: 'Umum & Sistem' },
  { id: 'mahasiswa', title: 'Batas Mahasiswa' },
  { id: 'dosen', title: 'Batas Dosen' },
  {
    id: 'admin',
    title: 'Batas Admin (biasa)',
    note: 'Super admin selalu bebas dari semua batas & merupakan pengendalinya.',
  },
  {
    id: 'web',
    title: 'Hosting Web (Web Saya)',
    note:
      'Bawaan untuk semua peran; dapat diubah per pengguna di Pengguna → Kelola Kebijakan. ' +
      'Lalu lintas ke internet selalu boleh dan kirim email langsung (port 25) selalu diblokir. ' +
      'Bila kotak akses jaringan kampus tidak dicentang, web tidak bisa menghubungi jaringan kampus, ' +
      'VM lain, maupun layanan di server ini; pengecualian per web diberikan di menu Hosting Web.',
  },
]

const TIME_UNITS: { label: string; factor: number }[] = [
  { label: 'detik', factor: 1 },
  { label: 'menit', factor: 60 },
  { label: 'jam', factor: 3600 },
]
const MEM_UNITS: { label: string; factor: number }[] = [
  { label: 'MiB', factor: 1 },
  { label: 'GiB', factor: 1024 },
]

function UnitField({
  label,
  value,
  kind,
  onChange,
}: {
  label: string
  value: number
  kind: FieldUnit
  onChange: (base: number) => void
}) {
  const units = kind === 'time' ? TIME_UNITS : MEM_UNITS
  // Default tampilan: jam untuk waktu, GB untuk memori.
  const [unitIdx, setUnitIdx] = useState(units.length - 1)
  const factor = units[unitIdx].factor
  const display = value === 0 ? 0 : value / factor
  return (
    <div>
      <label className="label">{label}</label>
      <div className="flex gap-2">
        <input
          type="number"
          min={0}
          step="any"
          className="input flex-1"
          value={Number.isFinite(display) ? display : 0}
          onChange={(e) => onChange(Math.max(0, Number(e.target.value)) * factor)}
        />
        <select
          className="input w-24"
          value={unitIdx}
          onChange={(e) => setUnitIdx(Number(e.target.value))}
        >
          {units.map((u, i) => (
            <option key={u.label} value={i}>
              {u.label}
            </option>
          ))}
        </select>
      </div>
    </div>
  )
}

function formatModelCaps(caps?: string[]): string {
  if (!caps || caps.length === 0) return ''
  // `completion` disembunyikan (hampir semua model punya); sisanya dipetakan ke
  // ikon/teks ringkas yang aman di dalam <option> native (teks polos).
  const peta: Record<string, string> = {
    vision: '👁',
    audio: '🔊',
    tools: '🧰',
    thinking: '🧠',
    embedding: 'embed',
  }
  const tampil = caps
    .filter((c) => c !== 'completion')
    .map((c) => peta[c] ?? c)
  return tampil.length ? ` · ${tampil.join(' ')}` : ''
}

function ModelSelect({
  label,
  value,
  models,
  onChange,
}: {
  label: string
  value: string
  models: AssistantModelInfo[]
  onChange: (v: string) => void
}) {
  const known = models.some((m) => m.name === value)
  return (
    <div>
      <label className="label">{label}</label>
      <select className="input" value={value} onChange={(e) => onChange(e.target.value)}>
        {value && !known && <option value={value}>{value} (saat ini)</option>}
        {models.map((m) => (
          <option key={m.name} value={m.name}>
            {m.name} — {m.size_gb} GB{m.parameter_size ? ` · ${m.parameter_size}` : ''}
            {formatModelCaps(m.capabilities)}
          </option>
        ))}
      </select>
    </div>
  )
}

export default function Admin() {
  const { user } = useAuth()
  const qc = useQueryClient()
  const settingsQ = useQuery({
    queryKey: ['settings'],
    queryFn: api.getSettings,
    enabled: user?.role === 'admin',
  })
  const modelsQ = useQuery({
    queryKey: ['assistant-models'],
    queryFn: api.getAssistantModels,
    enabled: user?.role === 'admin',
  })
  const maintQ = useQuery({
    queryKey: ['maintenance-mode'],
    queryFn: api.getMaintenanceMode,
    enabled: user?.role === 'admin',
    refetchInterval: 30_000,
  })
  const maintMutation = useMutation({
    mutationFn: ({ active, message }: { active: boolean; message?: string }) =>
      api.setMaintenanceMode(active, message),
    onSuccess: (data) => {
      setMsg(
        data.active
          ? 'Mode pemeliharaan AKTIF — pekerjaan baru ditahan.'
          : 'Mode pemeliharaan dimatikan — platform normal kembali.',
      )
      setError(null)
      void qc.invalidateQueries({ queryKey: ['maintenance-mode'] })
      void qc.invalidateQueries({ queryKey: ['announcement'] })
    },
    onError: (err) =>
      setError(err instanceof ApiError ? err.message : 'Gagal mengubah mode pemeliharaan.'),
  })

  const [form, setForm] = useState<SystemSettings | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [maintMsg, setMaintMsg] = useState('')

  useEffect(() => {
    if (settingsQ.data) setForm(settingsQ.data)
  }, [settingsQ.data])

  const mutation = useMutation({
    mutationFn: (payload: Partial<SystemSettings>) => api.updateSettings(payload),
    onSuccess: (data) => {
      setForm(data)
      setMsg('Tersimpan & berlaku langsung.')
      setError(null)
      void qc.invalidateQueries({ queryKey: ['settings'] })
      void qc.invalidateQueries({ queryKey: ['capabilities'] })
    },
    onError: (err) =>
      setError(err instanceof ApiError ? err.message : 'Gagal menyimpan.'),
  })

  // Pengumuman punya mutasi & pesan sendiri: pesan muncul tepat di samping tombolnya
  // (dulu hanya di dasar halaman sehingga gagal simpan tampak seperti tidak terjadi apa-apa).
  const [announceInfo, setAnnounceInfo] = useState<{ ok: boolean; text: string } | null>(null)
  const announceMutation = useMutation({
    mutationFn: (payload: Partial<SystemSettings>) => api.updateSettings(payload),
    onSuccess: (data) => {
      setForm(data)
      setAnnounceInfo({
        ok: true,
        text: String(data.announcement_text ?? '').trim()
          ? 'Pengumuman tersimpan dan tampil untuk semua pengguna.'
          : 'Pengumuman dihapus.',
      })
      void qc.invalidateQueries({ queryKey: ['settings'] })
      void qc.invalidateQueries({ queryKey: ['announcement'] })
    },
    onError: (err) =>
      setAnnounceInfo({
        ok: false,
        text:
          err instanceof ApiError && err.status === 422
            ? `Gagal menyimpan: pengumuman maksimal ${ANNOUNCEMENT_MAX} karakter.`
            : err instanceof ApiError
              ? `Gagal menyimpan: ${err.message}`
              : 'Gagal menyimpan pengumuman.',
      }),
  })

  if (user?.role !== 'admin') {
    return <div className="card-pad text-rose-600">Akses ditolak (admin saja).</div>
  }
  if (!form) return <Spinner label="Memuat pengaturan…" className="p-6" />

  const setField = (key: keyof SystemSettings, value: number | boolean | string) =>
    setForm({ ...form, [key]: value })
  const models = modelsQ.data ?? []

  const renderField = (f: (typeof FIELDS)[number]) =>
    f.type === 'bool' ? (
      <label key={f.key} className="flex items-center gap-3 text-sm text-slate-700">
        <input
          type="checkbox"
          checked={Boolean(form[f.key])}
          onChange={(e) => setField(f.key, e.target.checked)}
          className="h-4 w-4 rounded border-slate-300"
        />
        {f.label}
      </label>
    ) : f.unit ? (
      <UnitField
        key={f.key}
        label={f.label}
        kind={f.unit}
        value={Number(form[f.key])}
        onChange={(base) => setField(f.key, base)}
      />
    ) : (
      <div key={f.key}>
        <label className="label">{f.label}</label>
        <input
          type="number"
          className="input"
          min={0}
          step={f.key === 'runtime_safety_factor' ? 0.1 : f.key === 'web_cpu' ? 0.5 : 1}
          value={Number(form[f.key])}
          onChange={(e) => setField(f.key, Number(e.target.value))}
        />
      </div>
    )

  return (
    <div className="space-y-6">
      <div>
        <h1 className="gradient-text text-2xl font-bold">Pengaturan Sistem</h1>
        <p className="text-sm text-slate-500">
          Hanya admin. Batas waktu, VRAM, RAM, CPU &amp; kuota GPU per peran —
          perubahan berlaku langsung tanpa restart.
        </p>
      </div>

      {/* Pengumuman platform (banner semua user) */}
      <section className="card-pad space-y-3">
        <div>
          <h2 className="text-sm font-semibold text-slate-800">Pengumuman Platform</h2>
          <p className="text-xs text-slate-500">
            Tampil sebagai banner untuk SEMUA user (mis. jadwal maintenance).
            Kosongkan lalu simpan untuk menghapus.
          </p>
        </div>
        <textarea
          className="textarea min-h-20 w-full"
          placeholder="mis. Server maintenance Jumat 22.00–23.00 WITA — job yang antri akan dilanjutkan otomatis."
          value={String(form.announcement_text ?? '')}
          onChange={(e) => {
            setField('announcement_text', e.target.value)
            setAnnounceInfo(null)
          }}
        />
        {(() => {
          const n = panjangTeks(String(form.announcement_text ?? ''))
          return (
            <p
              className={cn(
                'text-right text-xs tabular-nums',
                n > ANNOUNCEMENT_MAX ? 'font-semibold text-rose-600' : 'text-slate-500',
              )}
            >
              {n.toLocaleString('id-ID')}/{ANNOUNCEMENT_MAX.toLocaleString('id-ID')} karakter
              {n > ANNOUNCEMENT_MAX &&
                ` — kelebihan ${(n - ANNOUNCEMENT_MAX).toLocaleString('id-ID')}, persingkat dulu`}
            </p>
          )
        })()}
        <div className="flex flex-wrap items-center gap-2">
          <label className="label mb-0">Level:</label>
          {(['info', 'warning', 'danger'] as const).map((lv) => (
            <button
              key={lv}
              type="button"
              onClick={() => setField('announcement_level', lv)}
              className={cn(
                'rounded-full px-3 py-1 text-xs font-semibold ring-1 ring-inset transition',
                lv === 'info' && 'bg-brand-50 text-brand-700 ring-brand-600/20',
                lv === 'warning' && 'bg-amber-50 text-amber-700 ring-amber-600/20',
                lv === 'danger' && 'bg-rose-50 text-rose-700 ring-rose-600/20',
                form.announcement_level === lv
                  ? 'ring-2 brightness-110'
                  : 'opacity-60 hover:opacity-100',
              )}
            >
              {lv === 'info' ? 'Info' : lv === 'warning' ? 'Peringatan' : 'Penting'}
            </button>
          ))}
          <button
            type="button"
            onClick={() => {
              setAnnounceInfo(null)
              announceMutation.mutate({
                announcement_text: String(form.announcement_text ?? ''),
                announcement_level: String(form.announcement_level ?? 'info'),
              })
            }}
            disabled={
              announceMutation.isPending ||
              panjangTeks(String(form.announcement_text ?? '')) > ANNOUNCEMENT_MAX
            }
            className="btn-primary ml-auto !px-4 !py-1.5 text-sm"
          >
            {announceMutation.isPending ? 'Menyimpan…' : 'Simpan pengumuman'}
          </button>
        </div>
        {announceInfo && (
          <p
            role="status"
            className={cn(
              'rounded-lg px-3 py-2 text-sm ring-1 ring-inset',
              announceInfo.ok
                ? 'bg-emerald-50 text-emerald-700 ring-emerald-600/20'
                : 'bg-rose-50 text-rose-700 ring-rose-600/20',
            )}
          >
            {announceInfo.text}
          </p>
        )}
      </section>

      {/* Mode pemeliharaan: tahan pekerjaan BARU tanpa mengganggu yang berjalan */}
      <section
        className={cn(
          'card-pad space-y-3',
          maintQ.data?.active && 'ring-2 ring-inset ring-amber-500/40',
        )}
      >
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-slate-800">Mode Pemeliharaan</h2>
            <p className="text-xs text-slate-500">
              Menahan job &amp; sesi interaktif BARU (admin tetap bisa). Job dan kernel
              yang sedang berjalan TIDAK diganggu — pakai ini agar server sepi sebelum
              restart atau pembaruan.
            </p>
          </div>
          <button
            type="button"
            onClick={() =>
              maintMutation.mutate({ active: !maintQ.data?.active, message: maintMsg })
            }
            disabled={maintMutation.isPending || maintQ.isLoading}
            className={cn(
              'btn-primary !px-4 !py-1.5 text-sm',
              maintQ.data?.active && '!bg-rose-600 hover:!bg-rose-700',
            )}
          >
            {maintQ.data?.active ? 'Matikan pemeliharaan' : 'Nyalakan pemeliharaan'}
          </button>
        </div>
        {maintQ.data?.active ? (
          <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800 ring-1 ring-inset ring-amber-600/20">
            AKTIF sejak{' '}
            {maintQ.data.since
              ? new Date(maintQ.data.since).toLocaleString('id-ID')
              : '—'}
            . Pesan yang dilihat pengguna: “{maintQ.data.message}”
          </p>
        ) : (
          <input
            className="input w-full"
            placeholder="Pesan untuk pengguna (opsional — kosongkan untuk memakai teks bawaan)"
            value={maintMsg}
            onChange={(e) => setMaintMsg(e.target.value)}
          />
        )}
      </section>

      {GROUPS.map((g) => (
        <section key={g.id} className="card-pad space-y-4">
          <div>
            <h2 className="text-sm font-semibold text-slate-800">{g.title}</h2>
            {g.note && <p className="text-xs text-slate-500">{g.note}</p>}
          </div>
          <div className="grid gap-4 md:grid-cols-2">
            {FIELDS.filter((f) => f.group === g.id).map(renderField)}
          </div>
        </section>
      ))}

      <section className="card-pad space-y-4">
        <div>
          <h2 className="text-sm font-semibold text-slate-800">Model Asisten AI (per peran)</h2>
          <p className="text-xs text-slate-500">
            Model Ollama untuk Asisten AI notebook &amp; Copilot Chat di devbox. Boleh centang
            beberapa: ★ utama dipakai Asisten web, semua yang dicentang tampil di devbox. Makin
            besar = makin pintar tapi makin berat VRAM. Berlaku langsung setelah disimpan.
          </p>
          <p className="mt-1 text-xs text-slate-400">
            Kemampuan model: 👁 vision · 🔊 audio · 🧰 tools · 🧠 thinking · embed = embedding.
          </p>
        </div>
        <div className="grid gap-4 md:grid-cols-2">
          <div>
            <label className="label">Mahasiswa (disarankan ringan)</label>
            <ModelMultiSelect
              value={parseModelList(form.assistant_model_student)}
              models={models}
              onChange={(v) => setField('assistant_model_student', v.join(','))}
              emptyHint="Kosong → Asisten web pakai model bawaan server, devbox menampilkan semua model 🧰 tools."
            />
          </div>
          <div>
            <label className="label">Dosen</label>
            <ModelMultiSelect
              value={parseModelList(form.assistant_model_dosen)}
              models={models}
              onChange={(v) => setField('assistant_model_dosen', v.join(','))}
              emptyHint="Kosong → Asisten web pakai model bawaan server, devbox menampilkan semua model 🧰 tools."
            />
          </div>
          <div>
            <label className="label">Admin / Super Admin</label>
            <ModelMultiSelect
              value={parseModelList(form.assistant_model_admin)}
              models={models}
              onChange={(v) => setField('assistant_model_admin', v.join(','))}
              emptyHint="Kosong → Asisten web pakai model bawaan server, devbox menampilkan semua model 🧰 tools."
            />
          </div>
          <ModelSelect
            label="Vision (input gambar) — dipakai otomatis saat ada gambar"
            value={form.assistant_model_vision}
            models={models}
            onChange={(v) => setField('assistant_model_vision', v)}
          />
        </div>
        {modelsQ.isError && (
          <p className="text-xs text-amber-600">
            Tak bisa memuat daftar model (Ollama tak terjangkau). Nilai saat ini tetap dipakai.
          </p>
        )}
      </section>

      {error && (
        <div className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700 ring-1 ring-inset ring-rose-600/20">
          {error}
        </div>
      )}
      {msg && (
        <div className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-700 ring-1 ring-inset ring-emerald-600/20">
          {msg}
        </div>
      )}

      <div className="flex gap-2">
        <button
          className="btn-primary"
          disabled={mutation.isPending}
          onClick={() => {
            setMsg(null)
            mutation.mutate(form)
          }}
        >
          {mutation.isPending ? 'Menyimpan…' : 'Simpan'}
        </button>
        <RefreshButton onRefresh={() => settingsQ.refetch()} label="Muat ulang" />
      </div>

      <VramPocketPanel />

      <UsageStats />

      <DevboxSummary />
    </div>
  )
}

const gb = (mb: number) => (mb / 1024).toFixed(1)

function VramPocketPanel() {
  const { user } = useAuth()
  const qc = useQueryClient()
  const isSuper = Boolean(user?.is_superadmin)
  const q = useQuery({
    queryKey: ['vram-pocket'],
    queryFn: api.getVramPocket,
    refetchInterval: 5000,
  })
  const [size, setSize] = useState<string>('')
  const [err, setErr] = useState<string | null>(null)
  const data = q.data
  useEffect(() => {
    if (data && size === '') setSize(gb(data.size_mb))
  }, [data, size])
  const m = useMutation({
    mutationFn: api.updateVramPocket,
    onSuccess: (d) => {
      setErr(null)
      setSize(gb(d.size_mb))
      qc.setQueryData(['vram-pocket'], d)
    },
    onError: (e) => setErr(e instanceof ApiError ? e.message : String(e)),
  })

  return (
    <div className="space-y-3">
      <h2 className="flex items-center gap-2 text-lg font-semibold text-slate-800">
        <IconActivity className="h-5 w-5 text-brand-600" />
        ComputeHub Devbox (cadangan VRAM)
      </h2>
      <div className="card card-pad space-y-4 text-sm">
        <p className="text-xs leading-relaxed text-slate-500">
          Service computehub-devbox memegang VRAM sebesar ukuran cadangan supaya tidak keburu dipakai
          pengguna server lain. Saat kode user ComputeHub butuh VRAM, cadangan melepas
          bagiannya lebih dulu; bila cadangan habis, user memakai VRAM umum di GPU yang sama.
          Mematikan cadangan melepas semua VRAM yang dipegang dalam hitungan detik.
        </p>
        {q.isLoading || !data ? (
          <Spinner />
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-4">
              <button
                type="button"
                role="switch"
                aria-checked={data.enabled}
                disabled={!isSuper || m.isPending}
                onClick={() => m.mutate({ enabled: !data.enabled })}
                className={cn(
                  'relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition disabled:opacity-50',
                  data.enabled ? 'bg-emerald-500' : 'bg-slate-300',
                )}
              >
                <span
                  className={cn(
                    'inline-block h-5 w-5 transform rounded-full bg-white shadow transition',
                    data.enabled ? 'translate-x-5' : 'translate-x-0.5',
                  )}
                />
              </button>
              <span className="font-medium text-slate-700">
                {data.enabled ? 'Cadangan aktif' : 'Cadangan mati'}
              </span>
              <div className="flex items-center gap-2">
                <label className="text-slate-600" htmlFor="pocket-size">
                  Ukuran
                </label>
                <input
                  id="pocket-size"
                  type="number"
                  min={0}
                  max={88}
                  step={1}
                  className="input w-24"
                  value={size}
                  disabled={!isSuper}
                  onChange={(e) => setSize(e.target.value)}
                />
                <span className="text-slate-500">GB</span>
                <button
                  type="button"
                  className="btn-ghost"
                  disabled={!isSuper || m.isPending || size === gb(data.size_mb)}
                  onClick={() => {
                    const v = Number(size)
                    if (!Number.isFinite(v) || v < 0 || v > 88) {
                      setErr('Ukuran harus 0–88 GB.')
                      return
                    }
                    m.mutate({ size_gb: v })
                  }}
                >
                  Simpan ukuran
                </button>
              </div>
              <span
                className={cn(
                  'rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset',
                  data.daemon_alive
                    ? 'bg-emerald-50 text-emerald-700 ring-emerald-600/20'
                    : 'bg-red-50 text-red-700 ring-red-600/20',
                )}
              >
                {data.daemon_alive ? 'Daemon hidup' : 'Daemon tidak berjalan'}
              </span>
            </div>
            {!isSuper && (
              <p className="text-xs text-slate-500">Hanya administrator utama yang bisa mengubah.</p>
            )}
            {err && <p className="text-xs text-red-600">{err}</p>}
            {data.daemon_note && (
              <p className="text-xs text-amber-600">Catatan daemon: {data.daemon_note}</p>
            )}
            <p className="text-slate-600">
              Dipegang cadangan <b>{gb(data.held_total_mb)} GB</b> · dipakai user ComputeHub{' '}
              <b>{gb(data.ch_used_total_mb)} GB</b> · ukuran cadangan <b>{gb(data.size_mb)} GB</b>
            </p>
            <div className="grid gap-3 sm:grid-cols-2">
              {data.gpus.map((g) => {
                const pct = (mb: number) => `${Math.min(100, (mb / (g.total_mb || 1)) * 100)}%`
                const lain = Math.max(0, g.used_mb - g.held_mb - g.ch_used_mb)
                return (
                  <div key={g.index} className="rounded-lg border border-slate-200 p-3">
                    <div className="mb-2 flex justify-between text-xs text-slate-600">
                      <span className="font-semibold text-slate-700">GPU {g.index}</span>
                      <span>
                        bebas {gb(g.free_mb)} / {gb(g.total_mb)} GB
                      </span>
                    </div>
                    <div className="flex h-3 overflow-hidden rounded bg-slate-100">
                      <div className="bg-slate-400" style={{ width: pct(lain) }} />
                      <div className="bg-brand-600" style={{ width: pct(g.ch_used_mb) }} />
                      <div className="bg-emerald-400" style={{ width: pct(g.held_mb) }} />
                    </div>
                    <div className="mt-2 grid grid-cols-2 gap-x-3 text-xs text-slate-600">
                      <span>Cadangan: {gb(g.held_mb)} GB</span>
                      <span>Target: {gb(g.target_mb)} GB</span>
                      <span>User ComputeHub: {gb(g.ch_used_mb)} GB</span>
                      <span>Beban kerja: {g.ch_holders}</span>
                      <span>Pengguna lain: {gb(lain)} GB</span>
                      <span>Jatah: {gb(g.share_mb)} GB</span>
                    </div>
                  </div>
                )
              })}
            </div>
            <p className="text-xs text-slate-500">
              <span className="mr-1 inline-block h-2 w-2 rounded-sm bg-slate-400" />pengguna lain
              <span className="ml-3 mr-1 inline-block h-2 w-2 rounded-sm bg-brand-600" />user ComputeHub
              <span className="ml-3 mr-1 inline-block h-2 w-2 rounded-sm bg-emerald-400" />cadangan
              · GPU yang sedang ditempati selalu disisakan {gb(data.buffer_mb)} GB bebas.
            </p>
            <VramBorrowers data={data} isSuper={isSuper} />
          </>
        )}
      </div>
    </div>
  )
}

function VramBorrowers({ data, isSuper }: { data: VramPocketStatus; isSuper: boolean }) {
  const qc = useQueryClient()
  const [name, setName] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const [openGuide, setOpenGuide] = useState<string | null>(null)
  const rows = data.borrow?.projects ?? []
  const names = rows.map((r) => r.project)
  const onDone = (d: VramPocketStatus) => {
    setErr(null)
    qc.setQueryData(['vram-pocket'], d)
  }
  const onError = (e: unknown) => setErr(e instanceof ApiError ? e.message : String(e))
  const save = useMutation({ mutationFn: api.updateVramBorrowers, onSuccess: onDone, onError })
  const giveBack = useMutation({ mutationFn: api.returnVramBorrow, onSuccess: onDone, onError })
  const idle = data.borrow?.idle_return_seconds ?? 60

  return (
    <div className="space-y-3 border-t border-slate-200 pt-4">
      <h3 className="font-semibold text-slate-700">Peminjam cadangan (aplikasi di luar ComputeHub)</h3>
      <p className="text-xs leading-relaxed text-slate-500">
        Project Docker Compose terdaftar (mis. <code>local-ai</code>) boleh memakai VRAM cadangan
        tanpa batas waktu. Saat container-nya memakai GPU, cadangan melepas VRAM; setelah model
        di-unload (VRAM kembali 0) cadangan memegangnya lagi. Aplikasi juga bisa pinjam di muka
        sebelum memuat model lewat <code>POST /api/v1/vram-pocket/borrow</code> dari dalam
        container; pinjaman kembali otomatis {idle} detik setelah GPU project diam.
      </p>
      {rows.length === 0 && <p className="text-xs text-slate-500">Belum ada peminjam.</p>}
      {rows.map((r) => (
        <div key={r.project} className="rounded-lg border border-slate-200 p-3 text-xs text-slate-600">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-semibold text-slate-700">
              🐳 {r.project}
              {r.owner && <span className="ml-1 font-normal text-slate-500">· milik {r.owner}</span>}
            </span>
            <span>
              {r.used_total_mb > 0
                ? `memakai ${gb(r.used_total_mb)} GB (${Object.entries(r.used_mb)
                    .map(([g, mb]) => `GPU ${g}: ${gb(mb)} GB`)
                    .join(', ')})`
                : 'tidak memakai GPU · VRAM di cadangan'}
            </span>
          </div>
          {r.containers.length > 0 && <div className="mt-1">Container: {r.containers.join(', ')}</div>}
          {r.leases.map((l) => (
            <div key={l.id} className="mt-1 text-slate-500">
              Pinjam di muka {gb(l.mb)} GB di GPU {l.gpu_index} oleh {l.by || '-'} ·{' '}
              {l.dipakai ? (l.diam_detik > 0 ? `diam ${Math.round(l.diam_detik)} dtk` : 'sedang dipakai') : 'menunggu model dimuat'}
            </div>
          ))}
          <div className="mt-2 flex flex-wrap gap-2">
            <button
              type="button"
              className="btn-ghost"
              onClick={() => setOpenGuide(openGuide === r.project ? null : r.project)}
            >
              {openGuide === r.project ? 'Tutup cara pakai' : 'Cara pakai'}
            </button>
          </div>
          {openGuide === r.project && <BorrowGuide row={r} idle={idle} />}
          {isSuper && (
            <div className="mt-2 flex gap-2">
              {r.leases.length > 0 && (
                <button
                  type="button"
                  className="btn-ghost"
                  disabled={giveBack.isPending}
                  onClick={() => giveBack.mutate(r.project)}
                >
                  Kembalikan pinjaman
                </button>
              )}
              <button
                type="button"
                className="btn-ghost text-red-600"
                disabled={save.isPending}
                onClick={() => save.mutate(names.filter((n) => n !== r.project))}
              >
                Hapus peminjam
              </button>
            </div>
          )}
        </div>
      ))}
      {isSuper && (
        <div className="flex items-center gap-2">
          <input
            className="input w-56"
            placeholder="nama project compose, mis. local-ai"
            value={name}
            onChange={(e) => setName(e.target.value.toLowerCase())}
          />
          <button
            type="button"
            className="btn-ghost"
            disabled={!name.trim() || save.isPending || names.includes(name.trim())}
            onClick={() => {
              save.mutate([...names, name.trim()])
              setOpenGuide(name.trim())
              setName('')
            }}
          >
            Tambah peminjam
          </button>
        </div>
      )}
      {err && <p className="text-xs text-red-600">{err}</p>}
    </div>
  )
}

function CmdBlock({ title, note, cmd }: { title: string; note?: string; cmd: string }) {
  const [copied, setCopied] = useState(false)
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between gap-2">
        <span className="font-medium text-slate-700">{title}</span>
        <button
          type="button"
          className="btn-ghost px-2 py-0.5 text-xs"
          onClick={() => {
            void navigator.clipboard?.writeText(cmd)
            setCopied(true)
            setTimeout(() => setCopied(false), 1500)
          }}
        >
          {copied ? 'Tersalin ✓' : 'Salin'}
        </button>
      </div>
      {note && <p className="text-slate-500">{note}</p>}
      <pre className="overflow-x-auto whitespace-pre rounded bg-slate-900 p-2 font-mono text-[11px] text-slate-100">
        {cmd}
      </pre>
    </div>
  )
}

function BorrowGuide({ row, idle }: { row: VramBorrowProject; idle: number }) {
  const g = row.guide
  const c = g?.gpu_containers[0] || `${row.project}-<service-gpu>`
  const base = g?.api_base || `http://<gateway>:8088/api/v1/vram-pocket`
  const py = (path: string, body?: string) =>
    body === undefined
      ? `docker exec ${c} python3 -c "import urllib.request as u;print(u.urlopen('${base}${path}').read().decode())"`
      : `docker exec ${c} python3 -c "import urllib.request as u;print(u.urlopen(u.Request('${base}${path}',data=b'${body}',headers={'Content-Type':'application/json'})).read().decode())"`
  return (
    <div className="mt-3 space-y-3 rounded-lg bg-slate-50 p-3 dark:bg-slate-800/40">
      <p className="font-semibold text-slate-700">Cara pakai cadangan VRAM untuk project {row.project}</p>
      <ol className="list-decimal space-y-1 pl-4 text-slate-600">
        <li>
          <b>Otomatis — tidak perlu perintah.</b> Setiap container project ini
          {g && g.containers_all.length > 0 && <> ({g.containers_all.join(', ')})</>} yang memakai GPU
          langsung dilayani dari cadangan; saat VRAM-nya kembali 0, cadangan memegangnya lagi.
        </li>
        <li>
          <b>On demand.</b> Banyak server model (mis. docling, PyTorch) baru melepas VRAM setelah
          prosesnya berhenti. Nyalakan container saat dipakai dan matikan setelah selesai (jalankan di
          host, user pemilik project).
        </li>
        <li>
          <b>Pinjam di muka (opsional)</b> sebelum memuat model besar. Wajib dipanggil dari DALAM
          container project (dikenali dari IP container; dari host ditolak). Tanpa batas waktu; kembali
          otomatis {idle} detik setelah GPU project diam.
        </li>
      </ol>
      <CmdBlock
        title="Nyalakan saat dipakai"
        cmd={`docker start ${c}`}
      />
      <CmdBlock
        title="Matikan setelah selesai → VRAM kembali ke cadangan"
        cmd={`docker stop ${c}`}
      />
      <CmdBlock title="Pinjam di muka 4 GB" cmd={py('/borrow', '{"mb":4096}')} />
      <CmdBlock title="Cek status pinjaman & pemakaian" cmd={py('/borrow')} />
      <CmdBlock title="Kembalikan pinjaman" cmd={py('/return', '{}')} />
      <CmdBlock
        title="Dari kode aplikasi (Python, di dalam container)"
        note="Sama dengan perintah di atas, untuk dipasang di web/aplikasi Anda."
        cmd={`import requests
B = "${base}"
lease = requests.post(f"{B}/borrow", json={"mb": 4096}).json()  # -> lease_id, gpu
# ... muat model & proses ...
requests.post(f"{B}/return", json={"lease_id": lease["lease_id"]})`}
      />
      {g && g.gpu_containers.length === 0 && (
        <p className="text-amber-600">
          Belum ada container project ini yang terdeteksi memakai GPU. Ganti{' '}
          <code>{`${row.project}-<service-gpu>`}</code> dengan nama container yang memakai GPU.
        </p>
      )}
      {!g?.gateway && (
        <p className="text-amber-600">
          Container project ini belum berjalan, jadi alamat gateway belum diketahui. Nyalakan container-nya
          lalu buka panduan ini lagi.
        </p>
      )}
    </div>
  )
}

const ROLE_BADGE: Record<UserRole, string> = {
  admin: 'bg-brand-50 text-brand-700 ring-brand-600/20',
  dosen: 'bg-violet-50 text-violet-700 ring-violet-600/20',
  mahasiswa: 'bg-slate-100 text-slate-600 ring-slate-500/20',
}

function fmtDur(seconds: number): string {
  const s = Math.max(0, Math.round(seconds))
  if (s < 60) return `${s} dtk`
  if (s < 3600) return `${Math.round(s / 60)} mnt`
  const h = Math.floor(s / 3600)
  const m = Math.round((s % 3600) / 60)
  return m ? `${h}j ${m}m` : `${h}j`
}

function UsageStats() {
  const usageQ = useQuery({
    queryKey: ['admin-usage'],
    queryFn: api.getAdminUsage,
    refetchInterval: 20000,
  })
  const rows = usageQ.data ?? []
  const totalJobs = rows.reduce((s, u) => s + u.jobs_total, 0)
  const totalGpu = rows.reduce((s, u) => s + u.gpu_seconds_total, 0)

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="flex items-center gap-2 text-lg font-semibold text-slate-800">
          <IconActivity className="h-5 w-5 text-brand-600" />
          Statistik Pemakaian
        </h2>
        <RefreshButton onRefresh={() => usageQ.refetch()} />
      </div>

      <div className="card overflow-hidden">
        {usageQ.isLoading ? (
          <Spinner label="Memuat statistik…" className="p-6" />
        ) : rows.length === 0 ? (
          <p className="p-6 text-sm text-slate-500">Belum ada data.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200">
              <thead className="bg-slate-50">
                <tr>
                  <th className="table-th">Pengguna</th>
                  <th className="table-th">Role</th>
                  <th className="table-th text-right">Job</th>
                  <th className="table-th text-right">Sukses</th>
                  <th className="table-th text-right">Gagal</th>
                  <th className="table-th text-right">GPU hari ini</th>
                  <th className="table-th text-right">GPU total</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {rows.map((u) => (
                  <tr key={u.user_id} className="hover:bg-slate-50">
                    <td className="table-td">
                      <div className="font-semibold text-slate-800">{u.name}</div>
                      <div className="text-xs text-slate-400">{u.email}</div>
                    </td>
                    <td className="table-td">
                      <span className={cn('badge', ROLE_BADGE[u.role])}>{u.role}</span>
                    </td>
                    <td className="table-td text-right font-semibold text-slate-700">
                      {u.jobs_total}
                    </td>
                    <td className="table-td text-right text-emerald-600">
                      {u.jobs_succeeded}
                    </td>
                    <td className="table-td text-right text-rose-600">
                      {u.jobs_failed}
                    </td>
                    <td className="table-td text-right text-slate-600">
                      {fmtDur(u.gpu_seconds_24h)}
                    </td>
                    <td className="table-td text-right text-slate-600">
                      {fmtDur(u.gpu_seconds_total)}
                    </td>
                  </tr>
                ))}
              </tbody>
              <tfoot className="bg-slate-50">
                <tr>
                  <td className="table-td font-semibold text-slate-700" colSpan={2}>
                    Total
                  </td>
                  <td className="table-td text-right font-semibold text-slate-700">
                    {totalJobs}
                  </td>
                  <td className="table-td" colSpan={2} />
                  <td className="table-td text-right font-semibold text-slate-700" colSpan={2}>
                    {fmtDur(totalGpu)}
                  </td>
                </tr>
              </tfoot>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}

/** Ringkasan singkat: pemantauan & tombol Hentikan dipindah ke halaman Laporan. */
function DevboxSummary() {
  const boxesQ = useQuery({
    queryKey: ['admin-devbox'],
    queryFn: api.listDevboxes,
    refetchInterval: 30000,
  })
  const rows = boxesQ.data ?? []
  const pakaiGpu = rows.filter((b) => b.device === 'gpu').length
  return (
    <div className="space-y-3">
      <h2 className="flex items-center gap-2 text-lg font-semibold text-slate-800">
        <IconTerminal className="h-5 w-5 text-brand-600" />
        Devbox VS Code
      </h2>
      <div className="card card-pad flex flex-wrap items-center justify-between gap-3 text-sm">
        <span className="text-slate-600">
          {boxesQ.isLoading
            ? 'Memuat…'
            : rows.length === 0
              ? 'Tidak ada devbox yang menyala saat ini.'
              : `${rows.length} devbox menyala · ${pakaiGpu} memakai GPU`}
        </span>
        <Link to="/report#devbox" className="btn-ghost">
          Pantau &amp; hentikan di Laporan
        </Link>
      </div>
    </div>
  )
}

// Label aksi audit yang ramah dibaca.
const AUDIT_LABEL: Record<string, string> = {
  'user.create': 'Buat akun',
  'user.update': 'Ubah akun',
  'user.delete': 'Hapus akun',
  'password.reset': 'Reset password',
  'policy.update': 'Ubah kebijakan user',
  'settings.update': 'Ubah pengaturan global',
  'job.purge': 'Hapus permanen job',
  'maintenance.set': 'Mode pemeliharaan',
  'vram_pocket.update': 'Atur cadangan VRAM (computehub-devbox)',
  'vram_pocket.borrowers': 'Atur peminjam cadangan VRAM',
  'linux_limits.set': 'Atur batas akun Linux',
  'linux_limits.revert': 'Kembalikan batas akun Linux',
  'local_access.approve': 'Setujui akses lokal',
  'local_access.reject': 'Tolak akses lokal',
  'storage_quota.approve': 'Setujui kuota penyimpanan',
  'storage_quota.reject': 'Tolak kuota penyimpanan',
  'audit.export': 'Ekspor log audit',
  'ollama_key.create': 'Buat kunci Ollama',
  'ollama_key.update': 'Ubah kunci Ollama',
  'ollama_key.delete': 'Hapus kunci Ollama',
}

const AUDIT_GROUP_LABEL: Record<string, string> = {
  user: 'Akun (semua)',
  linux_limits: 'Batas akun Linux (semua)',
  local_access: 'Akses lokal (semua)',
  storage_quota: 'Kuota penyimpanan (semua)',
}

const AUDIT_PAGE = 100

export function OllamaKeysPanel() {
  const qc = useQueryClient()
  const [err, setErr] = useState<string | null>(null)
  const [showForm, setShowForm] = useState(false)
  const [newKey, setNewKey] = useState<OllamaKeyCreated | null>(null)
  const [copied, setCopied] = useState(false)
  const [ownerId, setOwnerId] = useState('')
  const [models, setModels] = useState<string[]>([])
  const [maxConcurrent, setMaxConcurrent] = useState(2)
  const [ratePerMin, setRatePerMin] = useState(30)
  const [maxTokens, setMaxTokens] = useState(4096)
  const [expiresAt, setExpiresAt] = useState('')
  const [note, setNote] = useState('')

  const q = useQuery({
    queryKey: ['admin-ollama-keys'],
    queryFn: () => api.listOllamaKeys(),
    refetchInterval: 60000,
    retry: false,
  })
  const activityQ = useQuery({
    queryKey: ['admin-ollama-activity'],
    queryFn: () => api.ollamaKeyActivity(),
    refetchInterval: 5000,
    retry: false,
  })
  const modelsQ = useQuery({
    queryKey: ['admin-ollama-models'],
    queryFn: () => api.ollamaModelsAvailable(),
    retry: false,
  })
  const usersQ = useQuery({
    queryKey: ['admin-users-for-ollama'],
    queryFn: () => api.listUsers(),
    retry: false,
  })

  const segarkan = () => {
    void qc.invalidateQueries({ queryKey: ['admin-ollama-keys'] })
    void qc.invalidateQueries({ queryKey: ['admin-audit'] })
  }
  const resetForm = () => {
    setOwnerId(''); setModels([]); setMaxConcurrent(2); setRatePerMin(30)
    setMaxTokens(4096); setExpiresAt(''); setNote('')
  }
  const create = useMutation({
    mutationFn: () => api.createOllamaKey({
      name: '',
      owner_user_id: ownerId ? Number(ownerId) : null,
      allowed_models: models,
      max_concurrent: maxConcurrent,
      rate_per_min: ratePerMin,
      max_tokens: maxTokens,
      expires_at: expiresAt ? new Date(expiresAt).toISOString() : null,
      note: note.trim(),
    }),
    onSuccess: (k) => {
      setErr(null); setNewKey(k); setCopied(false)
      setShowForm(false); resetForm(); segarkan()
    },
    onError: (e) => setErr(e instanceof ApiError ? e.message : 'Gagal membuat kunci.'),
  })
  const toggle = useMutation({
    mutationFn: (v: { id: number; enabled: boolean }) => api.updateOllamaKey(v.id, { enabled: v.enabled }),
    onSuccess: () => { setErr(null); segarkan() },
    onError: (e) => setErr(e instanceof ApiError ? e.message : 'Gagal mengubah kunci.'),
  })
  const del = useMutation({
    mutationFn: (id: number) => api.deleteOllamaKey(id),
    onSuccess: () => { setErr(null); segarkan() },
    onError: (e) => setErr(e instanceof ApiError ? e.message : 'Gagal menghapus kunci.'),
  })

  const rows: OllamaKey[] = q.data ?? []
  const availModels = modelsQ.data ?? []
  const users: User[] = usersQ.data ?? []
  const belumAda = q.error instanceof ApiError && q.error.status === 404
  const activity = activityQ.data
  const inflightById = new Map<number, number>((activity?.keys ?? []).map((k) => [k.id, k.inflight]))
  const activeOwners = rows
    .filter((k) => (inflightById.get(k.id) ?? 0) > 0)
    .map((k) => k.owner_name || k.name || `#${k.id}`)

  const buildShareText = (k: OllamaKeyCreated): string => {
    const base = window.location.origin
    const modelList = k.allowed_models.length > 0 ? k.allowed_models.join(', ') : '(semua model)'
    const firstModel = k.allowed_models[0] || 'qwen2.5:7b-instruct'
    const lines = [
      '=== Akses Ollama ComputeHub ===',
      `Pemilik   : ${k.owner_name || k.name || '-'}`,
    ]
    if (k.owner_role) lines.push(`Role      : ${k.owner_role}`)
    if (k.owner_nim) lines.push(`NIM       : ${k.owner_nim}`)
    if (k.owner_email) lines.push(`Email     : ${k.owner_email}`)
    lines.push(
      '',
      `Alamat    : ${base}/v1   (OpenAI-compatible)`,
      `API Key   : ${k.key}`,
      `Model     : ${modelList}`,
      '',
      'Contoh (Python OpenAI SDK):',
      'from openai import OpenAI',
      `client = OpenAI(base_url="${base}/v1", api_key="${k.key}")`,
      'r = client.chat.completions.create(',
      `    model="${firstModel}",`,
      '    messages=[{"role": "user", "content": "Halo"}],',
      ')',
      'print(r.choices[0].message.content)',
      '',
      'Contoh (curl):',
      `curl ${base}/v1/chat/completions \\`,
      `  -H "Authorization: Bearer ${k.key}" \\`,
      `  -H "Content-Type: application/json" \\`,
      `  -d '{"model":"${firstModel}","messages":[{"role":"user","content":"Halo"}]}'`,
    )
    return lines.join('\n')
  }

  return (
    <div className="space-y-3" id="ollama-keys">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="flex items-center gap-2 text-lg font-semibold text-slate-800">
          <IconTerminal className="h-5 w-5 text-brand-600" />
          Akses Ollama (API key)
          {rows.length > 0 && (
            <span className="rounded-full bg-slate-100 px-2 text-xs font-semibold text-slate-600">{rows.length}</span>
          )}
        </h2>
        <div className="flex items-center gap-2">
          <button type="button" className="btn-primary px-3 py-1.5 text-xs" onClick={() => { setNewKey(null); setShowForm((s) => !s) }}>
            {showForm ? 'Tutup' : '+ Kunci baru'}
          </button>
          <RefreshButton onRefresh={() => q.refetch()} />
        </div>
      </div>
      <p className="text-xs text-slate-500">
        Beri teman Anda akses Ollama dari luar tanpa akun server. Tiap kunci dibatasi daftar model, laju, dan token.
      </p>

      {activity && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-lg bg-slate-50 px-3 py-2 text-xs ring-1 ring-inset ring-slate-200">
          <span className="flex items-center gap-1.5 font-medium">
            <span className={cn('inline-block h-2 w-2 rounded-full', activity.server.reachable ? 'bg-emerald-500' : 'bg-rose-500')} />
            Ollama {activity.server.reachable ? `aktif${activity.server.version ? ` · v${activity.server.version}` : ''}` : 'tidak terjangkau'}
          </span>
          <span className="text-slate-600">
            {activity.total_inflight > 0 ? (
              <span className="font-semibold text-emerald-700">
                Sedang memproses {activity.total_inflight} permintaan
                {activeOwners.length > 0 ? ` — ${activeOwners.join(', ')}` : ''}
              </span>
            ) : (
              <span className="text-slate-500">Idle — tidak ada permintaan berjalan</span>
            )}
          </span>
          <span className="text-slate-500">
            {activity.server.models_loaded.length > 0
              ? `Model dimuat: ${activity.server.models_loaded.map((m) => m.name).join(', ')}`
              : 'Tidak ada model dimuat (dingin)'}
          </span>
        </div>
      )}
      {err && <p className="text-sm text-rose-600">{err}</p>}

      {newKey && (
        <div className="card-pad space-y-2 border border-emerald-200 bg-emerald-50">
          <p className="text-sm font-semibold text-emerald-800">Kunci untuk “{newKey.owner_name || newKey.name}” berhasil dibuat.</p>
          <p className="text-xs text-emerald-700">
            Salin <b>satu blok</b> di bawah lalu kirim ke pemilik — kunci ini <b>hanya ditampilkan sekali</b>.
          </p>
          <textarea
            readOnly
            className="h-56 w-full rounded border border-emerald-200 bg-white p-2 font-mono text-xs text-slate-800"
            value={buildShareText(newKey)}
            onFocus={(e) => e.currentTarget.select()}
          />
          <div className="flex items-center gap-2">
            <button type="button" className="btn-primary px-3 py-1 text-xs"
              onClick={() => { void navigator.clipboard?.writeText(buildShareText(newKey)); setCopied(true) }}>
              {copied ? 'Tersalin ✓' : 'Salin semua'}
            </button>
            <button type="button" className="btn-ghost px-2 py-1 text-xs"
              onClick={() => void navigator.clipboard?.writeText(newKey.key)}>Salin kunci saja</button>
            <button type="button" className="btn-ghost px-2 py-1 text-xs" onClick={() => setNewKey(null)}>Tutup</button>
          </div>
        </div>
      )}

      {showForm && (
        <div className="card-pad space-y-3">
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="text-sm">
              <span className="mb-1 block text-xs font-medium text-slate-600">Pemilik (pengguna web)</span>
              {usersQ.isLoading ? (
                <Spinner label="Memuat pengguna…" className="py-2" />
              ) : (
                <select className="input" value={ownerId} onChange={(e) => setOwnerId(e.target.value)}>
                  <option value="">— pilih pengguna —</option>
                  {users.map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.name} · {u.role}{u.role === 'mahasiswa' ? ` · ${u.email.split('@')[0]}` : ''}
                    </option>
                  ))}
                </select>
              )}
              <span className="mt-1 block text-xs text-slate-400">NIM & role ikut otomatis dari akun.</span>
            </label>
            <label className="text-sm">
              <span className="mb-1 block text-xs font-medium text-slate-600">Kedaluwarsa (opsional)</span>
              <input type="date" className="input" value={expiresAt} onChange={(e) => setExpiresAt(e.target.value)} />
            </label>
          </div>
          <div className="text-sm">
            <span className="mb-1 block text-xs font-medium text-slate-600">Model yang diizinkan {models.length > 0 && `(${models.length})`}</span>
            {modelsQ.isLoading ? (
              <Spinner label="Memuat daftar model…" className="py-2" />
            ) : availModels.length === 0 ? (
              <p className="text-xs text-amber-700">Daftar model belum tersedia (backend perlu diperbarui).</p>
            ) : (
              <div className="flex max-h-40 flex-wrap gap-1 overflow-y-auto rounded border border-slate-200 p-2">
                {availModels.map((m) => {
                  const on = models.includes(m)
                  return (
                    <button key={m} type="button"
                      className={cn('rounded-full px-2 py-0.5 text-xs ring-1', on ? 'bg-brand-600 text-white ring-brand-600' : 'bg-white text-slate-600 ring-slate-300')}
                      onClick={() => setModels((cur) => on ? cur.filter((x) => x !== m) : [...cur, m])}>
                      {m}
                    </button>
                  )
                })}
              </div>
            )}
            <p className="mt-1 text-xs text-slate-400">Kosong = semua model diizinkan.</p>
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <label className="text-sm">
              <span className="mb-1 block text-xs font-medium text-slate-600">Maks. paralel</span>
              <input type="number" min={1} className="input" value={maxConcurrent} onChange={(e) => setMaxConcurrent(Math.max(1, Number(e.target.value) || 1))} />
            </label>
            <label className="text-sm">
              <span className="mb-1 block text-xs font-medium text-slate-600">Laju (req/menit)</span>
              <input type="number" min={1} className="input" value={ratePerMin} onChange={(e) => setRatePerMin(Math.max(1, Number(e.target.value) || 1))} />
            </label>
            <label className="text-sm">
              <span className="mb-1 block text-xs font-medium text-slate-600">Maks. token/respons</span>
              <input type="number" min={1} className="input" value={maxTokens} onChange={(e) => setMaxTokens(Math.max(1, Number(e.target.value) || 1))} />
            </label>
          </div>
          <label className="block text-sm">
            <span className="mb-1 block text-xs font-medium text-slate-600">Catatan (opsional)</span>
            <input className="input" value={note} onChange={(e) => setNote(e.target.value)} />
          </label>
          <div className="flex items-center gap-2">
            <button type="button" className="btn-primary px-4 py-1.5 text-sm" disabled={create.isPending || !ownerId}
              onClick={() => { setErr(null); create.mutate() }}>
              {create.isPending ? 'Membuat…' : 'Buat kunci'}
            </button>
            <button type="button" className="btn-ghost px-3 py-1.5 text-sm" onClick={() => { setShowForm(false); resetForm() }}>Batal</button>
          </div>
        </div>
      )}

      <div className="card overflow-hidden">
        {q.isLoading ? (
          <Spinner label="Memuat kunci…" className="p-6" />
        ) : belumAda ? (
          <p className="p-6 text-sm text-amber-700">Backend belum memuat modul Akses Ollama; aktif setelah backend diperbarui.</p>
        ) : rows.length === 0 ? (
          <p className="p-6 text-sm text-slate-500">Belum ada kunci. Klik “+ Kunci baru” untuk membuat.</p>
        ) : (
          <ul className="divide-y divide-slate-100">
            {rows.map((k) => {
              const expired = k.expires_at != null && new Date(k.expires_at) < new Date()
              const inflight = inflightById.get(k.id) ?? 0
              return (
                <li key={k.id} className="flex flex-wrap items-start justify-between gap-3 px-4 py-3 text-sm">
                  <div className="min-w-0 flex-1">
                    <p className="font-semibold text-slate-800">
                      {k.name}
                      <span className="ml-2 font-mono text-xs font-normal text-slate-400">{k.key_prefix}…</span>
                      {inflight > 0 ? (
                        <span className="badge ml-2 items-center gap-1 bg-emerald-50 text-emerald-700 ring-emerald-600/20">
                          <span className="inline-block h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-500" />
                          sedang dipakai{inflight > 1 ? ` (${inflight})` : ''}
                        </span>
                      ) : k.enabled && !expired ? (
                        <span className="badge ml-2 bg-slate-100 text-slate-500 ring-slate-300">idle</span>
                      ) : null}
                      {!k.enabled && <span className="badge ml-2 bg-slate-100 text-slate-500 ring-slate-300">nonaktif</span>}
                      {expired && <span className="badge ml-2 bg-rose-50 text-rose-700 ring-rose-600/20">kedaluwarsa</span>}
                    </p>
                    <p className="text-xs text-slate-500">
                      {k.allowed_models.length === 0 ? 'Semua model' : k.allowed_models.join(', ')}
                    </p>
                    {(k.owner_nim || k.owner_role || k.owner_email) && (
                      <p className="mt-0.5 text-xs text-slate-500">
                        {k.owner_role ? `${k.owner_role}` : ''}
                        {k.owner_nim ? ` · NIM ${k.owner_nim}` : ''}
                        {k.owner_email ? ` · ${k.owner_email}` : ''}
                      </p>
                    )}
                    <p className="mt-0.5 text-xs text-slate-400">
                      {k.max_concurrent}× paralel · {k.rate_per_min} req/mnt · maks {k.max_tokens} token · {k.request_count} permintaan
                      {k.last_used_at ? ` · terakhir ${formatDateTime(k.last_used_at)}` : ' · belum dipakai'}
                      {k.expires_at ? ` · s/d ${formatDateTime(k.expires_at)}` : ''}
                      {k.note ? ` · ${k.note}` : ''}
                    </p>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    <button type="button" className="btn-ghost px-3 py-1.5 text-xs" disabled={toggle.isPending}
                      onClick={() => toggle.mutate({ id: k.id, enabled: !k.enabled })}>
                      {k.enabled ? 'Nonaktifkan' : 'Aktifkan'}
                    </button>
                    <button type="button" className="btn-ghost px-3 py-1.5 text-xs text-rose-600" disabled={del.isPending}
                      onClick={() => { if (window.confirm(`Hapus kunci “${k.name}”? Tidak bisa dibatalkan.`)) del.mutate(k.id) }}>
                      Hapus
                    </button>
                  </div>
                </li>
              )
            })}
          </ul>
        )}
      </div>
    </div>
  )
}

export function AuditTrail() {
  const [action, setAction] = useState('')
  const [actor, setActor] = useState('')
  const [qInput, setQInput] = useState('')
  const [q, setQ] = useState('')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [page, setPage] = useState(0)
  const [exporting, setExporting] = useState(false)
  const [exportErr, setExportErr] = useState('')

  useEffect(() => {
    const t = window.setTimeout(() => setQ(qInput.trim()), 400)
    return () => window.clearTimeout(t)
  }, [qInput])

  const filter: AuditFilter = { action, actor, q, date_from: dateFrom, date_to: dateTo }
  const filterKey = JSON.stringify(filter)
  useEffect(() => setPage(0), [filterKey])

  const auditQ = useQuery({
    queryKey: ['admin-audit', filterKey, page],
    queryFn: () => api.listAudit(filter, page * AUDIT_PAGE, AUDIT_PAGE),
    refetchInterval: page === 0 ? 30000 : false,
    placeholderData: (prev) => prev,
  })
  const summaryQ = useQuery({
    queryKey: ['admin-audit-summary', filterKey],
    queryFn: () => api.auditSummary(filter),
    refetchInterval: 30000,
  })
  const rows = auditQ.data ?? []
  const total = summaryQ.data?.total ?? 0
  const pages = Math.max(1, Math.ceil(total / AUDIT_PAGE))
  const groups = Array.from(
    new Set((summaryQ.data?.actions ?? []).map((x) => x.action.split('.')[0])),
  ).filter((g) => (summaryQ.data?.actions ?? []).filter((x) => x.action.startsWith(`${g}.`)).length > 1)
  const hasFilter = Boolean(action || actor || qInput || dateFrom || dateTo)

  const resetFilter = () => {
    setAction('')
    setActor('')
    setQInput('')
    setQ('')
    setDateFrom('')
    setDateTo('')
  }

  const exportCsv = async () => {
    setExporting(true)
    setExportErr('')
    try {
      const blob = await api.downloadReportBlob(api.auditCsvPath(filter))
      const url = URL.createObjectURL(blob)
      const el = document.createElement('a')
      el.href = url
      el.download = `log-audit-admin-${new Date().toISOString().slice(0, 10).replace(/-/g, '')}.csv`
      document.body.appendChild(el)
      el.click()
      el.remove()
      URL.revokeObjectURL(url)
      summaryQ.refetch()
      if (page === 0) auditQ.refetch()
    } catch (e) {
      setExportErr(e instanceof Error ? e.message : 'Gagal mengekspor CSV')
    } finally {
      setExporting(false)
    }
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="flex items-center gap-2 text-lg font-semibold text-slate-800">
          <IconShield className="h-5 w-5 text-brand-600" />
          Log Aktivitas Admin
        </h2>
        <div className="flex items-center gap-2">
          <button
            type="button"
            className="btn-ghost px-3 py-1.5 text-xs"
            onClick={exportCsv}
            disabled={exporting || total === 0}
            title="Unduh semua entri sesuai filter (maks. 50.000 baris) untuk keperluan audit"
          >
            {exporting ? 'Mengekspor…' : 'Ekspor CSV'}
          </button>
          <RefreshButton
            onRefresh={() => {
              auditQ.refetch()
              summaryQ.refetch()
            }}
          />
        </div>
      </div>

      <div className="card grid gap-2 p-3 sm:grid-cols-2 lg:grid-cols-6">
        <select
          className="input py-1 text-xs lg:col-span-2"
          value={action}
          onChange={(e) => setAction(e.target.value)}
          aria-label="Saring aksi"
        >
          <option value="">Semua aksi</option>
          {groups.map((g) => (
            <option key={`g-${g}`} value={g}>
              {AUDIT_GROUP_LABEL[g] || `${g}.* (semua)`}
            </option>
          ))}
          {(summaryQ.data?.actions ?? []).map((x) => (
            <option key={x.action} value={x.action}>
              {AUDIT_LABEL[x.action] || x.action} ({x.count})
            </option>
          ))}
        </select>
        <select
          className="input py-1 text-xs"
          value={actor}
          onChange={(e) => setActor(e.target.value)}
          aria-label="Saring admin"
        >
          <option value="">Semua admin</option>
          {(summaryQ.data?.actors ?? []).map((x) => (
            <option key={x} value={x}>
              {x}
            </option>
          ))}
        </select>
        <input
          className="input py-1 text-xs"
          placeholder="Cari detail / target…"
          value={qInput}
          onChange={(e) => setQInput(e.target.value)}
          aria-label="Kata kunci"
        />
        <input
          type="date"
          className="input py-1 text-xs"
          value={dateFrom}
          max={dateTo || undefined}
          onChange={(e) => setDateFrom(e.target.value)}
          aria-label="Dari tanggal"
          title="Dari tanggal (WITA)"
        />
        <input
          type="date"
          className="input py-1 text-xs"
          value={dateTo}
          min={dateFrom || undefined}
          onChange={(e) => setDateTo(e.target.value)}
          aria-label="Sampai tanggal"
          title="Sampai tanggal (WITA, inklusif)"
        />
        <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500 sm:col-span-2 lg:col-span-6">
          <span>
            {total === 0
              ? 'Tidak ada entri'
              : `Menampilkan ${page * AUDIT_PAGE + 1}–${Math.min(total, page * AUDIT_PAGE + rows.length)} dari ${total.toLocaleString('id-ID')} entri`}
          </span>
          {hasFilter && (
            <button type="button" className="text-brand-600 hover:underline" onClick={resetFilter}>
              Reset filter
            </button>
          )}
          {exportErr && <span className="text-rose-600">{exportErr}</span>}
          <div className="ml-auto flex items-center gap-1">
            <button
              type="button"
              className="btn-ghost px-2 py-1 text-xs"
              disabled={page === 0}
              onClick={() => setPage((p) => Math.max(0, p - 1))}
            >
              ‹ Lebih baru
            </button>
            <span>
              Hal. {page + 1}/{pages}
            </span>
            <button
              type="button"
              className="btn-ghost px-2 py-1 text-xs"
              disabled={page + 1 >= pages}
              onClick={() => setPage((p) => p + 1)}
            >
              Lebih lama ›
            </button>
          </div>
        </div>
      </div>

      <div className="card overflow-hidden">
        {auditQ.isLoading ? (
          <Spinner label="Memuat log…" className="p-6" />
        ) : rows.length === 0 && hasFilter ? (
          <p className="p-6 text-sm text-slate-500">Tidak ada entri yang cocok dengan filter.</p>
        ) : rows.length === 0 ? (
          <p className="p-6 text-sm text-slate-500">
            Belum ada aktivitas tercatat. Aksi penting admin (buat/ubah/hapus akun, reset
            password, ubah kebijakan, hapus permanen job) akan muncul di sini.
          </p>
        ) : (
          <div className="max-h-[28rem] overflow-auto">
            <table className="min-w-full divide-y divide-slate-200">
              <thead className="sticky top-0 bg-slate-50">
                <tr>
                  <th className="table-th">Waktu</th>
                  <th className="table-th">Aktor</th>
                  <th className="table-th">Aksi</th>
                  <th className="table-th">Detail</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {rows.map((a) => (
                  <tr key={a.id} className="hover:bg-slate-50">
                    <td className="table-td whitespace-nowrap text-slate-500">
                      {formatDateTime(a.created_at)}
                    </td>
                    <td className="table-td text-slate-600">{a.actor_email || '—'}</td>
                    <td className="table-td">
                      <span className="badge bg-slate-100 text-slate-700 ring-slate-500/20">
                        {AUDIT_LABEL[a.action] || a.action}
                      </span>
                    </td>
                    <td className="table-td max-w-[28rem] truncate text-slate-600" title={a.detail}>
                      {a.detail || '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
