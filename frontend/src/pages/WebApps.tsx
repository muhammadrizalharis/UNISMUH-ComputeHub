import { useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'

import RefreshButton from '../components/RefreshButton'
import Spinner from '../components/Spinner'
import { IconCopy, IconGlobe, IconPlay, IconPlus, IconStop, IconTrash } from '../components/icons'
import { ApiError, api } from '../lib/api'
import { cn, formatDate } from '../lib/format'
import type {
  WebApp,
  WebAppCreate,
  WebAppsResponse,
  WebAppUpdate,
  WebRunState,
  WebRuntime,
  WebStatus,
} from '../lib/types'

const STATUS: Record<WebStatus, { teks: string; kelas: string }> = {
  pending: { teks: 'Menunggu persetujuan', kelas: 'bg-amber-50 text-amber-700 ring-amber-600/20' },
  approved: { teks: 'Disetujui', kelas: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20' },
  rejected: { teks: 'Ditolak', kelas: 'bg-rose-50 text-rose-700 ring-rose-600/20' },
  suspended: { teks: 'Ditangguhkan', kelas: 'bg-rose-50 text-rose-700 ring-rose-600/20' },
  expired: { teks: 'Masa berlaku habis', kelas: 'bg-slate-100 text-slate-600 ring-slate-500/20' },
}

const RUN: Record<WebRunState, { teks: string; kelas: string }> = {
  stopped: { teks: 'Mati', kelas: 'bg-slate-100 text-slate-600 ring-slate-500/20' },
  deploying: { teks: 'Menyiapkan…', kelas: 'bg-indigo-50 text-indigo-700 ring-indigo-600/20' },
  running: { teks: 'Berjalan', kelas: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20' },
  error: { teks: 'Bermasalah', kelas: 'bg-rose-50 text-rose-700 ring-rose-600/20' },
}

function Badge({ teks, kelas }: { teks: string; kelas: string }) {
  return (
    <span className={cn('inline-flex rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset', kelas)}>
      {teks}
    </span>
  )
}

function errText(e: unknown, fallback: string): string {
  return e instanceof ApiError ? e.message : fallback
}

function CopyText({ text }: { text: string }) {
  const [ok, setOk] = useState(false)
  return (
    <span className="inline-flex items-center gap-1.5">
      <code className="rounded bg-slate-100 px-1.5 py-0.5 text-xs dark:bg-white/10">{text}</code>
      <button
        type="button"
        className="text-slate-400 hover:text-brand-600"
        title="Salin"
        onClick={() => {
          void navigator.clipboard?.writeText(text).then(() => {
            setOk(true)
            window.setTimeout(() => setOk(false), 1200)
          })
        }}
      >
        {ok ? <span className="text-xs text-emerald-600">tersalin</span> : <IconCopy className="h-3.5 w-3.5" />}
      </button>
    </span>
  )
}

export default function WebApps() {
  const qc = useQueryClient()
  const [showForm, setShowForm] = useState(false)
  const q = useQuery({
    queryKey: ['web-apps'],
    queryFn: api.listWebApps,
    refetchInterval: (query) =>
      query.state.data?.apps.some((a) => a.run_state === 'deploying') ? 4000 : 30000,
  })
  const data = q.data
  const limits = data?.limits
  const penuh = !!limits && limits.max_web_apps > 0 && limits.used >= limits.max_web_apps

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="gradient-text flex items-center gap-2 text-2xl font-bold">
            <IconGlobe className="h-6 w-6 text-brand-600" /> Web Saya
          </h1>
          <p className="text-sm text-slate-500">
            Jalankan web, API, atau bot milik Anda terus-menerus di server kampus. Web menyala lagi
            sendiri setelah server dinyalakan ulang.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <RefreshButton onRefresh={() => q.refetch()} />
          {limits?.enabled && (
            <button
              className="btn-primary"
              onClick={() => setShowForm((v) => !v)}
              disabled={penuh && !showForm}
              title={penuh ? 'Batas jumlah web akun Anda sudah tercapai' : undefined}
            >
              <IconPlus className="h-4 w-4" /> Ajukan web baru
            </button>
          )}
        </div>
      </div>

      {q.isLoading || !data ? (
        <Spinner label="Memuat…" className="p-6" />
      ) : (
        <>
          <LimitsBar data={data} />
          {showForm && (
            <CreateForm
              data={data}
              onDone={() => {
                setShowForm(false)
                void qc.invalidateQueries({ queryKey: ['web-apps'] })
              }}
            />
          )}
          {data.apps.length === 0 && !showForm ? (
            <div className="card card-pad text-sm text-slate-500">
              Belum ada web. Tekan <b>Ajukan web baru</b>; setelah admin menyetujui, unggah berkas web
              ke folder yang ditentukan di{' '}
              <Link to="/storage" className="text-brand-600 underline">Penyimpanan</Link> (atau kerjakan
              di Devbox), lalu tekan <b>Deploy</b>.
            </div>
          ) : (
            data.apps.map((app) => <AppCard key={app.id} app={app} data={data} />)
          )}
        </>
      )}
    </div>
  )
}

function LimitsBar({ data }: { data: WebAppsResponse }) {
  const l = data.limits
  if (!l.enabled) {
    return <div className="card card-pad text-sm text-slate-500">Fitur Web Saya belum diaktifkan admin.</div>
  }
  return (
    <div className="space-y-2">
      <div className="card card-pad flex flex-wrap gap-x-6 gap-y-1 text-sm text-slate-600">
        <span>
          Web: <b>{l.used}</b> / {l.max_web_apps > 0 ? l.max_web_apps : 'tanpa batas'}
        </span>
        <span>CPU per web: <b>{l.cpu > 0 ? `${l.cpu} vCPU` : 'tanpa batas'}</b></span>
        <span>RAM per web: <b>{l.ram_mb > 0 ? `${Math.round(l.ram_mb)} MiB` : 'tanpa batas'}</b></span>
        <span>Masa berlaku: <b>{l.valid_days > 0 ? `${l.valid_days} hari` : 'tanpa batas'}</b></span>
        <span>Tanpa GPU</span>
        {l.max_web_apps > 0 && l.used >= l.max_web_apps && (
          <span className="w-full text-xs text-amber-700">
            Batas jumlah web akun Anda sudah tercapai. Hapus web yang tidak dipakai atau minta admin
            menaikkan batasnya.
          </span>
        )}
      </div>
      {!l.firewall_ok && (
        <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800 ring-1 ring-inset ring-amber-600/20">
          Penyaringan jaringan server sedang belum aktif, jadi web belum bisa dinyalakan. Admin sudah diberi tahu.
        </p>
      )}
    </div>
  )
}

function CreateForm({ data, onDone }: { data: WebAppsResponse; onDone: () => void }) {
  const [runtime, setRuntime] = useState<WebRuntime>('node')
  const def = data.runtimes[runtime]
  const [name, setName] = useState('')
  const [desc, setDesc] = useState('')
  const [folder, setFolder] = useState('')
  const [install, setInstall] = useState<string | null>(null)
  const [start, setStart] = useState<string | null>(null)
  const [port, setPort] = useState('')
  const [lan, setLan] = useState(data.limits.lan_available)
  const [tunnel, setTunnel] = useState(!data.limits.lan_available)
  const [terms, setTerms] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const slug = name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 40) || 'web'

  const mut = useMutation({
    mutationFn: () => {
      const body: WebAppCreate = {
        name: name.trim(),
        description: desc.trim(),
        runtime,
        lan_enabled: lan,
        tunnel_enabled: tunnel,
        accept_terms: terms,
      }
      if (folder.trim()) body.source_dir = folder.trim()
      if (install !== null) body.install_cmd = install
      if (start !== null) body.start_cmd = start
      if (port.trim()) body.app_port = Number(port)
      return api.createWebApp(body)
    },
    onSuccess: onDone,
    onError: (e) => setError(errText(e, 'Gagal mengajukan web.')),
  })

  const submit = (e: FormEvent) => {
    e.preventDefault()
    setError(null)
    mut.mutate()
  }

  return (
    <form onSubmit={submit} className="card card-pad space-y-4" data-testid="web-create-form">
      <h2 className="text-sm font-semibold text-slate-800">Ajukan web baru</h2>
      <div className="grid gap-4 md:grid-cols-2">
        <div>
          <label className="label">Nama web</label>
          <input className="input" value={name} onChange={(e) => setName(e.target.value)}
            placeholder="mis. Dasbor Penelitian" required minLength={2} maxLength={64} />
        </div>
        <div>
          <label className="label">Jenis</label>
          <select className="input" value={runtime} onChange={(e) => {
            setRuntime(e.target.value as WebRuntime)
            setInstall(null)
            setStart(null)
          }}>
            {(Object.keys(data.runtimes) as WebRuntime[]).map((r) => (
              <option key={r} value={r}>{data.runtimes[r].label}</option>
            ))}
          </select>
        </div>
        <div className="md:col-span-2">
          <label className="label">Tujuan / keterangan (untuk admin)</label>
          <textarea className="textarea min-h-16 w-full" value={desc} onChange={(e) => setDesc(e.target.value)}
            placeholder="mis. Dasbor hasil eksperimen skripsi, dibuka pembimbing dari kampus." maxLength={2000} />
        </div>
        <div>
          <label className="label">Folder berkas di Penyimpanan</label>
          <input className="input" value={folder} onChange={(e) => setFolder(e.target.value)}
            placeholder={`Web/${slug}`} />
        </div>
        <div>
          <label className="label">Port yang didengar web</label>
          <input className="input" type="number" min={1024} max={65535} value={port}
            onChange={(e) => setPort(e.target.value)} placeholder={String(def.app_port)} />
          <p className="mt-1 text-[11px] text-slate-400">Juga tersedia sebagai variabel lingkungan <code>PORT</code>.</p>
        </div>
        {runtime !== 'static' && (
          <>
            <div>
              <label className="label">Perintah instal (sekali per Deploy)</label>
              <input className="input font-mono text-xs" value={install ?? def.install_cmd}
                onChange={(e) => setInstall(e.target.value)} />
            </div>
            <div>
              <label className="label">Perintah jalan</label>
              <input className="input font-mono text-xs" value={start ?? def.start_cmd}
                onChange={(e) => setStart(e.target.value)} />
            </div>
          </>
        )}
        <div className="md:col-span-2 space-y-2">
          <p className="label">Cara membuka web</p>
          <label className={cn('flex items-start gap-2 text-sm', !data.limits.lan_available && 'opacity-50')}>
            <input type="checkbox" className="mt-0.5" checked={lan} disabled={!data.limits.lan_available}
              onChange={(e) => setLan(e.target.checked)} />
            <span>
              <b>Jaringan kampus</b> — dibuka di <code>http://{data.limits.lan_host || 'alamat-server'}:&lt;port&gt;</code>{' '}
              dari jaringan kampus. Tanpa domain.
              {!data.limits.lan_available && ' (belum tersedia di server ini)'}
            </span>
          </label>
          <label className="flex items-start gap-2 text-sm">
            <input type="checkbox" className="mt-0.5" checked={tunnel} onChange={(e) => setTunnel(e.target.checked)} />
            <span>
              <b>Domain sendiri</b> — terbuka ke internet lewat Cloudflare Tunnel di akun Cloudflare Anda.
            </span>
          </label>
        </div>
      </div>

      <div className="rounded-xl bg-slate-50 p-3 ring-1 ring-inset ring-slate-200 dark:bg-white/5">
        <p className="text-xs font-semibold text-slate-700">Ketentuan pemakaian</p>
        <ol className="mt-1 list-decimal space-y-1 pl-5 text-xs text-slate-600">
          {data.terms.map((t) => <li key={t}>{t}</li>)}
        </ol>
        <label className="mt-2 flex items-center gap-2 text-sm font-medium text-slate-700">
          <input type="checkbox" checked={terms} onChange={(e) => setTerms(e.target.checked)} />
          Saya membaca dan menyetujui ketentuan di atas.
        </label>
      </div>

      {error && <p className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700">{error}</p>}
      <div className="flex gap-2">
        <button className="btn-primary" disabled={mut.isPending || !terms || (!lan && !tunnel)}>
          {mut.isPending ? 'Mengajukan…' : 'Ajukan'}
        </button>
        <button type="button" className="btn-ghost" onClick={onDone}>Batal</button>
      </div>
    </form>
  )
}

function AppCard({ app, data }: { app: WebApp; data: WebAppsResponse }) {
  const qc = useQueryClient()
  const [error, setError] = useState<string | null>(null)
  const [showLogs, setShowLogs] = useState(false)
  const [showEdit, setShowEdit] = useState(false)
  const refresh = () => void qc.invalidateQueries({ queryKey: ['web-apps'] })
  const act = useMutation({
    mutationFn: (a: 'deploy' | 'start' | 'stop' | 'extend-request') => api.webAppAction(app.id, a),
    onSuccess: () => {
      setError(null)
      refresh()
    },
    onError: (e) => setError(errText(e, 'Tindakan gagal.')),
  })
  const del = useMutation({
    mutationFn: () => api.deleteWebApp(app.id),
    onSuccess: refresh,
    onError: (e) => setError(errText(e, 'Gagal menghapus.')),
  })
  const approved = app.status === 'approved'
  const busy = act.isPending || app.run_state === 'deploying'
  const exp = app.expires_at ? new Date(app.expires_at) : null
  const hampirHabis = !!exp && exp.getTime() - Date.now() < 7 * 86400_000

  return (
    <div className="card overflow-hidden" data-testid={`web-app-${app.id}`}>
      <div className="flex flex-wrap items-center gap-2 border-b border-slate-100 px-4 py-3">
        <h2 className="font-semibold text-slate-800">{app.name}</h2>
        <Badge {...STATUS[app.status]} />
        {approved && <Badge {...RUN[app.run_state]} />}
        <span className="text-xs text-slate-400">{data.runtimes[app.runtime]?.label}</span>
        {app.stats && (
          <span className="ml-auto text-xs text-slate-500">CPU {app.stats.cpu} · RAM {app.stats.mem}</span>
        )}
      </div>
      <div className="space-y-3 px-4 py-3 text-sm text-slate-600">
        <div className="flex flex-wrap gap-x-6 gap-y-1">
          <span>Folder: <Link className="text-brand-600 underline" to={`/storage?dir=${encodeURIComponent(app.source_dir)}`}>/{app.source_dir}</Link></span>
          <span>{app.cpu > 0 ? `${app.cpu} vCPU` : 'CPU tanpa batas'} · {app.ram_mb > 0 ? `${Math.round(app.ram_mb)} MiB` : 'RAM tanpa batas'}</span>
          {exp && <span className={cn(hampirHabis && 'font-semibold text-amber-700')}>Berlaku s/d {formatDate(app.expires_at)}</span>}
          {!exp && approved && <span>Tanpa batas waktu</span>}
        </div>
        {app.admin_note && <p className="text-xs text-slate-500">Catatan admin: {app.admin_note}</p>}
        {app.status === 'pending' && (
          <p className="text-xs text-amber-700">Menunggu persetujuan admin. Sambil menunggu, siapkan berkas web di folder di atas.</p>
        )}

        {approved && (app.lan_url || app.tunnel_enabled) && (
          <div className="space-y-2 rounded-xl bg-slate-50 p-3 ring-1 ring-inset ring-slate-200 dark:bg-white/5">
            {app.lan_url && (
              <p>
                Jaringan kampus:{' '}
                <a href={app.lan_url} target="_blank" rel="noreferrer" className="font-medium text-brand-600 underline">{app.lan_url}</a>
                <span className="ml-2 text-xs text-slate-400">bisa dibuka siapa pun di jaringan kampus</span>
              </p>
            )}
            {app.tunnel_enabled && <TunnelBox app={app} onSaved={refresh} />}
          </div>
        )}

        {app.last_error && app.run_state === 'error' && (
          <pre className="whitespace-pre-wrap rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">{app.last_error}</pre>
        )}
        {error && <p className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700">{error}</p>}

        <div className="flex flex-wrap gap-2">
          {approved && (
            <>
              <button className="btn-primary !py-1.5 text-sm" disabled={busy} onClick={() => act.mutate('deploy')}
                title="Jalankan perintah instal lalu nyalakan web (pakai setelah berkas berubah)">
                <IconPlay className="h-4 w-4" /> Deploy
              </button>
              {app.run_state !== 'running' && (
                <button className="btn-ghost !py-1.5 text-sm ring-1 ring-inset ring-slate-200" disabled={busy}
                  onClick={() => act.mutate('start')} title="Nyalakan tanpa instal ulang">Nyalakan</button>
              )}
              {app.run_state !== 'stopped' && (
                <button className="btn-ghost !py-1.5 text-sm text-rose-600 ring-1 ring-inset ring-rose-200"
                  disabled={act.isPending} onClick={() => act.mutate('stop')}>
                  <IconStop className="h-4 w-4" /> Hentikan
                </button>
              )}
            </>
          )}
          {(app.status === 'expired' || (approved && hampirHabis)) && (
            <button className="btn-ghost !py-1.5 text-sm ring-1 ring-inset ring-slate-200" disabled={act.isPending || !!app.extension_requested_at}
              onClick={() => act.mutate('extend-request')}>
              {app.extension_requested_at ? 'Perpanjangan diminta' : 'Minta perpanjangan'}
            </button>
          )}
          <button className="btn-ghost !py-1.5 text-sm" onClick={() => setShowLogs((v) => !v)}>Log</button>
          <button className="btn-ghost !py-1.5 text-sm" onClick={() => setShowEdit((v) => !v)}>Pengaturan</button>
          <button className="btn-ghost ml-auto !py-1.5 text-sm text-rose-600" disabled={del.isPending}
            onClick={() => {
              if (window.confirm(`Hapus web “${app.name}”? Web dihentikan dan port dilepas. Berkas di Penyimpanan tetap ada.`)) del.mutate()
            }}>
            <IconTrash className="h-4 w-4" /> Hapus
          </button>
        </div>
        {showEdit && <EditPanel app={app} data={data} onSaved={refresh} />}
        {showLogs && <LogsPanel appId={app.id} />}
      </div>
    </div>
  )
}

function TunnelBox({ app, onSaved }: { app: WebApp; onSaved: () => void }) {
  const [token, setToken] = useState('')
  const [msg, setMsg] = useState<string | null>(null)
  const save = useMutation({
    mutationFn: (t: string) => api.updateWebApp(app.id, { tunnel_token: t }),
    onSuccess: () => {
      setToken('')
      setMsg('Tersimpan. Tekan Nyalakan atau Deploy agar tunnel dipakai.')
      onSaved()
    },
    onError: (e) => setMsg(errText(e, 'Gagal menyimpan token.')),
  })
  return (
    <div className="space-y-2">
      <p>
        Domain sendiri:{' '}
        {app.tunnel_configured
          ? <b className="text-emerald-700">token tersimpan</b>
          : <b className="text-amber-700">token belum diisi</b>}
      </p>
      <ol className="list-decimal space-y-1 pl-5 text-xs text-slate-500">
        <li>Di Cloudflare: Zero Trust → Networks → Tunnels → <b>Create a tunnel</b> (Cloudflared), lalu salin token.</li>
        <li>Tempel token di bawah, lalu Simpan.</li>
        <li>Di tunnel itu tambahkan <b>Public Hostname</b> (domain Anda) dengan Service <CopyText text={app.tunnel_service} />.</li>
      </ol>
      <div className="flex flex-wrap gap-2">
        <input type="password" className="input min-w-64 flex-1 font-mono text-xs" value={token}
          onChange={(e) => setToken(e.target.value)} placeholder="Token Cloudflare Tunnel (eyJ…)" autoComplete="off" />
        <button className="btn-primary !py-1.5 text-sm" disabled={!token.trim() || save.isPending}
          onClick={() => save.mutate(token.trim())}>Simpan token</button>
        {app.tunnel_configured && (
          <button className="btn-ghost !py-1.5 text-sm text-rose-600" disabled={save.isPending}
            onClick={() => window.confirm('Hapus token tunnel?') && save.mutate('')}>Hapus token</button>
        )}
      </div>
      {msg && <p className="text-xs text-slate-600">{msg}</p>}
    </div>
  )
}

function EditPanel({ app, data, onSaved }: { app: WebApp; data: WebAppsResponse; onSaved: () => void }) {
  const [install, setInstall] = useState(app.install_cmd)
  const [start, setStart] = useState(app.start_cmd)
  const [port, setPort] = useState(String(app.app_port))
  const [folder, setFolder] = useState(app.source_dir)
  const [lan, setLan] = useState(app.lan_enabled)
  const [tunnel, setTunnel] = useState(app.tunnel_enabled)
  const [envKey, setEnvKey] = useState('')
  const [envVal, setEnvVal] = useState('')
  const [msg, setMsg] = useState<string | null>(null)
  const save = useMutation({
    mutationFn: (payload: WebAppUpdate) => api.updateWebApp(app.id, payload),
    onSuccess: () => {
      setMsg('Tersimpan. Berlaku saat Deploy/Nyalakan berikutnya.')
      setEnvKey('')
      setEnvVal('')
      onSaved()
    },
    onError: (e) => setMsg(errText(e, 'Gagal menyimpan.')),
  })
  return (
    <div className="space-y-3 rounded-xl p-3 ring-1 ring-inset ring-slate-200">
      <div className="grid gap-3 md:grid-cols-2">
        <div>
          <label className="label">Folder berkas</label>
          <input className="input" value={folder} onChange={(e) => setFolder(e.target.value)} />
        </div>
        <div>
          <label className="label">Port yang didengar web</label>
          <input className="input" type="number" min={1024} max={65535} value={port} onChange={(e) => setPort(e.target.value)} />
        </div>
        {app.runtime !== 'static' && (
          <>
            <div>
              <label className="label">Perintah instal</label>
              <input className="input font-mono text-xs" value={install} onChange={(e) => setInstall(e.target.value)} />
            </div>
            <div>
              <label className="label">Perintah jalan</label>
              <input className="input font-mono text-xs" value={start} onChange={(e) => setStart(e.target.value)} />
            </div>
          </>
        )}
        <label className={cn('flex items-center gap-2 text-sm', !data.limits.lan_available && 'opacity-50')}>
          <input type="checkbox" checked={lan} disabled={!data.limits.lan_available} onChange={(e) => setLan(e.target.checked)} />
          Jaringan kampus
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={tunnel} onChange={(e) => setTunnel(e.target.checked)} />
          Domain sendiri (Cloudflare Tunnel)
        </label>
      </div>
      <button className="btn-primary !py-1.5 text-sm" disabled={save.isPending}
        onClick={() => save.mutate({
          source_dir: folder, app_port: Number(port), install_cmd: install, start_cmd: start,
          lan_enabled: lan, tunnel_enabled: tunnel,
        })}>
        Simpan pengaturan
      </button>

      <div className="border-t border-slate-100 pt-3">
        <p className="label">Variabel lingkungan (rahasia, nilai tidak ditampilkan lagi)</p>
        <div className="mb-2 flex flex-wrap gap-1.5">
          {app.env_keys.length === 0 && <span className="text-xs text-slate-400">Belum ada.</span>}
          {app.env_keys.map((k) => (
            <span key={k} className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2 py-0.5 font-mono text-xs dark:bg-white/10">
              {k}
              <button className="text-slate-400 hover:text-rose-600" title="Hapus" onClick={() => save.mutate({ env_unset: [k] })}>×</button>
            </span>
          ))}
        </div>
        <div className="flex flex-wrap gap-2">
          <input className="input w-48 font-mono text-xs" placeholder="NAMA_VARIABEL" value={envKey}
            onChange={(e) => setEnvKey(e.target.value)} />
          <input type="password" className="input min-w-48 flex-1 font-mono text-xs" placeholder="nilai" value={envVal}
            onChange={(e) => setEnvVal(e.target.value)} autoComplete="off" />
          <button className="btn-ghost !py-1.5 text-sm ring-1 ring-inset ring-slate-200" disabled={!envKey.trim() || save.isPending}
            onClick={() => save.mutate({ env_set: { [envKey.trim()]: envVal } })}>Simpan variabel</button>
        </div>
      </div>
      {msg && <p className="text-xs text-slate-600">{msg}</p>}
    </div>
  )
}

function LogsPanel({ appId }: { appId: number }) {
  const [tab, setTab] = useState<'app' | 'install' | 'tunnel'>('app')
  const q = useQuery({ queryKey: ['web-app-logs', appId], queryFn: () => api.webAppLogs(appId, 300) })
  const text = q.data?.[tab] ?? ''
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-1">
        {(['app', 'install', 'tunnel'] as const).map((t) => (
          <button key={t} className={cn('rounded-md px-2.5 py-1 text-xs', tab === t ? 'bg-brand-600 text-white' : 'bg-slate-100 text-slate-600')}
            onClick={() => setTab(t)}>
            {t === 'app' ? 'Aplikasi' : t === 'install' ? 'Instalasi' : 'Tunnel'}
          </button>
        ))}
        <button className="ml-auto text-xs text-brand-600" onClick={() => q.refetch()}>Muat ulang</button>
      </div>
      <pre className="max-h-96 overflow-auto whitespace-pre-wrap rounded-lg bg-slate-900 p-3 font-mono text-[11px] text-slate-100">
        {q.isLoading ? 'Memuat…' : text.trim() || '(belum ada log)'}
      </pre>
    </div>
  )
}
