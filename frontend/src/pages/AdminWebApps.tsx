import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'

import RefreshButton from '../components/RefreshButton'
import Spinner from '../components/Spinner'
import { IconGlobe } from '../components/icons'
import { ApiError, api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { cn, formatDayTime } from '../lib/format'
import type { WebApp, WebRunState, WebStatus } from '../lib/types'

const STATUS: Record<WebStatus, { teks: string; kelas: string }> = {
  pending: { teks: 'Menunggu', kelas: 'bg-amber-50 text-amber-700 ring-amber-600/20' },
  approved: { teks: 'Disetujui', kelas: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20' },
  rejected: { teks: 'Ditolak', kelas: 'bg-rose-50 text-rose-700 ring-rose-600/20' },
  suspended: { teks: 'Ditangguhkan', kelas: 'bg-rose-50 text-rose-700 ring-rose-600/20' },
  expired: { teks: 'Habis', kelas: 'bg-slate-100 text-slate-600 ring-slate-500/20' },
}
const RUN: Record<WebRunState, string> = {
  stopped: 'mati',
  deploying: 'menyiapkan',
  running: 'berjalan',
  error: 'bermasalah',
}

type Action = 'approve' | 'reject' | 'suspend' | 'resume' | 'extend' | 'stop'

export default function AdminWebApps() {
  const { user } = useAuth()
  const qc = useQueryClient()
  const [error, setError] = useState<string | null>(null)
  const [filter, setFilter] = useState<'semua' | WebStatus>('semua')
  const q = useQuery({
    queryKey: ['admin-web-apps'],
    queryFn: api.adminListWebApps,
    enabled: user?.role === 'admin',
    refetchInterval: 15000,
  })
  const refresh = () => void qc.invalidateQueries({ queryKey: ['admin-web-apps'] })
  const act = useMutation({
    mutationFn: ({ id, action, body }: { id: number; action: Action; body?: Record<string, unknown> }) =>
      api.adminWebAppAction(id, action, body),
    onSuccess: () => {
      setError(null)
      refresh()
    },
    onError: (e) => setError(e instanceof ApiError ? e.message : 'Tindakan gagal.'),
  })
  const upd = useMutation({
    mutationFn: ({ id, payload }: { id: number; payload: Parameters<typeof api.adminUpdateWebApp>[1] }) =>
      api.adminUpdateWebApp(id, payload),
    onSuccess: () => {
      setError(null)
      refresh()
    },
    onError: (e) => setError(e instanceof ApiError ? e.message : 'Gagal menyimpan.'),
  })
  const fw = useMutation({
    mutationFn: api.adminSyncWebFirewall,
    onSuccess: refresh,
    onError: (e) => setError(e instanceof ApiError ? e.message : 'Sinkron gagal.'),
  })

  if (user?.role !== 'admin') {
    return <div className="card-pad text-rose-600">Akses ditolak (admin saja).</div>
  }
  const d = q.data
  const apps = (d?.apps ?? []).filter((a) => filter === 'semua' || a.status === filter)
  const pending = (d?.apps ?? []).filter((a) => a.status === 'pending').length

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="gradient-text flex items-center gap-2 text-2xl font-bold">
            <IconGlobe className="h-6 w-6 text-brand-600" /> Hosting Web
          </h1>
          <p className="text-sm text-slate-500">
            Tinjau permohonan Web Saya, atur batas, dan pantau web pengguna. Batas bawaan diatur di{' '}
            <Link to="/admin" className="text-brand-600 underline">Pengaturan</Link> dan per pengguna di Kelola Kebijakan.
          </p>
        </div>
        <RefreshButton onRefresh={() => q.refetch()} />
      </div>

      {q.isLoading || !d ? (
        <Spinner label="Memuat…" className="p-6" />
      ) : (
        <>
          <div className="card card-pad flex flex-wrap items-center gap-x-6 gap-y-2 text-sm text-slate-600">
            <span>Disetujui: <b>{d.approved_total}</b> / {d.max_total > 0 ? d.max_total : 'tanpa batas'}</span>
            <span>Menunggu: <b className={cn(pending > 0 && 'text-amber-700')}>{pending}</b></span>
            <span>Jaringan kampus: <b>{d.lan_available ? d.lan_host : 'nonaktif'}</b></span>
            <span>
              Akses keluar ke jaringan kampus: <b>{d.allow_lan_egress ? 'diizinkan' : 'diblokir'}</b>
            </span>
            <span className="flex items-center gap-2">
              Penyaringan:{' '}
              <b className={d.firewall.ok ? 'text-emerald-700' : 'text-rose-700'}>
                {d.firewall.ok ? 'aktif' : 'TIDAK aktif'}
              </b>
              <button className="text-xs text-brand-600 underline" disabled={fw.isPending} onClick={() => fw.mutate()}>
                sinkronkan
              </button>
            </span>
          </div>
          {!d.firewall.ok && (
            <p className="rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700 ring-1 ring-inset ring-rose-600/20">
              Web tidak akan dinyalakan sampai penyaringan aktif. Pesan: {d.firewall.message || '—'}
            </p>
          )}
          {error && <p className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700">{error}</p>}

          <div className="flex flex-wrap gap-1.5">
            {(['semua', 'pending', 'approved', 'suspended', 'expired', 'rejected'] as const).map((f) => (
              <button key={f} onClick={() => setFilter(f)}
                className={cn('rounded-full px-3 py-1 text-xs ring-1 ring-inset',
                  filter === f ? 'bg-brand-600 text-white ring-brand-600' : 'text-slate-600 ring-slate-200')}>
                {f === 'semua' ? 'Semua' : STATUS[f].teks}
              </button>
            ))}
          </div>

          {apps.length === 0 ? (
            <div className="card card-pad text-sm text-slate-500">Tidak ada web.</div>
          ) : (
            apps.map((a) => (
              <AdminCard key={a.id} app={a} isSuper={!!user.is_superadmin}
                busy={act.isPending || upd.isPending}
                onAction={(action, body) => act.mutate({ id: a.id, action, body })}
                onUpdate={(payload) => upd.mutate({ id: a.id, payload })} />
            ))
          )}
        </>
      )}
    </div>
  )
}

function AdminCard({
  app,
  isSuper,
  busy,
  onAction,
  onUpdate,
}: {
  app: WebApp
  isSuper: boolean
  busy: boolean
  onAction: (a: Action, body?: Record<string, unknown>) => void
  onUpdate: (p: { cpu?: number; ram_mb?: number; allow_lan_egress?: boolean }) => void
}) {
  const [days, setDays] = useState('')
  const [cpu, setCpu] = useState(String(app.cpu))
  const [ram, setRam] = useState(String(app.ram_mb))
  const st = STATUS[app.status]
  const ask = (pesan: string) => window.prompt(pesan, '') ?? null
  return (
    <div className="card overflow-hidden" data-testid={`admin-web-${app.id}`}>
      <div className="flex flex-wrap items-center gap-2 border-b border-slate-100 px-4 py-3">
        <b className="text-slate-800">#{app.id} {app.name}</b>
        <span className={cn('rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset', st.kelas)}>{st.teks}</span>
        {app.status === 'approved' && <span className="text-xs text-slate-500">{RUN[app.run_state]}</span>}
        {app.extension_requested_at && (
          <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-xs text-indigo-700">minta perpanjangan</span>
        )}
        <span className="ml-auto text-xs text-slate-500">
          {app.owner ? `${app.owner.name} (${app.owner.role})` : `user #${app.user_id}`}
        </span>
      </div>
      <div className="space-y-2 px-4 py-3 text-sm text-slate-600">
        {app.description && <p className="whitespace-pre-wrap text-xs text-slate-500">“{app.description}”</p>}
        <div className="flex flex-wrap gap-x-5 gap-y-1 text-xs">
          <span>{app.runtime} · /{app.source_dir}</span>
          <span>port app {app.app_port}</span>
          {app.lan_url && <a className="text-brand-600 underline" href={app.lan_url} target="_blank" rel="noreferrer">{app.lan_url}</a>}
          {app.tunnel_enabled && <span>domain sendiri {app.tunnel_configured ? '(token ada)' : '(belum ada token)'}</span>}
          <span>{app.cpu > 0 ? `${app.cpu} vCPU` : 'CPU bebas'} · {app.ram_mb > 0 ? `${Math.round(app.ram_mb)} MiB` : 'RAM bebas'}</span>
          {app.expires_at && <span>s/d {formatDayTime(app.expires_at)}</span>}
          {app.stats && <span>pemakaian: CPU {app.stats.cpu} · {app.stats.mem}</span>}
        </div>
        {app.last_error && app.run_state === 'error' && (
          <pre className="whitespace-pre-wrap rounded bg-rose-50 px-2 py-1 text-[11px] text-rose-700">{app.last_error}</pre>
        )}

        <div className="flex flex-wrap items-end gap-2 pt-1">
          {(app.status === 'pending' || app.status === 'rejected') && (
            <>
              <div>
                <label className="label !mb-0.5 text-[11px]">Masa berlaku (hari)</label>
                <input className="input w-28 !py-1 text-sm" type="number" min={0} value={days}
                  onChange={(e) => setDays(e.target.value)} placeholder="kebijakan" />
              </div>
              <button className="btn-primary !py-1.5 text-sm" disabled={busy}
                onClick={() => onAction('approve', days.trim() ? { valid_days: Number(days) } : {})}>
                Setujui
              </button>
            </>
          )}
          {app.status === 'pending' && (
            <button className="btn-ghost !py-1.5 text-sm text-rose-600 ring-1 ring-inset ring-rose-200" disabled={busy}
              onClick={() => {
                const note = ask('Alasan penolakan (dikirim ke pemohon):')
                if (note !== null) onAction('reject', { note })
              }}>Tolak</button>
          )}
          {app.status === 'approved' && (
            <>
              {app.run_state !== 'stopped' && (
                <button className="btn-ghost !py-1.5 text-sm ring-1 ring-inset ring-slate-200" disabled={busy}
                  onClick={() => window.confirm(`Hentikan web #${app.id}?`) && onAction('stop')}>Hentikan</button>
              )}
              <button className="btn-ghost !py-1.5 text-sm text-rose-600 ring-1 ring-inset ring-rose-200" disabled={busy}
                onClick={() => {
                  const note = ask('Alasan penangguhan (dikirim ke pemilik):')
                  if (note !== null) onAction('suspend', { note })
                }}>Tangguhkan</button>
            </>
          )}
          {app.status === 'suspended' && (
            <button className="btn-ghost !py-1.5 text-sm ring-1 ring-inset ring-slate-200" disabled={busy}
              onClick={() => onAction('resume')}>Aktifkan lagi</button>
          )}
          {(app.status === 'approved' || app.status === 'expired') && (
            <button className="btn-ghost !py-1.5 text-sm ring-1 ring-inset ring-slate-200" disabled={busy}
              onClick={() => {
                const v = ask('Perpanjang berapa hari?')
                if (v && Number(v) > 0) onAction('extend', { days: Number(v) })
              }}>Perpanjang</button>
          )}
        </div>

        {(app.status === 'approved' || app.status === 'suspended') && (
          <div className="flex flex-wrap items-end gap-2 border-t border-slate-100 pt-2">
            <div>
              <label className="label !mb-0.5 text-[11px]">CPU (vCPU)</label>
              <input className="input w-24 !py-1 text-sm" type="number" min={0} step="0.5" value={cpu}
                onChange={(e) => setCpu(e.target.value)} />
            </div>
            <div>
              <label className="label !mb-0.5 text-[11px]">RAM (MiB)</label>
              <input className="input w-28 !py-1 text-sm" type="number" min={0} step="256" value={ram}
                onChange={(e) => setRam(e.target.value)} />
            </div>
            <button className="btn-ghost !py-1.5 text-sm ring-1 ring-inset ring-slate-200" disabled={busy}
              onClick={() => onUpdate({ cpu: Number(cpu), ram_mb: Number(ram) })}>Simpan batas</button>
            <label className={cn('ml-auto flex items-center gap-2 text-xs', !isSuper && 'opacity-60')}
              title={isSuper ? undefined : 'Hanya administrator utama'}>
              <input type="checkbox" checked={app.allow_lan_egress} disabled={!isSuper || busy}
                onChange={(e) => {
                  if (!e.target.checked || window.confirm(
                    'Izinkan web ini menghubungi jaringan kampus dan layanan internal server? ' +
                    'Berikan hanya bila memang perlu (mis. memanggil API sistem kampus).'))
                    onUpdate({ allow_lan_egress: e.target.checked })
                }} />
              Pengecualian: boleh akses jaringan kampus
            </label>
          </div>
        )}
      </div>
    </div>
  )
}
