import { useEffect, useRef, useState, type FormEvent, type JSX } from 'react'
import { createPortal } from 'react-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import Avatar from '../components/Avatar'
import { PresenceBadge } from '../components/Presence'
import ModelMultiSelect, { parseModelList } from '../components/ModelMultiSelect'
import Spinner from '../components/Spinner'
import {
  IconChevron,
  IconClock,
  IconKey,
  IconMail,
  IconPlus,
  IconSettings,
  IconTrash,
  IconUser,
  IconUsers,
  IconX,
} from '../components/icons'
import { ApiError, api, ssoStatus } from '../lib/api'
import { useAuth } from '../lib/auth'
import { accountSourceLabel, cn, formatDateTime, formatDayTime, parseDate } from '../lib/format'
import { ROLE_META } from '../lib/roles'
import type {
  DevboxStatus,
  User,
  UserCreateResult,
  UserPolicy,
  UserPolicyUpdate,
  UserRole,
} from '../lib/types'

const ROLES: UserRole[] = ['admin', 'dosen', 'mahasiswa']

const ROLE_STYLE: Record<UserRole, string> = {
  admin: 'bg-brand-50 text-brand-700 ring-brand-600/20',
  dosen: 'bg-violet-50 text-violet-700 ring-violet-600/20',
  mahasiswa: 'bg-slate-100 text-slate-600 ring-slate-500/20',
}

export default function Users() {
  const { user } = useAuth()
  const qc = useQueryClient()
  const [showForm, setShowForm] = useState(false)
  const [policyUser, setPolicyUser] = useState<User | null>(null)
  const [holdUser, setHoldUser] = useState<User | null>(null)
  // Hasil terbaru beri/cabut izin dari halaman ini (null = dicabut). Dipakai sampai
  // daftar pengguna dari server ikut memuat kolom izinnya.
  const [holdOverride, setHoldOverride] = useState<Record<number, string | null>>({})
  const [credInfo, setCredInfo] = useState<UserCreateResult | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [search, setSearch] = useState('')
  const [roleFilter, setRoleFilter] = useState<UserRole | 'all'>('all')
  const [sourceFilter, setSourceFilter] = useState('all')

  const usersQ = useQuery({
    queryKey: ['users'],
    queryFn: api.listUsers,
    enabled: user?.role === 'admin',
    // Status Online/Offline ikut diperbarui.
    refetchInterval: 30_000,
  })

  // Akun kampus dan Google lokal lahir dari provider, bukan form password ini.
  const ssoQ = useQuery({ queryKey: ['sso-status'], queryFn: ssoStatus, staleTime: 60_000 })
  const ssoOnly = ssoQ.data?.sso_only ?? false

  // Devbox yang sedang menyala (status & izin jalan terus); cache sama dengan Laporan.
  const devboxQ = useQuery({
    queryKey: ['admin-devbox'],
    queryFn: api.listDevboxes,
    enabled: user?.role === 'admin',
    refetchInterval: 30_000,
  })
  const devboxOf = (id: number): DevboxStatus | undefined =>
    (devboxQ.data ?? []).find((b) => b.user_id === id)
  const holdOf = (u: User): string | null => {
    const v =
      u.id in holdOverride
        ? holdOverride[u.id]
        : (u.devbox_hold_until ?? devboxOf(u.id)?.hold_until ?? null)
    return v && (parseDate(v)?.getTime() ?? 0) > Date.now() ? v : null
  }

  const onActionError = (err: unknown) =>
    setActionError(err instanceof ApiError ? err.message : 'Operasi gagal.')

  const updateMutation = useMutation({
    mutationFn: (args: {
      id: number
      payload: Partial<{ role: UserRole; is_active: boolean }>
    }) => api.updateUser(args.id, args.payload),
    onSuccess: () => {
      setActionError(null)
      void qc.invalidateQueries({ queryKey: ['users'] })
    },
    onError: onActionError,
  })

  const deleteMutation = useMutation({
    mutationFn: (id: number) => api.deleteUser(id),
    onSuccess: () => {
      setActionError(null)
      void qc.invalidateQueries({ queryKey: ['users'] })
    },
    onError: onActionError,
  })

  const resetMutation = useMutation({
    mutationFn: (id: number) => api.resetPassword(id),
    onSuccess: (res) => {
      setActionError(null)
      setCredInfo(res)
      void qc.invalidateQueries({ queryKey: ['users'] })
    },
    onError: onActionError,
  })

  const accessMutation = useMutation({
    mutationFn: (target: User) => api.configureLocalAccess(target.id, !target.access_approved, target.role),
    onSuccess: () => {
      setActionError(null)
      void qc.invalidateQueries({ queryKey: ['users'] })
      void qc.invalidateQueries({ queryKey: ['access-requests'] })
    },
    onError: onActionError,
  })

  if (user?.role !== 'admin') {
    return <div className="card-pad text-rose-600">Akses ditolak (admin saja).</div>
  }

  const currentIsSuper = !!user.is_superadmin
  const list = usersQ.data ?? []
  const counts = {
    total: list.length,
    active: list.filter((u) => u.is_active).length,
    admin: list.filter((u) => u.role === 'admin').length,
    dosen: list.filter((u) => u.role === 'dosen').length,
    mahasiswa: list.filter((u) => u.role === 'mahasiswa').length,
  }
  const q = search.trim().toLowerCase()
  const filtered = list.filter((u) => {
    if (roleFilter !== 'all' && u.role !== roleFilter) return false
    if (sourceFilter === 'local' && !u.is_local) return false
    if (sourceFilter === 'computehub' && u.is_local) return false
    if (!q) return true
    return (
      u.name.toLowerCase().includes(q) ||
      u.email.toLowerCase().includes(q) ||
      (u.username ?? '').toLowerCase().includes(q) ||
      String(u.id) === q.replace(/^#/, '')
    )
  })
  // Super admin selalu tampil paling atas (sisanya ikut urutan dari server = by id).
  const ordered = [...filtered].sort(
    (a, b) => Number(b.is_superadmin) - Number(a.is_superadmin),
  )

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="gradient-text text-2xl font-bold">Users</h1>
          <p className="text-sm text-slate-500">Kelola akun &amp; role pengguna.</p>
        </div>
        {(!ssoOnly || currentIsSuper) && <button onClick={() => setShowForm((v) => !v)} className="btn-primary">
          <IconPlus className="h-4 w-4" />
          Tambah User
        </button>}
      </div>
      <div className="card-pad text-sm text-slate-600">
        Akun lokal dibuat otomatis lewat Google di <a className="font-medium text-brand-600 underline" href="/welcome/user">/welcome/user</a>.
        Admin dapat menyetujui akses dari menu Permintaan Akses atau kolom Akses fitur.
        Status aktif/nonaktif hanya mengatur izin login, bukan persetujuan fitur.
      </div>

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <UserStat
          label="Total Pengguna"
          value={counts.total}
          sub={`${counts.active} aktif`}
          gradient="from-slate-700 to-slate-900"
          Icon={IconUsers}
          active={roleFilter === 'all' && !search}
          onClick={() => {
            setRoleFilter('all')
            setSearch('')
          }}
        />
        <UserStat
          label="Administrator"
          value={counts.admin}
          gradient={ROLE_META.admin.avatar}
          Icon={ROLE_META.admin.Icon}
          active={roleFilter === 'admin'}
          onClick={() => setRoleFilter((r) => (r === 'admin' ? 'all' : 'admin'))}
        />
        <UserStat
          label="Dosen"
          value={counts.dosen}
          gradient={ROLE_META.dosen.avatar}
          Icon={ROLE_META.dosen.Icon}
          active={roleFilter === 'dosen'}
          onClick={() => setRoleFilter((r) => (r === 'dosen' ? 'all' : 'dosen'))}
        />
        <UserStat
          label="Mahasiswa"
          value={counts.mahasiswa}
          gradient={ROLE_META.mahasiswa.avatar}
          Icon={ROLE_META.mahasiswa.Icon}
          active={roleFilter === 'mahasiswa'}
          onClick={() =>
            setRoleFilter((r) => (r === 'mahasiswa' ? 'all' : 'mahasiswa'))
          }
        />
      </div>

      {actionError && (
        <div className="flex items-start justify-between gap-3 rounded-lg bg-rose-50 px-4 py-3 text-sm text-rose-700 ring-1 ring-inset ring-rose-600/20">
          <span>
            <b>Gagal:</b> {actionError}
          </span>
          <button
            onClick={() => setActionError(null)}
            className="shrink-0 text-rose-400 transition hover:text-rose-600"
            title="Tutup"
          >
            <IconX className="h-4 w-4" />
          </button>
        </div>
      )}

      {showForm && (
        <CreateUserForm
          canCreateAdmin={currentIsSuper}
          ssoOnly={ssoOnly}
          onDone={(result) => {
            setShowForm(false)
            if (result) setCredInfo(result)
            void qc.invalidateQueries({ queryKey: ['users'] })
          }}
        />
      )}

      <div className="card overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 p-4">
          <input
            className="input max-w-xs"
            placeholder="Cari nama, email, username, atau #id…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <select
            className="input w-auto"
            aria-label="Filter sumber akun"
            value={sourceFilter}
            onChange={(e) => setSourceFilter(e.target.value)}
          >
            <option value="all">Semua sumber akun</option>
            <option value="computehub">ComputeHub (SSO / pengelola)</option>
            <option value="local">Lokal</option>
          </select>
          <span className="text-xs text-slate-500">
            {filtered.length} dari {counts.total} pengguna
            {roleFilter !== 'all' && ` · ${ROLE_META[roleFilter].label}`}
          </span>
        </div>
        {usersQ.isLoading ? (
          <Spinner label="Memuat user…" className="p-6" />
        ) : filtered.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-400">
            Tidak ada pengguna yang cocok.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200">
              <thead className="bg-slate-50">
                <tr>
                  <th className="table-th" title="ID akun — dipakai pada folder penyimpanan (users/ID), container Devbox (ch-devbox-ID), dan log">ID</th>
                  <th className="table-th">Nama</th>
                  <th className="table-th">Email</th>
                  <th className="table-th">Username</th>
                  <th className="table-th">Sumber akun</th>
                  <th className="table-th">Role</th>
                  <th className="table-th">Status</th>
                  <th className="table-th">Akses fitur</th>
                  <th className="table-th">Dibuat</th>
                  <th className="table-th"></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {ordered.map((u) => {
                  const self = u.id === user.id
                  const locked =
                    self ||
                    !!u.is_superadmin ||
                    (u.role === 'admin' && !currentIsSuper)
                  // Admin biasa tak boleh mengangkat akun ke 'admin' (hanya admin utama).
                  const roleOptions = u.is_local
                    ? ROLES.filter((r) => r !== 'admin')
                    : currentIsSuper
                    ? ROLES
                    : ROLES.filter((r) => r !== 'admin' || r === u.role)
                  return (
                    <tr key={u.id} className="hover:bg-slate-50">
                      <td className="table-td whitespace-nowrap font-mono text-sm font-semibold text-slate-700" data-testid="user-id">
                        #{u.id}
                      </td>
                      <td className="table-td">
                        <div className="flex items-center gap-2.5">
                          <div
                            className={cn(
                              'shrink-0 rounded-full bg-gradient-to-br p-[2px] shadow-sm',
                              ROLE_META[u.role].avatar,
                            )}
                          >
                            <Avatar
                              src={u.avatar}
                              name={u.name}
                              gradient={ROLE_META[u.role].avatar}
                              className="h-8 w-8 rounded-full text-xs ring-2 ring-white"
                            />
                          </div>
                          <div className="min-w-0">
                            <span className="font-semibold text-slate-800">
                              {u.name}
                              {self && (
                                <span className="ml-2 text-xs text-slate-400">(Anda)</span>
                              )}
                              {u.is_superadmin && (
                                <span className="ml-2 text-xs text-brand-500">
                                  (super admin)
                                </span>
                              )}
                            </span>
                            <div>
                              <PresenceBadge lastSeen={u.last_seen_at} />
                            </div>
                            {holdOf(u) && (
                              <span
                                className="mt-0.5 inline-flex items-center gap-1 rounded-full bg-indigo-50 px-2 py-0.5 text-[11px] font-medium text-indigo-700 ring-1 ring-inset ring-indigo-600/20"
                                title="Izin admin: devbox tidak dihentikan otomatis sampai waktu ini"
                              >
                                <IconClock className="h-3 w-3" />
                                Devbox jalan terus s/d {formatDayTime(holdOf(u))}
                              </span>
                            )}
                          </div>
                        </div>
                      </td>
                      <td className="table-td text-slate-600">{u.email}</td>
                      <td className="table-td">
                        {u.username ? (
                          <span className="rounded-md bg-slate-100 px-2 py-0.5 font-mono text-xs text-slate-600 ring-1 ring-inset ring-slate-200">
                            {u.username}
                          </span>
                        ) : (
                          <span className="text-xs text-slate-300">—</span>
                        )}
                      </td>
                      <td className="table-td">
                        <span className="badge bg-slate-100 text-slate-600">
                          {accountSourceLabel(u)}
                        </span>
                      </td>
                      <td className="table-td">
                        {u.is_superadmin ? (
                          <span className="inline-flex items-center gap-1.5 rounded-full bg-gradient-to-r from-amber-50 to-brand-50 px-2.5 py-1 text-xs font-semibold text-brand-700 ring-1 ring-inset ring-brand-500/30">
                            <RoleIcon role={u.role} className="h-3.5 w-3.5" />
                            super admin
                          </span>
                        ) : (
                          <div className="flex items-center gap-2">
                            <span
                              className={cn(
                                'grid h-6 w-6 shrink-0 place-items-center rounded-md ring-1 ring-inset',
                                ROLE_META[u.role].badge,
                              )}
                            >
                              <RoleIcon role={u.role} className="h-3.5 w-3.5" />
                            </span>
                            <select
                              className={cn('badge cursor-pointer', ROLE_STYLE[u.role])}
                              value={u.role}
                              disabled={locked || updateMutation.isPending}
                              onChange={(e) =>
                                updateMutation.mutate({
                                  id: u.id,
                                  payload: { role: e.target.value as UserRole },
                                })
                              }
                            >
                              {roleOptions.map((r) => (
                                <option key={r} value={r}>
                                  {r}
                                </option>
                              ))}
                            </select>
                          </div>
                        )}
                      </td>
                      <td className="table-td">
                        <button
                          disabled={locked || updateMutation.isPending}
                          onClick={() =>
                            updateMutation.mutate({
                              id: u.id,
                              payload: {
                                is_active: !u.is_active,
                                ...(!u.is_active && u.is_local ? { role: u.role } : {}),
                              },
                            })
                          }
                          className={cn(
                            'inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium ring-1 ring-inset transition',
                            u.is_active
                              ? 'bg-emerald-50 text-emerald-700 ring-emerald-600/20'
                              : 'bg-slate-100 text-slate-500 ring-slate-500/20',
                            !locked && 'cursor-pointer hover:brightness-95',
                          )}
                        >
                          <span
                            className={cn(
                              'h-1.5 w-1.5 rounded-full',
                              u.is_active ? 'bg-emerald-500' : 'bg-slate-400',
                            )}
                          />
                          {u.is_active ? 'aktif' : 'nonaktif'}
                        </button>
                      </td>
                      <td className="table-td">
                        {u.is_local ? <button
                          className={cn('badge', u.access_approved ? 'bg-emerald-50 text-emerald-700' : 'bg-amber-50 text-amber-700')}
                          disabled={locked || accessMutation.isPending || !u.is_active}
                          onClick={() => {
                            if (!u.access_approved || window.confirm(`Cabut akses fitur ${u.name}? Dashboard tetap dapat digunakan.`)) {
                              accessMutation.mutate(u)
                            }
                          }}
                        >{u.access_approved ? 'Disetujui — cabut akses' : 'Terkunci — setujui akses'}</button>
                          : <span className="text-xs text-slate-500">Sesuai peran</span>}
                      </td>
                      <td className="table-td text-slate-500">
                        {formatDateTime(u.created_at)}
                      </td>
                      <td className="table-td text-right">
                        {!locked && (
                          <RowActions
                            name={u.name}
                            busy={resetMutation.isPending || deleteMutation.isPending}
                            onPolicy={() => setPolicyUser(u)}
                            onHold={() => setHoldUser(u)}
                            onReset={() => {
                              if (u.is_local) {
                                setActionError('Akun lokal memakai Google, bukan password aplikasi.')
                                return
                              }
                              if (
                                window.confirm(
                                  `Reset password untuk ${u.name}? Password baru akan dibuat & dikirim ke email user.`,
                                )
                              ) {
                                resetMutation.mutate(u.id)
                              }
                            }}
                            onDelete={() => {
                              if (
                                window.confirm(
                                  `Hapus akun ${u.name} (${u.email})? Tindakan ini permanen.`,
                                )
                              ) {
                                deleteMutation.mutate(u.id)
                              }
                            }}
                          />
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {policyUser && (
        <PolicyEditorModal
          user={policyUser}
          onClose={() => setPolicyUser(null)}
          onSaved={() => {
            setPolicyUser(null)
            void qc.invalidateQueries({ queryKey: ['admin-usage'] })
          }}
        />
      )}

      {credInfo && (
        <CredentialsModal info={credInfo} onClose={() => setCredInfo(null)} />
      )}

      {holdUser && (
        <DevboxHoldModal
          user={holdUser}
          holdUntil={holdOf(holdUser)}
          devbox={devboxOf(holdUser.id)}
          onClose={() => setHoldUser(null)}
          onChanged={(res) => {
            setHoldOverride((m) => ({ ...m, [holdUser.id]: res.hold_until ?? null }))
            void qc.invalidateQueries({ queryKey: ['admin-devbox'] })
          }}
        />
      )}
    </div>
  )
}

const HOLD_HOURS = [12, 24, 48, 72]

/** Izin admin "jalan terus" Devbox — bisa diberikan sebelum devbox dinyalakan. */
function DevboxHoldModal({
  user,
  holdUntil,
  devbox,
  onClose,
  onChanged,
}: {
  user: User
  holdUntil: string | null
  devbox?: DevboxStatus
  onClose: () => void
  onChanged: (res: DevboxStatus) => void
}) {
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState<string | null>(null)
  const mut = useMutation({
    mutationFn: (hours: number | null) =>
      hours ? api.holdUserDevbox(user.id, hours) : api.releaseUserDevboxHold(user.id),
    onSuccess: (res, hours) => {
      setError(null)
      setDone(hours ? `Izin ${hours} jam diberikan.` : 'Izin dicabut.')
      onChanged(res)
    },
    onError: (e: unknown) => {
      setDone(null)
      setError(e instanceof ApiError ? e.message : 'Operasi gagal.')
    },
  })

  // Portal ke body: halaman dibungkus .page-enter (transform) yang membuat
  // position:fixed dihitung relatif ke konten, bukan viewport.
  return createPortal(
    <div
      className="fixed inset-0 z-50 grid place-items-center bg-slate-900/60 p-4 backdrop-blur-sm"
      onClick={onClose}
    >
      <div
        className="card w-full max-w-md animate-fade-in"
        onClick={(e) => e.stopPropagation()}
        data-testid="devbox-hold-modal"
      >
        <div className="flex items-center justify-between border-b border-slate-100 px-5 py-4">
          <div>
            <h2 className="font-semibold text-slate-800">Devbox jalan terus — {user.name}</h2>
            <p className="text-xs text-slate-500">
              Izin sementara agar devbox tidak dihentikan otomatis.
            </p>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100"
            title="Tutup"
          >
            <IconX className="h-5 w-5" />
          </button>
        </div>

        <div className="space-y-4 p-5 text-sm text-slate-600">
          <div className="space-y-1 rounded-xl bg-slate-50 p-3 ring-1 ring-inset ring-slate-200">
            <p>
              Izin:{' '}
              {holdUntil ? (
                <b className="text-indigo-700">aktif sampai {formatDayTime(holdUntil)}</b>
              ) : (
                <b>belum ada</b>
              )}
            </p>
            <p>
              Devbox:{' '}
              {devbox
                ? `sedang menyala (${devbox.device === 'gpu' ? `GPU ${devbox.gpu_index ?? '-'}` : 'CPU'})`
                : 'belum menyala — izin langsung berlaku begitu dinyalakan'}
            </p>
          </div>

          <ul className="list-disc space-y-1 pl-5 text-xs text-slate-500">
            <li>
              Selama izin berlaku, devbox tidak dihentikan karena VS Code terputus, menganggur,
              atau batas 12 jam. Setelah berakhir, aturan biasa berlaku lagi.
            </li>
            <li>
              Devbox tetap memakai satu slot; bila memakai GPU, VRAM-nya ikut tertahan.
            </li>
            <li>
              {user.role === 'mahasiswa'
                ? 'Kuota GPU harian akun ini tetap berlaku.'
                : 'Dosen/admin tidak punya kuota GPU harian: GPU devbox-nya tertahan sampai izin berakhir.'}
            </li>
            <li>
              Pemilik mendapat notifikasi saat izin diberi, dicabut, dan 30 menit sebelum
              berakhir. Tercatat di Log Aktivitas Admin.
            </li>
          </ul>

          <div className="space-y-2">
            <p className="text-xs font-medium text-slate-700">
              {holdUntil ? 'Ganti izin (dihitung dari sekarang):' : 'Beri izin dari sekarang:'}
            </p>
            <div className="flex flex-wrap gap-2">
              {HOLD_HOURS.map((h) => (
                <button
                  key={h}
                  type="button"
                  className="btn-ghost ring-1 ring-inset ring-slate-200"
                  disabled={mut.isPending}
                  onClick={() => mut.mutate(h)}
                >
                  {h} jam
                </button>
              ))}
              {holdUntil && (
                <button
                  type="button"
                  className="ml-auto inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-sm font-medium text-rose-600 ring-1 ring-inset ring-rose-200 hover:bg-rose-50 disabled:opacity-50"
                  disabled={mut.isPending}
                  onClick={() => mut.mutate(null)}
                >
                  Cabut izin
                </button>
              )}
            </div>
            {mut.isPending && <Spinner label="Menyimpan…" />}
            {done && !mut.isPending && <p className="text-xs text-emerald-600">{done}</p>}
            {error && <p className="text-xs text-rose-600">{error}</p>}
          </div>
        </div>
      </div>
    </div>,
    document.body,
  )
}

function CreateUserForm({
  onDone,
  canCreateAdmin,
  ssoOnly,
}: {
  onDone: (result?: UserCreateResult) => void
  canCreateAdmin: boolean
  ssoOnly: boolean
}) {
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [role, setRole] = useState<UserRole>(ssoOnly ? 'admin' : 'mahasiswa')
  const [error, setError] = useState<string | null>(null)
  const roleOptions = ssoOnly
    ? (['admin'] as UserRole[])
    : canCreateAdmin
      ? ROLES
      : ROLES.filter((r) => r !== 'admin')

  const mutation = useMutation({
    mutationFn: () =>
      api.createUser({ name: name.trim(), email: email.trim(), role }),
    onSuccess: (result) => onDone(result),
    onError: (err) =>
      setError(err instanceof ApiError ? err.message : 'Gagal membuat user.'),
  })

  const submit = (e: FormEvent) => {
    e.preventDefault()
    setError(null)
    mutation.mutate()
  }

  return (
    <form onSubmit={submit} className="card-pad space-y-5">
      <div className="flex items-center gap-3">
        <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-gradient-to-br from-brand-500 to-indigo-500 text-white shadow-sm">
          <IconPlus className="h-5 w-5" />
        </span>
        <div>
          <h2 className="font-semibold text-slate-800">Tambah user baru</h2>
          <p className="text-sm text-slate-500">
            {ssoOnly
              ? 'Mode satu pintu SSO: hanya akun ADMIN yang bisa dibuat manual — akun mahasiswa/dosen lahir otomatis saat login SSO pertama.'
              : 'Username & password dibuat otomatis — ditampilkan sekali & dikirim ke email user.'}
          </p>
        </div>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <div>
          <label className="label">Nama lengkap</label>
          <div className="relative">
            <IconUser className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              className="input pl-10"
              placeholder="mis. Andi Saputra"
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
            />
          </div>
        </div>
        <div>
          <label className="label">Email</label>
          <div className="relative">
            <IconMail className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              type="email"
              className="input pl-10"
              placeholder="nama@unismuh.ac.id"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
            />
          </div>
        </div>
      </div>

      <div>
        <label className="label">Role</label>
        <div className="flex flex-wrap gap-2">
          {roleOptions.map((r) => {
            const meta = ROLE_META[r]
            const selected = role === r
            return (
              <button
                key={r}
                type="button"
                onClick={() => setRole(r)}
                className={cn(
                  'flex flex-1 items-center gap-2 rounded-xl border p-3 transition min-w-[110px]',
                  selected
                    ? cn(
                        'border-transparent bg-gradient-to-br text-white shadow-md',
                        meta.avatar,
                      )
                    : 'border-slate-200 bg-white text-slate-600 hover:border-slate-300 hover:bg-slate-50',
                )}
              >
                <RoleIcon role={r} className="h-5 w-5 shrink-0" />
                <span className="text-sm font-medium">{meta.label}</span>
              </button>
            )
          })}
        </div>
      </div>

      {error && (
        <div className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700 ring-1 ring-inset ring-rose-600/20">
          {error}
        </div>
      )}

      <div className="flex gap-2">
        <button type="submit" className="btn-primary" disabled={mutation.isPending}>
          {mutation.isPending ? 'Menyimpan…' : 'Buat akun'}
        </button>
        <button type="button" className="btn-ghost" onClick={() => onDone()}>
          Batal
        </button>
      </div>
    </form>
  )
}

function PolicyEditorModal({
  user,
  onClose,
  onSaved,
}: {
  user: User
  onClose: () => void
  onSaved: () => void
}) {
  const policyQ = useQuery({
    queryKey: ['user-policy', user.id],
    queryFn: () => api.getUserPolicy(user.id),
  })

  // Portal ke body: halaman dibungkus .page-enter (transform) yang membuat
  // position:fixed dihitung relatif ke konten, bukan viewport.
  return createPortal(
    <div
      className="fixed inset-0 z-50 grid place-items-center bg-slate-900/60 p-4 backdrop-blur-sm"
      onClick={onClose}
    >
      <div
        className="card w-full max-w-lg animate-fade-in"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-slate-100 px-5 py-4">
          <div>
            <h2 className="font-semibold text-slate-800">
              Limit khusus — {user.name}
            </h2>
            <p className="text-xs text-slate-500">
              Kosongkan sebuah kolom = ikut pengaturan global.
            </p>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100"
            title="Tutup"
          >
            <IconX className="h-5 w-5" />
          </button>
        </div>
        {policyQ.isLoading || !policyQ.data ? (
          <Spinner label="Memuat limit…" className="p-8" />
        ) : (
          <PolicyForm userId={user.id} policy={policyQ.data} onSaved={onSaved} />
        )}
      </div>
    </div>,
    document.body,
  )
}

function PolicyForm({
  userId,
  policy,
  onSaved,
}: {
  userId: number
  policy: UserPolicy
  onSaved: () => void
}) {
  const qc = useQueryClient()
  const { user: currentUser } = useAuth()
  const isSuper = !!currentUser?.is_superadmin
  const ov = policy.overrides
  const eff = policy.effective
  const modelsQ = useQuery({ queryKey: ['assistant-models'], queryFn: api.getAssistantModels })
  const models = modelsQ.data ?? []

  const [quota, setQuota] = useState(
    ov.daily_gpu_seconds_quota != null
      ? String(ov.daily_gpu_seconds_quota / 3600)
      : '',
  )
  const [conc, setConc] = useState(
    ov.max_concurrent_jobs != null ? String(ov.max_concurrent_jobs) : '',
  )
  const [tlim, setTlim] = useState(
    ov.max_time_limit_seconds != null
      ? String(Math.round(ov.max_time_limit_seconds / 60))
      : '',
  )
  const [vram, setVram] = useState(
    ov.max_gpu_memory_mb != null ? String(ov.max_gpu_memory_mb) : '',
  )
  const [ram, setRam] = useState(ov.max_ram_mb != null ? String(ov.max_ram_mb) : '')
  const [cpu, setCpu] = useState(
    ov.max_cpu_threads != null ? String(ov.max_cpu_threads) : '',
  )
  const [storage, setStorage] = useState(
    ov.max_storage_mb != null ? String(ov.max_storage_mb) : '',
  )
  const [amodels, setAmodels] = useState<string[]>(parseModelList(ov.assistant_model))
  const [mgpu, setMgpu] = useState(ov.allow_multi_gpu === true)
  const [webMax, setWebMax] = useState(ov.max_web_apps != null ? String(ov.max_web_apps) : '')
  const [webCpu, setWebCpu] = useState(ov.web_cpu != null ? String(ov.web_cpu) : '')
  const [webRam, setWebRam] = useState(ov.web_ram_mb != null ? String(ov.web_ram_mb) : '')
  const [webDays, setWebDays] = useState(ov.web_valid_days != null ? String(ov.web_valid_days) : '')
  const [error, setError] = useState<string | null>(null)

  const mutation = useMutation({
    mutationFn: () => {
      const num = (s: string) => (s.trim() === '' ? null : Number(s))
      const payload: UserPolicyUpdate = {
        daily_gpu_seconds_quota:
          quota.trim() === '' ? null : Math.round(Number(quota) * 3600),
        max_concurrent_jobs: num(conc),
        max_time_limit_seconds:
          tlim.trim() === '' ? null : Math.round(Number(tlim) * 60),
        max_gpu_memory_mb: num(vram),
        max_ram_mb: num(ram),
        max_cpu_threads: num(cpu),
      }
      // Kuota penyimpanan: admin & super admin sama-sama boleh mengatur.
      payload.max_storage_mb = num(storage)
      payload.assistant_model = amodels.length ? amodels.join(',') : null
      payload.max_web_apps = num(webMax)
      payload.web_cpu = num(webCpu)
      payload.web_ram_mb = num(webRam)
      payload.web_valid_days = num(webDays)
      // Izin 2 GPU: HANYA super admin (backend menolak dari admin biasa) —
      // field di-OMIT untuk admin biasa supaya simpan field lain tetap jalan.
      if (isSuper) payload.allow_multi_gpu = mgpu ? true : null
      return api.updateUserPolicy(userId, payload)
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['user-policy', userId] })
      onSaved()
    },
    onError: (err) =>
      setError(err instanceof ApiError ? err.message : 'Gagal menyimpan limit.'),
  })

  const submit = (e: FormEvent) => {
    e.preventDefault()
    setError(null)
    mutation.mutate()
  }

  return (
    <form onSubmit={submit} className="space-y-4 p-5">
      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <label className="label">Kuota GPU harian (jam)</label>
          <input
            type="number"
            min={0}
            step="0.5"
            className="input"
            value={quota}
            onChange={(e) => setQuota(e.target.value)}
            placeholder={`global: ${(eff.daily_gpu_seconds_quota / 3600).toFixed(1)} jam`}
          />
        </div>
        <div>
          <label className="label">Maks job paralel</label>
          <input
            type="number"
            min={0}
            step="1"
            className="input"
            value={conc}
            onChange={(e) => setConc(e.target.value)}
            placeholder={`global: ${eff.max_concurrent_jobs}`}
          />
        </div>
        <div>
          <label className="label">Batas waktu / job (menit)</label>
          <input
            type="number"
            min={0}
            step="1"
            className="input"
            value={tlim}
            onChange={(e) => setTlim(e.target.value)}
            placeholder={`global: ${Math.round(eff.max_time_limit_seconds / 60)} mnt`}
          />
        </div>
        <div>
          <label className="label">Maks VRAM (MiB)</label>
          <input
            type="number"
            min={0}
            step="512"
            className="input"
            value={vram}
            onChange={(e) => setVram(e.target.value)}
            placeholder={`global: ${eff.max_gpu_memory_mb}`}
          />
        </div>
        <div>
          <label className="label">Maks RAM (MiB)</label>
          <input
            type="number"
            min={0}
            step="512"
            className="input"
            value={ram}
            onChange={(e) => setRam(e.target.value)}
            placeholder={`global: ${eff.max_ram_mb}`}
          />
        </div>
        <div>
          <label className="label">Maks thread CPU</label>
          <input
            type="number"
            min={0}
            step="1"
            className="input"
            value={cpu}
            onChange={(e) => setCpu(e.target.value)}
            placeholder={`global: ${eff.max_cpu_threads || 'default'}`}
          />
        </div>
        <div className="sm:col-span-2">
          <label className="label">
            Kuota penyimpanan /persist (MiB){' '}
            <span className="text-[11px] font-normal text-slate-400">
              — admin/super admin; 0 = tanpa batas
            </span>
          </label>
          <input
            type="number"
            min={0}
            step="512"
            className="input"
            value={storage}
            onChange={(e) => setStorage(e.target.value)}
            placeholder={`global: ${eff.max_storage_mb ? `${eff.max_storage_mb} MiB` : 'tanpa batas'}`}
          />
        </div>
        <div className="sm:col-span-2 rounded-xl border border-slate-200 p-3">
          <p className="mb-2 text-xs font-semibold text-slate-600">
            Web Saya (hosting web/API/bot){' '}
            <span className="font-normal text-slate-400">— kosong = ikut Pengaturan; 0 = tanpa batas</span>
          </p>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="label">Maks jumlah web</label>
              <input type="number" min={0} step="1" className="input" value={webMax}
                onChange={(e) => setWebMax(e.target.value)}
                placeholder={`global: ${eff.max_web_apps || 'tanpa batas'}`} />
            </div>
            <div>
              <label className="label">Masa berlaku (hari)</label>
              <input type="number" min={0} step="1" className="input" value={webDays}
                onChange={(e) => setWebDays(e.target.value)}
                placeholder={`global: ${eff.web_valid_days || 'tanpa batas'}`} />
            </div>
            <div>
              <label className="label">CPU per web (vCPU)</label>
              <input type="number" min={0} step="0.5" className="input" value={webCpu}
                onChange={(e) => setWebCpu(e.target.value)}
                placeholder={`global: ${eff.web_cpu || 'tanpa batas'}`} />
            </div>
            <div>
              <label className="label">RAM per web (MiB)</label>
              <input type="number" min={0} step="256" className="input" value={webRam}
                onChange={(e) => setWebRam(e.target.value)}
                placeholder={`global: ${eff.web_ram_mb || 'tanpa batas'}`} />
            </div>
          </div>
          <p className="mt-2 text-[11px] text-slate-400">
            Berlaku untuk web yang disetujui berikutnya; web yang sudah berjalan diubah di Hosting Web.
          </p>
        </div>
        <div className="sm:col-span-2">
          <label className="label">
            Model Asisten AI{' '}
            <span className="text-[11px] font-normal text-slate-400">
              — boleh lebih dari satu; kosong = ikut default peran
            </span>
          </label>
          <ModelMultiSelect
            value={amodels}
            models={models}
            onChange={setAmodels}
            emptyHint={`Kosong → ikut default peran (${eff.assistant_model || 'semua model 🧰 tools di devbox'}).`}
          />
        </div>
        <div className="sm:col-span-2">
          <label
            className={cn(
              'flex items-start gap-3 rounded-xl border px-3.5 py-3',
              mgpu
                ? 'border-amber-300 bg-amber-50/60'
                : 'border-slate-200 bg-slate-50/60',
              !isSuper && 'opacity-60',
            )}
          >
            <input
              type="checkbox"
              className="mt-0.5 h-4 w-4 accent-amber-600"
              checked={mgpu}
              disabled={!isSuper}
              onChange={(e) => setMgpu(e.target.checked)}
            />
            <span>
              <span className="block text-sm font-semibold text-slate-700">
                Izinkan job 2 GPU (memborong seluruh server)
              </span>
              <span className="block text-[11px] text-slate-500">
                Job 2 GPU memesan KEDUA GPU secara eksklusif — pengguna lain
                mengantre sampai selesai.{' '}
                {isSuper
                  ? 'Berikan hanya untuk kebutuhan nyata (mis. model tak muat 1 GPU).'
                  : 'Hanya administrator utama yang dapat mengubah izin ini.'}
              </span>
            </span>
          </label>
        </div>
      </div>

      {error && (
        <div className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700 ring-1 ring-inset ring-rose-600/20">
          {error}
        </div>
      )}

      <div className="flex gap-2">
        <button type="submit" className="btn-primary" disabled={mutation.isPending}>
          {mutation.isPending ? 'Menyimpan…' : 'Simpan limit'}
        </button>
        <button
          type="button"
          className="btn-ghost"
          onClick={() => {
            setQuota('')
            setConc('')
            setTlim('')
            setVram('')
            setRam('')
          }}
        >
          Reset ke global
        </button>
      </div>
    </form>
  )
}

function RoleIcon({ role, className }: { role: UserRole; className?: string }) {
  const I = ROLE_META[role].Icon
  return <I className={className} />
}

function UserStat({
  label,
  value,
  sub,
  gradient,
  Icon,
  active,
  onClick,
}: {
  label: string
  value: number
  sub?: string
  gradient: string
  Icon: (p: { className?: string }) => JSX.Element
  active?: boolean
  onClick?: () => void
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        'card flex items-center gap-3 p-4 text-left transition hover-lift',
        active && 'ring-2 ring-brand-400',
      )}
    >
      <span
        className={cn(
          'grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-gradient-to-br shadow-sm',
          gradient,
        )}
      >
        <Icon className="h-5 w-5 text-white" />
      </span>
      <div className="min-w-0">
        <div className="text-2xl font-bold leading-tight text-slate-800">{value}</div>
        <div className="truncate text-xs font-medium text-slate-500">{label}</div>
        {sub && (
          <div className="text-[11px] font-medium text-emerald-600">{sub}</div>
        )}
      </div>
    </button>
  )
}

const ACTION_TONES = {
  brand: {
    chip: 'bg-brand-50 text-brand-600 ring-brand-600/20',
    hover: 'hover:bg-brand-50/60',
    title: 'text-slate-700',
  },
  amber: {
    chip: 'bg-amber-50 text-amber-600 ring-amber-600/20',
    hover: 'hover:bg-amber-50/60',
    title: 'text-slate-700',
  },
  rose: {
    chip: 'bg-rose-50 text-rose-600 ring-rose-600/20',
    hover: 'hover:bg-rose-50/70',
    title: 'text-rose-600',
  },
} as const

function ActionItem({
  Icon,
  tone,
  title,
  desc,
  onClick,
}: {
  Icon: (p: { className?: string }) => JSX.Element
  tone: keyof typeof ACTION_TONES
  title: string
  desc: string
  onClick: () => void
}) {
  const t = ACTION_TONES[tone]
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        'flex w-full items-center gap-3 rounded-xl px-2.5 py-2 text-left transition',
        t.hover,
      )}
    >
      <span
        className={cn(
          'grid h-8 w-8 shrink-0 place-items-center rounded-lg ring-1 ring-inset',
          t.chip,
        )}
      >
        <Icon className="h-4 w-4" />
      </span>
      <span className="min-w-0">
        <span className={cn('block text-sm font-medium', t.title)}>{title}</span>
        <span className="block truncate text-xs text-slate-400">{desc}</span>
      </span>
    </button>
  )
}

function RowActions({
  name,
  busy,
  onPolicy,
  onHold,
  onReset,
  onDelete,
}: {
  name?: string
  busy: boolean
  onPolicy: () => void
  onHold: () => void
  onReset: () => void
  onDelete: () => void
}) {
  const [open, setOpen] = useState(false)
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null)
  const btnRef = useRef<HTMLButtonElement>(null)
  const MENU_W = 256

  const place = () => {
    const el = btnRef.current
    if (!el) return
    const r = el.getBoundingClientRect()
    let left = r.right - MENU_W
    if (left < 8) left = 8
    let top = r.bottom + 6
    // Buka ke ATAS bila ruang bawah sempit (mis. baris terbawah).
    if (top + 340 > window.innerHeight && r.top - 340 > 0) {
      top = r.top - 346
    }
    setPos({ top, left })
  }

  const toggle = () => {
    if (!open) place()
    setOpen((v) => !v)
  }

  // Tutup saat halaman digulir / ukuran berubah (posisi fixed jadi tak meleset).
  // Namun ABAIKAN scroll yang terjadi tepat saat menu dibuka: mengklik tombol "Aksi"
  // di tepi tabel yang overflow memicu focus-scroll yang dulu menutup menu seketika.
  useEffect(() => {
    if (!open) return
    let armed = false
    const arm = setTimeout(() => {
      armed = true
    }, 350)
    const close = () => {
      if (armed) setOpen(false)
    }
    window.addEventListener('scroll', close, true)
    window.addEventListener('resize', close)
    return () => {
      clearTimeout(arm)
      window.removeEventListener('scroll', close, true)
      window.removeEventListener('resize', close)
    }
  }, [open])

  return (
    <div className="inline-block text-left">
      <button
        ref={btnRef}
        type="button"
        onClick={toggle}
        disabled={busy}
        className={cn(
          'inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-sm font-medium ring-1 ring-inset transition disabled:opacity-50',
          open
            ? 'bg-brand-50 text-brand-700 ring-brand-300'
            : 'text-slate-600 ring-slate-200 hover:bg-slate-50 hover:text-slate-800',
        )}
      >
        Aksi
        <IconChevron className={cn('h-3.5 w-3.5 transition', open && 'rotate-180')} />
      </button>
      {open &&
        pos &&
        createPortal(
          <>
            <div className="fixed inset-0 z-[60]" onClick={() => setOpen(false)} />
            <div
              style={{ top: pos.top, left: pos.left, width: MENU_W }}
              className="fixed z-[70] overflow-hidden rounded-2xl bg-white text-left shadow-xl ring-1 ring-slate-200 animate-fade-in"
            >
              {name && (
                <div className="border-b border-slate-100 bg-slate-50/70 px-4 py-2.5">
                  <p className="text-[11px] uppercase tracking-wide text-slate-400">
                    Kelola akun
                  </p>
                  <p className="truncate text-sm font-semibold text-slate-700">
                    {name}
                  </p>
                </div>
              )}
              <div className="p-1.5">
                <ActionItem
                  Icon={IconSettings}
                  tone="brand"
                  title="Kelola Kebijakan"
                  desc="Atur limit CPU, RAM, GPU & kuota"
                  onClick={() => {
                    setOpen(false)
                    onPolicy()
                  }}
                />
                <ActionItem
                  Icon={IconClock}
                  tone="brand"
                  title="Devbox jalan terus"
                  desc="Izinkan devbox tetap menyala sementara"
                  onClick={() => {
                    setOpen(false)
                    onHold()
                  }}
                />
                <ActionItem
                  Icon={IconKey}
                  tone="amber"
                  title="Reset Password"
                  desc="Buat password baru & kirim email"
                  onClick={() => {
                    setOpen(false)
                    onReset()
                  }}
                />
                <div className="my-1.5 border-t border-slate-100" />
                <ActionItem
                  Icon={IconTrash}
                  tone="rose"
                  title="Hapus Akun"
                  desc="Permanen — tidak bisa dibatalkan"
                  onClick={() => {
                    setOpen(false)
                    onDelete()
                  }}
                />
              </div>
            </div>
          </>,
          document.body,
        )}
    </div>
  )
}

function CredentialsModal({
  info,
  onClose,
}: {
  info: UserCreateResult
  onClose: () => void
}) {
  const [copied, setCopied] = useState<'user' | 'pw' | null>(null)
  const copy = async (text: string | null | undefined, which: 'user' | 'pw') => {
    if (!text) return
    try {
      await navigator.clipboard.writeText(text)
      setCopied(which)
      window.setTimeout(() => setCopied(null), 1500)
    } catch {
      setCopied(null)
    }
  }
  // Portal ke body: halaman dibungkus .page-enter (transform) yang membuat
  // position:fixed dihitung relatif ke konten, bukan viewport.
  return createPortal(
    <div
      className="fixed inset-0 z-50 grid place-items-center bg-slate-900/60 p-4 backdrop-blur-sm"
      onClick={onClose}
    >
      <div
        className="card w-full max-w-md animate-fade-in overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="bg-gradient-to-br from-brand-500 to-indigo-600 px-5 py-4 text-white">
          <div className="flex items-center gap-3">
            <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-white/20">
              <IconKey className="h-5 w-5" />
            </span>
            <div className="min-w-0">
              <h2 className="font-semibold">Kredensial akun</h2>
              <p className="text-xs text-white/80">
                Password hanya ditampilkan sekali — simpan baik-baik.
              </p>
            </div>
            <button
              onClick={onClose}
              className="ml-auto shrink-0 rounded-lg p-1.5 text-white/80 transition hover:bg-white/15 hover:text-white"
              title="Tutup"
            >
              <IconX className="h-5 w-5" />
            </button>
          </div>
        </div>

        <div className="space-y-4 p-5">
          <div className="space-y-1">
            <label className="label">Username</label>
            <div className="flex items-center gap-2">
              <div className="flex-1 break-all rounded-lg bg-slate-50 px-3 py-2 font-mono text-sm text-slate-800 ring-1 ring-inset ring-slate-200">
                {info.username ?? '—'}
              </div>
              <button
                type="button"
                onClick={() => copy(info.username, 'user')}
                className="btn-ghost shrink-0"
              >
                {copied === 'user' ? 'Tersalin' : 'Salin'}
              </button>
            </div>
          </div>
          <div className="space-y-1">
            <label className="label">Password</label>
            <div className="flex items-center gap-2">
              <div className="flex-1 break-all rounded-lg bg-slate-50 px-3 py-2 font-mono text-sm text-slate-800 ring-1 ring-inset ring-slate-200">
                {info.generated_password ?? '—'}
              </div>
              <button
                type="button"
                onClick={() => copy(info.generated_password, 'pw')}
                className="btn-ghost shrink-0"
              >
                {copied === 'pw' ? 'Tersalin' : 'Salin'}
              </button>
            </div>
          </div>
          <div
            className={cn(
              'flex items-center gap-2 rounded-lg px-3 py-2 text-sm ring-1 ring-inset',
              info.email_sent
                ? 'bg-emerald-50 text-emerald-700 ring-emerald-600/20'
                : 'bg-amber-50 text-amber-700 ring-amber-600/20',
            )}
          >
            <IconMail className="h-4 w-4 shrink-0" />
            {info.email_sent
              ? `Email kredensial terkirim ke ${info.email}`
              : 'Email tidak terkirim (SMTP) — berikan password ini ke user secara manual.'}
          </div>
          <div className="flex justify-end">
            <button type="button" onClick={onClose} className="btn-primary">
              Selesai
            </button>
          </div>
        </div>
      </div>
    </div>,
    document.body,
  )
}
