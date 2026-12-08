"""Devbox — ngoding di VS Code sendiri, sumber daya dari server (ala Codespaces).

DUA PINTU MASUK ke container yang sama:
  1. VS Code di BROWSER lewat DOMAIN KAMPUS (utama): `code serve-web` berjalan di dalam
     container, backend mem-proxy-nya di <domain>/devbox-ide/<uid>/ dengan autentikasi
     ComputeHub. Tidak menyentuh relay Microsoft sama sekali -> kebal PMTU black hole
     jalur kampus->Azure (21 Sep 2026: 13/20 jabat tangan TLS ke relay menggantung).
  2. VS Code DESKTOP lewat Remote Tunnel (opsional): dinyalakan hanya bila user meminta,
     butuh otorisasi GitHub sekali, dan bergantung pada relay Microsoft.
Editor, terminal, debugger, dan extension berjalan DI SERVER: CPU/RAM/GPU + berkas
/persist milik kampus, laptop user hanya jadi layar.

ATURAN (semuanya tetap di tangan super admin, memakai kebijakan yang SUDAH ADA):
  - Plafon CPU/RAM/VRAM diambil dari `user_policy.effective()` (override per-user -> peran).
  - Devbox ber-GPU dihitung sebagai job berjalan: kena batas konkurensi + kuota GPU harian
    dan tercatat di tabel `jobs` (ikut masuk laporan bulanan).
  - Devbox CPU TIDAK memotong kuota GPU (selaras perlakuan job CPU).
  - Reaper mematikan devbox yang menganggur (GPU lebih ketat) & yang melewati umur maks.
  - Satu devbox per user; jumlah devbox menyala serempak dibatasi DEVBOX_MAX_RUNNING.

CATATAN DESAIN — container PERSISTEN (dibuat sekali, start/stop), bukan efemeral:
  1. Paket yang dipasang user (pip/apt --user) & extension VS Code tetap awet.
  2. Kredensial `code tunnel` disimpan TERENKRIPSI oleh CLI dengan kunci yang terikat
     identitas mesin; container efemeral selalu berganti hostname sehingga kredensial
     gagal didekripsi ("not logged in"). Container tetap + `--hostname` tetap = login
     cukup SEKALI per user.

Semua operasi HANYA menyentuh container bernama persis f"ch-devbox-{user_id}" (tak pernah
pola lebar, tak pernah `prune`) — sejalan aturan services/provision.py.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import math
import os
import re
import secrets
import shutil
import stat
import subprocess
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import func, select

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.logging import get_logger
from app.models.job import Job, JobDevice, JobSource, JobStatus
from app.models.monitoring import ResourceSample, SampleScope
from app.models.notification import Notification
from app.models.user import User
from app.services import gpu as gpu_svc
from app.services import devbox_keys
from app.services import provision
from app.services import quota as quota_svc
from app.services import reservations
from app.services import storage_guard
from app.services import user_policy as user_policy_svc
from app.services import workspace as workspace_svc

logger = get_logger(__name__)


def _docker_memory_mb(value: str) -> float | None:
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([a-zA-Z]+)\s*", value)
    if match is None:
        return None
    scales = {
        "b": 1, "kib": 1024, "mib": 1024**2, "gib": 1024**3, "tib": 1024**4,
        "kb": 1000, "mb": 1000**2, "gb": 1000**3, "tb": 1000**4,
    }
    scale = scales.get(match.group(2).lower())
    if scale is None:
        return None
    amount = float(match.group(1)) * scale / 1024**2
    return amount if math.isfinite(amount) else None


def _parse_container_metrics(row: dict) -> dict[str, float | None]:
    try:
        cpu = float(str(row.get("CPUPerc", "")).rstrip("%"))
        if not math.isfinite(cpu) or cpu < 0:
            cpu = None
    except ValueError:
        cpu = None
    used, _, total = str(row.get("MemUsage", "")).partition("/")
    return {
        "cpu_percent": cpu,
        "memory_used_mb": _docker_memory_mb(used),
        "memory_total_mb": _docker_memory_mb(total),
    }


async def _record_devbox_sample(box: Devbox, metrics: dict[str, float | None]) -> None:
    if box.job_id is None:
        return
    fields = (
        "cpu_percent", "memory_used_mb", "memory_total_mb", "gpu_util_percent",
        "gpu_mem_used_mb", "gpu_mem_total_mb", "gpu_temperature_c", "gpu_power_w",
    )
    async with AsyncSessionLocal() as session:
        job = await session.get(Job, box.job_id)
        if job is None or job.status != JobStatus.running or job.user_id != box.user_id:
            return
        session.add(ResourceSample(
            scope=SampleScope.job,
            job_id=job.id,
            gpu_index=box.gpu_index,
            unavailable_metrics=[name for name in fields if metrics.get(name) is None],
            **{name: metrics.get(name) if metrics.get(name) is not None else 0.0 for name in fields},
        ))
        for sample_field, peak_field in (
            ("cpu_percent", "peak_cpu_percent"),
            ("memory_used_mb", "peak_ram_mb"),
            ("gpu_mem_used_mb", "peak_vram_mb"),
        ):
            value = metrics.get(sample_field)
            if value is not None:
                previous = getattr(job, peak_field)
                setattr(job, peak_field, max(previous if previous is not None else 0.0, value))
        utilization = metrics.get("gpu_util_percent")
        if utilization is not None:
            count = job.gpu_util_sample_count or 0
            job.avg_gpu_util_percent = ((job.avg_gpu_util_percent or 0.0) * count + utilization) / (count + 1)
            job.gpu_util_sample_count = count + 1
        await session.commit()


CONTAINER_PREFIX = "ch-devbox-"
# Nama Job penanda devbox. Dipakai scheduler untuk MELEWATI job ini saat memulihkan
# job yatim: beda dgn job batch/kernel, container devbox sengaja tetap hidup melewati
# restart backend sehingga jobnya bukan yatim (direkonsiliasi _adopt_jobs di bawah).
DEVBOX_JOB_NAME = "Devbox VS Code"
_CLI_MOUNT = "/opt/vscode-cli"
# Folder data internal VS Code (server ~700MB + extension + kredensial). SENGAJA di
# luar /persist supaya tidak memakan kuota penyimpanan user & tak mengotori berkasnya.
_DATA_MOUNT = "/home/dev"
_HOME_MOUNT = _DATA_MOUNT  # kompatibilitas nama lama
_CLI_DATA = f"{_DATA_MOUNT}/cli"
_SERVER_DATA = f"{_DATA_MOUNT}/server"
_EXT_DIR = f"{_DATA_MOUNT}/extensions"
# Server VS Code untuk jalur BROWSER (serve-web) memakai data dir TERPISAH dari server
# tunnel: keduanya bisa hidup bersamaan dan state.vscdb (SQLite) tak boleh ditulis dua
# proses. Folder extension-nya di-symlink ke _EXT_DIR supaya extension tetap satu.
_WEB_SERVER_DATA = f"{_DATA_MOUNT}/server-web"
_WEB_LOG_NAME = "web.log"
_WEB_TOKEN_NAME = "web.token"
_WEB_GREP = "serve[-]web"
# --- Remote-SSH (VS Code Desktop lewat domain kampus) ---
# sshd berjalan NON-ROOT di dalam container, hanya mendengar di jaringan Docker; yang
# menjangkaunya cuma proxy backend. Semua berkasnya di HOME devbox (bukan /persist).
_SSH_DIR = f"{_DATA_MOUNT}/ssh"
# Cocokkan seluruh bentuk argumen sshd kami (`/usr/sbin/sshd -D -f <config> -E <log>`);
# `[/]` mencegah proses grep-nya sendiri ikut terhitung saat memindai /proc.
_SSH_GREP = "sshd .*-f [/]home/dev/ssh/sshd_config"
_SSH_LOG_NAME = "ssh.log"
# Nama user di dalam container (dipakai ssh config: `User dev`).
_SSH_USER = "dev"
# Cache isi /etc/passwd & /etc/group bawaan image compute.
_ETC_CACHE: dict[str, str] = {}
# Cookie token koneksi yang dipahami serve-web; proxy menyuntikkannya, browser tak pernah
# melihat nilainya.
_WEB_TOKEN_COOKIE = "vscode-tkn"
# HOME diarahkan ke ruang kerja user: dialog "Open Folder" VS Code langsung membuka
# foldernya, dan konfigurasi git/pip menyatu dengan kernel notebook (HOME-nya /persist).
# Folder yang SAMA di-mount dua kali: /persist (agar path absolut di notebook & saran
# asisten tetap berlaku) dan /CH-<nama> (nama ramah yang dilihat user di VS Code).
_USER_HOME = "/persist"
# Dinaikkan bila spesifikasi container berubah -> container lama dibuat ulang otomatis.
_SPEC_VERSION = "7"
_LOG_NAME = "tunnel.log"
# Penanda khas perintah SERVE (tak ada pada `code tunnel user login`).
_SERVE_MARKER = "--accept-server-license-terms"
# Pola pencarian proses. Kurung siku [-] membuat pola TIDAK cocok dengan teks
# skrip pengecek itu sendiri (cmdline `sh -c ...` juga terlihat di /proc). Kata
# `tunnel` wajib ikut: `code serve-web` memakai flag lisensi yang sama.
_SERVE_GREP = "tunnel --accept-server-license[-]terms"

# Kode device-login GitHub, mis. "use code B3DA-AE2F".
_DEVICE_CODE_RE = re.compile(r"use code\s+([A-Za-z0-9]{4}-[A-Za-z0-9]{4})")
_TUNNEL_URL_RE = re.compile(r"https://vscode\.dev/tunnel/[A-Za-z0-9._~-]+(?:/[A-Za-z0-9._~/-]*)?")
# Gagal menjangkau relay tunnel Microsoft. Jalur kampus ke sana PUTUS-NYAMBUNG (terukur
# 15 Sep 2026: sebagian permintaan timeout 20 dtk, sebagian balas normal), dan bila tak
# dikenali user hanya melihat tombol menggantung sampai batas waktu penuh.
_NET_ERROR_RE = re.compile(
    r"error listing current tunnels|error sending request for url|connection error|"
    r"failed to connect|dns error",
    re.I,
)

# `docker start` menolak karena ID jaringan yang tersimpan di container sudah basi
# (jaringan pernah dibuat ulang dengan nama sama). Bisa dipulihkan tanpa hapus container.
_NET_BASI_RE = re.compile(r"network\s+\S+\s+not found", re.I)

# Status devbox yang dilihat frontend.
STATE_STOPPED = "stopped"        # container ada/tidak, tapi tidak menyala
STATE_STARTING = "starting"      # container dinyalakan / server disiapkan
STATE_NEEDS_LOGIN = "needs_login"  # (mode tunnel-saja) menunggu kode di github.com/login/device
STATE_RUNNING = "running"        # siap dipakai (web lewat domain kampus, atau tunnel)
STATE_QUEUED = "queued"          # kapasitas devbox penuh, user menunggu giliran
STATE_ERROR = "error"

# Sub-status tunnel Microsoft (opsional) saat jalur web aktif.
TUNNEL_OFF = "off"
TUNNEL_STARTING = "starting"
TUNNEL_NEEDS_LOGIN = "needs_login"
TUNNEL_RUNNING = "running"
TUNNEL_ERROR = "error"

# Relay TCP murni (stdlib) di dalam devbox: 127.0.0.1:<port> -> gateway default container
# (= host, tempat app ComputeHub mendengar). argv: <marker> <port_lokal> <port_backend>.
_OLLAMA_RELAY_MARKER = "ch-ollama-relay"
# Pola [-] mencegah skrip pemeriksa /proc mencocokkan baris perintahnya sendiri.
_OLLAMA_RELAY_GREP = "ch-ollama[-]relay"
_OLLAMA_RELAY_CODE = """
import asyncio, socket, struct, sys

def _gw():
    with open('/proc/net/route') as f:
        for line in f.readlines()[1:]:
            p = line.split()
            if p[1] == '00000000':
                return socket.inet_ntoa(struct.pack('<L', int(p[2], 16)))
    raise SystemExit('tanpa default route')

HOST, LPORT, BPORT = _gw(), int(sys.argv[2]), int(sys.argv[3])

async def _pipe(r, w):
    try:
        while True:
            d = await r.read(65536)
            if not d:
                break
            w.write(d)
            await w.drain()
    except Exception:
        pass
    finally:
        try:
            w.close()
        except Exception:
            pass

async def _handle(cr, cw):
    try:
        ur, uw = await asyncio.open_connection(HOST, BPORT)
    except Exception:
        cw.close()
        return
    await asyncio.gather(_pipe(cr, uw), _pipe(ur, cw))

async def _main():
    srv = await asyncio.start_server(_handle, '127.0.0.1', LPORT)
    async with srv:
        await srv.serve_forever()

asyncio.run(_main())
"""


def web_enabled() -> bool:
    return bool(settings.DEVBOX_WEB_ENABLED)


def web_base_path(user_id: int) -> str:
    """Prefix path publik IDE user, selalu berakhir '/' (mis. /devbox-ide/19/)."""
    prefix = "/" + (settings.DEVBOX_WEB_PATH or "/devbox-ide").strip("/")
    return f"{prefix}/{int(user_id)}/"


def ssh_enabled() -> bool:
    return bool(settings.DEVBOX_SSH_ENABLED)


def ssh_host_alias(user_id: int) -> str:
    """Nama Host di ~/.ssh/config user (mis. computehub-19)."""
    prefix = (settings.DEVBOX_TUNNEL_PREFIX or "computehub").strip().lower()
    return f"{prefix}-{int(user_id)}"


class DevboxError(RuntimeError):
    """Kegagalan yang layak ditampilkan ke user (router -> 409/503)."""


class QuotaExhausted(DevboxError):
    """Jatah GPU harian habis: devbox TIDAK dinyalakan sampai kuota kembali besok."""


def container_name(user_id: int) -> str:
    return f"{CONTAINER_PREFIX}{int(user_id)}"


def tunnel_name(user_id: int) -> str:
    prefix = (settings.DEVBOX_TUNNEL_PREFIX or "computehub").strip().lower()
    return f"{prefix}-{int(user_id)}"


def home_dir(user_id: int) -> Path:
    return settings.devbox_home_root / str(int(user_id))


# Bundel program server VS Code di HOME devbox: paling boros (versi lama menumpuk, 1-4 GB
# per user) dan disiapkan ulang otomatis saat devbox menyala lagi. HANYA ini yang dibuang
# dari HOME yang lama tak dipakai. Login GitHub (cli/token.json), identitas tunnel, kunci
# sesi GitHub VS Code browser (cli/serve-web-key-half), kunci SSH, dan pengaturan tetap
# disimpan selama akun pemiliknya ada & aktif.
_HOME_BUNDLES = ("cli/serve-web", "cli/servers", ".vscode/cli/serve-web", ".vscode/cli/servers")


def _home_last_used(user_id: int, home: Path) -> float:
    """Kapan HOME devbox terakhir dipakai (epoch detik).

    mtime folder HOME saja menipu: ia hanya berubah bila isi langsungnya bertambah atau
    berkurang, bukan saat log/kredensial di dalamnya ditulis. 19 Nov 2026 HOME 11 user yang
    masih aktif terhapus karena itu. Jejak audit ditulis setiap devbox menyala/mati.
    """
    terakhir = 0.0
    for p in (home, home / _LOG_NAME, home / _WEB_LOG_NAME, home / _SSH_LOG_NAME,
              _audit_path(user_id)):
        try:
            terakhir = max(terakhir, p.stat().st_mtime)
        except OSError:
            continue
    return terakhir


def _prune_home(home: Path) -> bool:
    """Buang bundel server VS Code dari HOME devbox. True bila ada yang dihapus."""
    dihapus = False
    for rel in _HOME_BUNDLES:
        p = home / rel
        if p.is_symlink() or p.is_file():
            p.unlink(missing_ok=True)
            dihapus = True
        elif p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
            dihapus = True
    return dihapus


def _epoch(value: dt.datetime | None) -> float | None:
    """Waktu DB -> epoch detik (naif dianggap UTC)."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=dt.timezone.utc)
    return value.timestamp()


def _jam_lokal(epoch: float) -> str:
    """Epoch -> 'dd/mm HH.MM <zona>' di zona laporan (untuk teks notifikasi)."""
    try:
        from zoneinfo import ZoneInfo

        tz = ZoneInfo(settings.REPORT_TIMEZONE or "UTC")
    except Exception:  # noqa: BLE001
        tz = dt.timezone.utc
    t = dt.datetime.fromtimestamp(epoch, tz)
    return f"{t:%d/%m %H.%M} {t.tzname() or ''}".strip()


def _hold_fields(until: float | None, now: float | None = None) -> dict:
    """Bidang izin admin 'jalan terus' untuk status devbox (kosong bila tak berlaku)."""
    now = time.time() if now is None else now
    if until is None or until <= now:
        return {"hold_until": None, "hold_remaining_seconds": None}
    return {
        "hold_until": dt.datetime.fromtimestamp(until, dt.timezone.utc).isoformat(),
        "hold_remaining_seconds": until - now,
    }


def _baru_terlihat(seen: dt.datetime | None, window: int, now: dt.datetime | None = None) -> bool:
    """Heartbeat terakhir (User.last_seen_at) masih dalam `window` detik?"""
    if seen is None or window <= 0:
        return False
    if seen.tzinfo is None:
        seen = seen.replace(tzinfo=dt.timezone.utc)
    now = now or dt.datetime.now(dt.timezone.utc)
    return (now - seen).total_seconds() <= window


def _connected_clients(lines: Iterable[str]) -> int | None:
    connections: set[str] = set()
    observed = False
    for line in lines:
        match = re.search(r"\[([^\[\]]+)\]\[ManagementConnection\] (.+)", line)
        if match is None:
            continue
        connection_id, message = match.groups()
        if message.startswith(("New connection established.", "The client has reconnected.")):
            connections.add(connection_id)
            observed = True
        elif message.startswith("The client has disconnected") or message.endswith(
            "so the connection will be disposed."
        ):
            connections.discard(connection_id)
            observed = True
    return len(connections) if observed else None


def _read_client_connection(user_id: int, started_at: float) -> bool | None:
    """Ada klien VS Code yang tersambung? Digabung dari server tunnel DAN server web.

    Tiap server (proses berbeda) menulis remoteagent.log di folder data-nya sendiri;
    per server hanya folder log TERBARU yang dibaca (= proses yang sedang hidup), lalu
    jumlah koneksinya dijumlahkan. Log yang lebih tua dari start container diabaikan.
    None = tak satu pun log bisa dibaca / belum ada kejadian koneksi.
    """
    total = 0
    observed = False
    for sub in ("server", "server-web"):
        logs = home_dir(user_id) / sub / "data" / "logs"
        try:
            candidates = sorted(logs.glob("*/remoteagent.log"), key=lambda path: path.parent.name)
            if not candidates or candidates[-1].stat().st_mtime < started_at:
                continue
            current = candidates[-1]
            rotated: list[tuple[int, Path]] = []
            for path in current.parent.iterdir():
                match = re.fullmatch(r"remoteagent(?:\.(\d+))?\.log(?:\.(\d+))?", path.name)
                if match is not None:
                    rotated.append((int(match.group(1) or match.group(2) or 0), path))

            def lines(rotated=rotated) -> Iterable[str]:
                for _, path in sorted(rotated, reverse=True):
                    with path.open(encoding="utf-8", errors="replace") as source:
                        yield from source

            count = _connected_clients(lines())
            if count is not None:
                observed = True
                total += count
        except OSError as exc:
            logger.warning("Status koneksi VS Code user #%s tidak terbaca: %s", user_id, exc)
    return (total > 0) if observed else None


# Jumlah sesi Remote-SSH yang sedang terbuka per user. Proxy WebSocket backend adalah
# SATU-SATUNYA pintu ke sshd devbox, jadi hitungan ini persis = koneksi VS Code Desktop
# yang hidup (log remoteagent tidak dipakai: jalur SSH menulisnya di tempat berbeda).
_SSH_SESSIONS: dict[int, int] = {}


def ssh_session_open(user_id: int) -> None:
    _SSH_SESSIONS[user_id] = _SSH_SESSIONS.get(user_id, 0) + 1


def ssh_session_close(user_id: int) -> None:
    sisa = _SSH_SESSIONS.get(user_id, 0) - 1
    if sisa > 0:
        _SSH_SESSIONS[user_id] = sisa
    else:
        _SSH_SESSIONS.pop(user_id, None)


def ssh_sessions(user_id: int) -> int:
    return _SSH_SESSIONS.get(user_id, 0)


def _audit_path(user_id: int) -> Path:
    """Jejak audit devbox per-user. Dinamai session.log agar ikut terangkut backup
    (backup.sh memungut semua job.log/session.log di bawah _jobs)."""
    return settings.jobs_path / "_devbox" / str(int(user_id)) / "session.log"


def _audit(user_id: int, baris: str) -> None:
    """Catat satu kejadian daur hidup devbox. Best-effort: gagal tulis != gagal devbox.

    Satu berkas per USER (bukan per job) supaya riwayatnya menyambung: job devbox
    lama yang dihapus dari DB tidak ikut menghapus jejaknya. Tiap baris memuat cap
    waktu; batas sesi ditandai baris SESI MULAI / SESI SELESAI ber-job_id.
    Kode perangkat GitHub SENGAJA tidak pernah dicatat.
    """
    try:
        p = _audit_path(user_id)
        p.parent.mkdir(parents=True, exist_ok=True)
        stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(p, "a", encoding="utf-8") as f:
            f.write(f"[{stamp}] {baris}\n")
    except Exception:  # noqa: BLE001
        pass


def folder_label(nama: str | None, username: str | None, user_id: int) -> str:
    """Nama folder ramah yang dilihat user di VS Code, mis. CH-muhammadrizalharis.

    Hanya huruf & angka yang dipertahankan sehingga hasilnya selalu aman dipakai
    sebagai path (tak mungkin mengandung spasi, '/', atau '..').
    """
    for sumber in (nama, username):
        bersih = re.sub(r"[^a-z0-9]", "", (sumber or "").lower())
        if bersih:
            return f"CH-{bersih[:40]}"
    return f"CH-user{int(user_id)}"


async def _folder_for(user_id: int) -> str:
    async with AsyncSessionLocal() as db:
        user = await db.get(User, int(user_id))
        return folder_label(
            getattr(user, "name", None), getattr(user, "username", None), user_id
        )


def _docker_argv(*args: str) -> list[str]:
    return [*settings.DOCKER_CMD.split(), *args]


def _network_argv() -> list[str]:
    """Pasang devbox di jaringan ber-MTU rendah bersama (lihat `provision.ensure_network`).

    Mengembalikan [] bila jaringan itu tidak siap: devbox tetap jalan di bridge bawaan,
    alih-alih `docker create` gagal total dengan "network not found".
    """
    return provision.network_argv()


def _donor_server_dirs() -> list[Path]:
    """Folder `cli/servers` milik devbox lain + server VS Code milik akun host."""
    kandidat: list[Path] = []
    try:
        for home in settings.devbox_home_root.iterdir():
            if home.is_dir():
                kandidat.append(home / "cli" / "servers")
    except OSError:
        pass
    kandidat.append(Path.home() / ".vscode-server" / "cli" / "servers")
    return kandidat


def _sapu_pid_server_basi(home: Path) -> int:
    """Hapus pid.txt server tunnel yang menunjuk proses yang sudah tidak ada.

    Kenapa: `code tunnel` menyimpan cli/servers/<Stable-commit>/pid.txt. Saat container
    dibuat ulang, PID itu tak lagi valid; CLI tetap mengira server hidup dan mengarahkan
    klien VS Code ke proses hantu -> "Failed to connect ... Connection closed" tanpa
    petunjuk. Dipanggil SEBELUM tunnel dijalankan, saat belum ada server yang hidup,
    sehingga semua pid.txt lama pasti basi dan aman dihapus. Return jumlah yang dibuang.
    """
    dibuang = 0
    servers = home / "cli" / "servers"
    if not servers.is_dir():
        return 0
    for d in servers.iterdir():
        if not d.is_dir() or d.name.startswith("."):
            continue
        for nama in ("pid.txt", "log.txt"):
            p = d / nama
            if p.is_file():
                try:
                    p.unlink()
                    dibuang += 1
                except OSError:
                    pass
    return dibuang


def _seed_server_bundle(user_id: int, home: Path) -> str:
    """Sediakan server VS Code (tunnel, VS Code Desktop) terbaru dari devbox lain.

    Saat klien menempel, VS Code menarik paket servernya ke dalam devbox — lewat jalur
    kampus yang sama yang sedang tersendat, jadi inilah penyebab "lama tersambung" yang
    paling terasa. Dipakai HARDLINK (donor & tujuan satu filesystem): 700 MB tersedia
    nyaris tanpa memakan disk. Aman dibagi karena pembaruan versi selalu membuat folder
    Stable-<commit> BARU, tak pernah menimpa berkas lama di tempat. Hanya subfolder
    `server/` yang disalin; log.txt & pid.txt milik container lain sengaja ditinggal
    (pid asing membuat devbox baru mengira servernya sudah jalan).
    Best-effort: gagal = devbox tetap jalan, hanya kembali mengunduh seperti biasa.
    """
    return _seed_newest(
        user_id, home / "cli" / "servers", _donor_server_dirs(), server=True,
    )


def _seed_web_bundle(user_id: int, home: Path) -> str:
    """Sediakan bundel `serve-web` (VS Code di browser, ~750 MB) terbaru dari devbox lain.

    Tanpa ini tiap user mengunduh sendiri setiap rilis VS Code baru dari Microsoft
    (±2 menit, halaman "...is downloading, please wait a moment"), padahal versi yang
    sama sering sudah ada di devbox lain.
    """
    try:
        homes = [h for h in settings.devbox_home_root.iterdir() if h.is_dir()]
    except OSError:
        homes = []
    return _seed_newest(
        user_id, home / "cli" / "serve-web", [h / "cli" / "serve-web" for h in homes],
        server=False,
    )


# Nama folder cache CLI VS Code yang UTUH. Folder lain di sana adalah unduhan yang sedang
# berjalan/gagal (<nama>.staging-<uuid>) atau semaian setengah jadi (.<nama>.partial).
_WEB_BUNDLE_RE = re.compile(r"[0-9a-f]{40}")
_SERVER_BUNDLE_RE = re.compile(r"Stable-[0-9a-f]{40}")


def _complete_bundles(induk: Path, server: bool) -> list[Path]:
    """Bundel utuh di satu folder cache (`cli/servers` atau `cli/serve-web`)."""
    pola = _SERVER_BUNDLE_RE if server else _WEB_BUNDLE_RE
    hasil: list[Path] = []
    try:
        for paket in induk.iterdir():
            isi = paket / "server" if server else paket
            if (
                pola.fullmatch(paket.name)
                and (isi / "bin").is_dir()
                and (isi / "product.json").is_file()
            ):
                hasil.append(paket)
    except OSError:
        pass
    return hasil


def _bundle_order(paket: Path, server: bool) -> tuple[str, float]:
    """Kunci urut "lebih baru": tanggal build di product.json, lalu mtime folder.

    mtime saja menipu: folder hasil unduhan bertanggal saat diunduh, bukan saat dirilis.
    """
    tanggal = ""
    try:
        data = json.loads(
            ((paket / "server") if server else paket).joinpath("product.json")
            .read_text(encoding="utf-8")
        )
        if isinstance(data, dict):
            tanggal = str(data.get("date") or "")
    except (OSError, ValueError):
        pass
    try:
        mtime = paket.stat().st_mtime
    except OSError:
        mtime = 0.0
    return tanggal, mtime


def _lru_front(lru: Path, nama: str) -> None:
    """Taruh `nama` paling depan di lru.json milik CLI VS Code (atomik, best-effort).

    serve-web memakai entri terdepan saat cek versi ke Microsoft gagal, dan pemangkasan
    otomatis CLI (menyimpan 5 versi) jadi ikut mengurus bundel hasil semai.
    """
    try:
        daftar = json.loads(lru.read_text(encoding="utf-8")) if lru.exists() else []
    except (OSError, ValueError):
        daftar = []
    if not isinstance(daftar, list):
        daftar = []
    daftar = [nama] + [x for x in daftar if isinstance(x, str) and x != nama]
    sementara = lru.with_name(f".{lru.name}.{os.getpid()}.tmp")
    try:
        sementara.write_text(json.dumps(daftar, separators=(",", ":")), encoding="utf-8")
        os.replace(sementara, lru)
    except OSError:
        sementara.unlink(missing_ok=True)


def _fs_id(p: Path) -> int | None:
    try:
        return p.stat().st_dev
    except OSError:
        return None


def _seed_newest(user_id: int, tujuan: Path, donor_dirs: list[Path], server: bool) -> str:
    """Hardlink bundel VS Code TERBARU dari donor ke `tujuan` bila user belum punya versi
    setara atau lebih baru. Return nama bundel yang disemai ("" bila tidak ada)."""
    jenis = "server VS Code" if server else "bundel serve-web"
    dev = _fs_id(tujuan.parent)
    if dev is None:
        return ""
    terbaru: tuple[tuple[str, float], Path] | None = None
    for induk in donor_dirs:
        # Hardlink tak bisa lintas filesystem (mis. ~/.vscode-server milik akun host).
        if induk == tujuan or _fs_id(induk) != dev:
            continue
        for paket in _complete_bundles(induk, server):
            kunci = _bundle_order(paket, server)
            if terbaru is None or kunci > terbaru[0]:
                terbaru = (kunci, paket)
    if terbaru is None:
        return ""
    kunci, sumber = terbaru
    punya = _complete_bundles(tujuan, server)
    if any(p.name == sumber.name for p in punya) or any(
        _bundle_order(p, server) >= kunci for p in punya
    ):
        return ""

    sementara = tujuan / f".{sumber.name}.partial"
    try:
        tujuan.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(sementara, ignore_errors=True)
        if server:
            shutil.copytree(
                sumber / "server", sementara / "server", copy_function=os.link, symlinks=True,
            )
        else:
            shutil.copytree(sumber, sementara, copy_function=os.link, symlinks=True)
        sementara.rename(tujuan / sumber.name)
    except (OSError, shutil.Error) as exc:
        shutil.rmtree(sementara, ignore_errors=True)
        logger.warning("Devbox #%d gagal menyemai %s: %s", user_id, jenis, exc)
        return ""
    _lru_front(tujuan / "lru.json", sumber.name)
    logger.info("Devbox #%d memakai %s siap pakai (%s).", user_id, jenis, sumber.name)
    return sumber.name


_SKILL_MAX_FILES = 64
_SKILL_MAX_BYTES = 2 * 1024 * 1024
_SKILL_SKIP = {"__pycache__", ".git", ".DS_Store"}


def _skill_files(src: Path) -> list[tuple[str, bytes, int]]:
    """(path relatif, isi, mode) berkas biasa di satu folder skill; symlink & cache dilewati."""
    out: list[tuple[str, bytes, int]] = []
    for akar, dirs, files in os.walk(src, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in _SKILL_SKIP and not d.startswith("."))
        for nama in sorted(files):
            if nama in _SKILL_SKIP or nama.startswith(".") or nama.endswith(".pyc"):
                continue
            p = Path(akar) / nama
            st = p.lstat()
            if not stat.S_ISREG(st.st_mode) or st.st_size > _SKILL_MAX_BYTES:
                continue
            out.append((p.relative_to(src).as_posix(), p.read_bytes(), st.st_mode))
            if len(out) > _SKILL_MAX_FILES:
                raise OSError(f"skill {src.name} berisi terlalu banyak berkas")
    return out


def _real_dir(parent_fd: int, nama: str) -> int:
    """Buka (buat bila perlu) subfolder tanpa pernah mengikuti symlink; balikan fd-nya."""
    try:
        os.mkdir(nama, 0o755, dir_fd=parent_fd)
    except FileExistsError:
        pass
    return os.open(nama, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)


def _write_if_changed(dir_fd: int, nama: str, data: bytes, mode: int) -> bool:
    # Symlink / folder milik user di nama yang sama -> ELOOP/EISDIR dilempar ke pemanggil,
    # sehingga tidak pernah disentuh.
    try:
        fd = os.open(nama, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=dir_fd)
    except FileNotFoundError:
        fd = -1
    if fd >= 0:
        with os.fdopen(fd, "rb") as f:
            if f.read(len(data) + 1) == data:
                return False
    tmp = f".{nama}.{secrets.token_hex(4)}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=dir_fd)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, 0o755 if mode & 0o111 else 0o644, dir_fd=dir_fd)
        os.replace(tmp, nama, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
    except BaseException:
        try:
            os.unlink(tmp, dir_fd=dir_fd)
        except OSError:
            pass
        raise
    return True


def _seed_copilot_skills(user_id: int, persist: Path) -> list[str]:
    """Salin Agent Skill Copilot ke ~/.copilot/skills/<nama>/ (HOME devbox = ruang kerja).

    Hanya berkas milik skill yang ditulis, dan hanya bila isinya berbeda; berkas lain di
    folder itu (milik user) tidak disentuh. Ruang kerja dikendalikan user, jadi seluruh
    path dibuka relatif fd dengan O_NOFOLLOW: symlink yang ditanam user tidak diikuti.
    Best-effort: kegagalan hanya dicatat, devbox tetap jalan. Balikan: skill yang diperbarui.
    """
    sumber = (settings.DEVBOX_COPILOT_SKILLS_DIR or "").strip()
    if not sumber:
        return []
    akar = Path(sumber).expanduser()
    try:
        skills = sorted(
            d for d in akar.iterdir()
            if d.is_dir() and not d.is_symlink() and (d / "SKILL.md").is_file()
            and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", d.name)
        )
    except OSError as exc:
        logger.warning("Folder Agent Skill devbox tidak terbaca: %s", exc)
        return []
    diperbarui: list[str] = []
    for skill in skills:
        fds: list[int] = []
        try:
            berkas = _skill_files(skill)
            fds.append(os.open(persist, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW))
            for nama in (".copilot", "skills", skill.name):
                fds.append(_real_dir(fds[-1], nama))
            berubah = False
            for rel, data, mode in berkas:
                *subs, nama = rel.split("/")
                dir_fd = fds[-1]
                sub_fds: list[int] = []
                try:
                    for s in subs:
                        dir_fd = _real_dir(dir_fd, s)
                        sub_fds.append(dir_fd)
                    berubah |= _write_if_changed(dir_fd, nama, data, mode)
                finally:
                    for fd in sub_fds:
                        os.close(fd)
            if berubah:
                diperbarui.append(skill.name)
        except OSError as exc:
            logger.warning("Devbox #%d gagal menyemai skill %s: %s", user_id, skill.name, exc)
        finally:
            for fd in reversed(fds):
                os.close(fd)
    if diperbarui:
        logger.info("Devbox #%d: Agent Skill diperbarui: %s", user_id, ", ".join(diperbarui))
    return diperbarui


def _ensure_web_token(home: Path) -> str:
    """Token koneksi serve-web per devbox (acak, 0600). Dibaca ulang bila sudah ada
    supaya backend yang restart tetap bisa mem-proxy container yang masih hidup."""
    path = home / _WEB_TOKEN_NAME
    try:
        token = path.read_text(encoding="utf-8").strip()
        if re.fullmatch(r"[A-Za-z0-9_-]{32,}", token):
            return token
    except OSError:
        pass
    token = secrets.token_urlsafe(32)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(token, encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)
    return token


def _image_etc(nama: str) -> str:
    """Baca /etc/<nama> dari image compute (di-cache): dasar untuk passwd/group devbox."""
    isi = _ETC_CACHE.get(nama)
    if isi is not None:
        return isi
    try:
        hasil = subprocess.run(  # noqa: S603 - argumen tetap, tanpa shell
            _docker_argv(
                "run", "--rm", "--network", "none", "--entrypoint", "cat",
                settings.DOCKER_USER_IMAGE, f"/etc/{nama}",
            ),
            capture_output=True, text=True, timeout=60,
        )
        isi = hasil.stdout if hasil.returncode == 0 else ""
    except Exception as exc:  # noqa: BLE001
        logger.warning("Gagal membaca /etc/%s dari image: %s", nama, exc)
        isi = ""
    if not isi.strip():
        # Cadangan minimal supaya sshd tetap punya entri root & nobody.
        isi = (
            "root:x:0:0:root:/root:/bin/bash\n"
            "nobody:x:65534:65534:nobody:/nonexistent:/usr/sbin/nologin\n"
            if nama == "passwd"
            else "root:x:0:\nnogroup:x:65534:\n"
        )
    _ETC_CACHE[nama] = isi
    return isi


def _prepare_nss(home: Path, uid: int, gid: int, kerja: str) -> None:
    """Buat /etc/passwd & /etc/group versi devbox yang memuat user container.

    Container berjalan sebagai uid pemilik platform yang TIDAK ada di image, sehingga
    sshd menolak login ("Invalid user"). Berkas ini di-mount read-only saat container
    dibuat; isinya = bawaan image + satu baris untuk user devbox.
    """
    d = home / "ssh"
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)

    def _bersihkan(isi: str, nilai: int) -> list[str]:
        """Buang baris yang memakai nama devbox atau id yang sama -> tanpa duplikat."""
        keep: list[str] = []
        for baris in isi.splitlines():
            bagian = baris.split(":")
            if not bagian or bagian[0] == _SSH_USER:
                continue
            try:
                if int(bagian[2]) == nilai:
                    continue
            except (IndexError, ValueError):
                pass
            keep.append(baris)
        return keep

    passwd = _bersihkan(_image_etc("passwd"), uid)
    passwd.append(f"{_SSH_USER}:x:{uid}:{gid}:ComputeHub devbox:{kerja}:/bin/bash")
    berkas = d / "passwd"
    berkas.write_text("\n".join(passwd) + "\n", encoding="utf-8")
    os.chmod(berkas, 0o644)  # /etc/passwd wajib terbaca semua proses di container

    group = _bersihkan(_image_etc("group"), gid)
    group.append(f"{_SSH_USER}:x:{gid}:")
    berkas = d / "group"
    berkas.write_text("\n".join(group) + "\n", encoding="utf-8")
    os.chmod(berkas, 0o644)


def _prepare_ssh(user_id: int, home: Path, uid: int, gid: int, folder: str) -> None:
    """Siapkan sshd NON-ROOT di HOME devbox: host key, authorized_keys, sshd_config.

    sshd berjalan sebagai user container (uid host user platform), jadi konfigurasinya
    harus menolak apa pun yang menuntut hak root: tanpa PAM, tanpa chroot privilege
    separation (UsePrivilegeSeparation sudah tak ada di OpenSSH 8+), PidFile & host key
    di HOME. Hanya kunci publik ComputeHub yang diterima; password dimatikan total.
    """
    d = home / "ssh"
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)

    publik = devbox_keys.ensure(user_id)
    auth = d / "authorized_keys"
    auth.write_text(publik.strip() + "\n", encoding="utf-8")
    os.chmod(auth, 0o600)

    host_key = d / "ssh_host_ed25519_key"
    if not host_key.is_file():
        kunci = Ed25519PrivateKey.generate()
        host_key.write_bytes(
            kunci.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.OpenSSH,
                encryption_algorithm=serialization.NoEncryption(),
            )
        )
        os.chmod(host_key, 0o600)
        (d / "ssh_host_ed25519_key.pub").write_bytes(
            kunci.public_key().public_bytes(
                encoding=serialization.Encoding.OpenSSH,
                format=serialization.PublicFormat.OpenSSH,
            )
            + b" computehub-devbox\n"
        )

    kerja = f"/{folder}" if folder else _USER_HOME
    (d / "sshd_config").write_text(
        "\n".join(
            [
                f"Port {int(settings.DEVBOX_SSH_PORT)}",
                "ListenAddress 0.0.0.0",
                f"HostKey {_SSH_DIR}/ssh_host_ed25519_key",
                f"AuthorizedKeysFile {_SSH_DIR}/authorized_keys",
                f"PidFile {_SSH_DIR}/sshd.pid",
                "PasswordAuthentication no",
                "KbdInteractiveAuthentication no",
                "ChallengeResponseAuthentication no",
                "PermitRootLogin no",
                "UsePAM no",
                "PrintMotd no",
                "X11Forwarding no",
                "AllowAgentForwarding no",
                "AllowTcpForwarding yes",  # Remote-SSH memakai port forward utk fitur VS Code
                "PermitTunnel no",
                "ClientAliveInterval 30",
                "ClientAliveCountMax 4",
                "LoginGraceTime 30",
                "MaxAuthTries 3",
                "MaxStartups 10:30:20",
                # Pakai lokasi baku ~/.vscode-server (paling teruji). Sengaja TIDAK
                # menyetel VSCODE_AGENT_FOLDER: Remote-SSH tidak selalu menghormatinya,
                # dan nilai tak baku membuat server gagal ditemukan/terpasang.
                f"SetEnv HOME={kerja}",
                "AcceptEnv LANG LC_*",
                "Subsystem sftp internal-sftp",  # internal: tak butuh biner sftp-server
                "",
            ]
        ),
        encoding="utf-8",
    )
    os.chmod(d / "sshd_config", 0o600)


async def _run(argv: list[str], timeout: float | None = None) -> tuple[int, str]:
    """Jalankan perintah TANPA shell. Return (rc, output gabungan). Tidak melempar."""
    limit = timeout if timeout is not None else settings.DOCKER_CMD_TIMEOUT_SECONDS
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
    except Exception as exc:  # noqa: BLE001
        return 127, str(exc)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=limit)
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        return 124, "Timeout menjalankan docker."
    return (proc.returncode or 0), (out or b"").decode("utf-8", "replace")


@dataclass
class Devbox:
    """Satu devbox milik user (in-memory; container-nya yang durable)."""

    user_id: int
    gpu_index: int | None = None
    cpu_threads: int = 0
    cap_ram_mb: float = 0.0
    # Plafon VRAM kebijakan (0 = tanpa batas) vs anggaran yang dipesan di registry GPU.
    cap_vram_mb: float = 0.0
    budget_vram_mb: float = 0.0
    state: str = STATE_STOPPED
    folder: str = ""
    device_code: str = ""
    verification_url: str = "https://github.com/login/device"
    tunnel_url: str = ""
    message: str = ""
    # Jalur web (domain kampus): token koneksi serve-web + IP container yang di-proxy.
    web_token: str = ""
    web_ip: str = ""
    web_ready: bool = False
    # Remote-SSH (VS Code Desktop lewat domain kampus).
    ssh_ready: bool = False
    # Sub-status tunnel Microsoft (opsional) saat jalur web aktif.
    tunnel_state: str = TUNNEL_OFF
    tunnel_message: str = ""
    job_id: int | None = None
    created_at: float = field(default_factory=time.time)
    last_active: float = field(default_factory=time.time)
    # Detik saat GPU BENAR-BENAR dipakai (ada proses CUDA), bukan lama devbox menyala.
    # Mengetik/membaca kode tidak menambah angka ini sehingga tidak memotong kuota.
    gpu_seconds: float = 0.0
    warned: bool = False
    client_connected: bool | None = None
    _disconnected_at: float | None = None
    # VS Code terputus tetapi pemilik masih membuka ComputeHub -> hitung mundur ditahan.
    _disconnect_held: bool = False
    # Izin admin "jalan terus" (epoch; None = tidak ada). Disegarkan reaper dari DB.
    hold_until: float | None = None
    _hold_warned: bool = False
    # Izin baru saja berakhir -> pesan penghentian umur maks menyebut izinnya.
    _hold_ended: bool = False
    _log_mtime: float = 0.0
    _task: asyncio.Task | None = None

    @property
    def container(self) -> str:
        return container_name(self.user_id)

    @property
    def log_path(self) -> Path:
        return home_dir(self.user_id) / _LOG_NAME

    @property
    def web_log_path(self) -> Path:
        return home_dir(self.user_id) / _WEB_LOG_NAME

    @property
    def web_url(self) -> str:
        """Path publik IDE (relatif domain) — hanya bila jalur web siap."""
        if web_enabled() and self.state == STATE_RUNNING and self.web_ready:
            return web_base_path(self.user_id)
        return ""

    def held(self, now: float | None = None) -> bool:
        """Izin admin 'jalan terus' sedang berlaku?"""
        return self.hold_until is not None and self.hold_until > (
            time.time() if now is None else now
        )

    @property
    def idle_timeout(self) -> int:
        if self.gpu_index is not None:
            return int(settings.DEVBOX_GPU_IDLE_TIMEOUT_SECONDS)
        return int(settings.DEVBOX_IDLE_TIMEOUT_SECONDS)

    def info(self) -> dict:
        idle = max(0.0, time.time() - self.last_active)
        timeout = self.idle_timeout
        return {
            "user_id": self.user_id,
            "state": self.state,
            "container": self.container,
            "tunnel_name": tunnel_name(self.user_id),
            "tunnel_url": self.tunnel_url,
            "web_enabled": web_enabled(),
            "web_url": self.web_url,
            "ssh_enabled": ssh_enabled(),
            "ssh_ready": self.ssh_ready,
            "ssh_host": ssh_host_alias(self.user_id),
            "tunnel_state": self.tunnel_state if web_enabled() else (
                TUNNEL_RUNNING if self.state == STATE_RUNNING and self.tunnel_url
                else TUNNEL_NEEDS_LOGIN if self.state == STATE_NEEDS_LOGIN
                else TUNNEL_STARTING if self.state == STATE_STARTING
                else TUNNEL_OFF
            ),
            "tunnel_message": self.tunnel_message,
            "folder": self.folder,
            "device_code": self.device_code,
            "verification_url": self.verification_url if self.device_code else "",
            "message": self.message,
            "device": "gpu" if self.gpu_index is not None else "cpu",
            "gpu_index": self.gpu_index,
            "cpu_threads": self.cpu_threads,
            "ram_mb": self.cap_ram_mb,
            "vram_mb": self.budget_vram_mb,
            "job_id": self.job_id,
            "gpu_seconds_used": round(self.gpu_seconds, 1),
            "uptime_seconds": max(0.0, time.time() - self.created_at),
            "idle_seconds": idle,
            "idle_timeout_seconds": timeout,
            "client_connected": self.client_connected,
            "disconnect_timeout_seconds": int(settings.DEVBOX_DISCONNECT_TIMEOUT_SECONDS),
            "disconnect_remaining_seconds": (
                max(0.0, settings.DEVBOX_DISCONNECT_TIMEOUT_SECONDS - (time.time() - self._disconnected_at))
                if self._disconnected_at is not None else None
            ),
            "disconnect_held_online": self._disconnect_held,
            "max_lifetime_seconds": int(settings.DEVBOX_MAX_LIFETIME_SECONDS),
            **_hold_fields(self.hold_until),
        }


@dataclass
class _Ticket:
    """Antrian giliran devbox saat kapasitas penuh (FIFO, mirip sesi interaktif)."""

    user_id: int
    want_gpu: bool | None
    created_at: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)
    granted_at: float | None = None


async def _kirim_notifikasi(user_id: int, tipe: str, judul: str, isi: str) -> None:
    """Notifikasi in-app (ikon lonceng). Best-effort — tak pernah melempar."""
    try:
        async with AsyncSessionLocal() as db:
            db.add(
                Notification(
                    user_id=int(user_id),
                    type=tipe,
                    title=judul[:200],
                    body=isi[:400],
                    link="/devbox",
                )
            )
            await db.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Gagal membuat notifikasi devbox user #%s: %s", user_id, exc)


async def _check_limits(user_id: int, want_gpu: bool) -> tuple[int, float, float, bool]:
    """Tegakkan kebijakan super admin. Return (cpu, ram_mb, vram_mb, is_super).

    Devbox GPU diperlakukan seperti sesi interaktif (kena konkurensi + kuota GPU harian);
    devbox CPU hanya dibatasi plafon resource + jumlah devbox global.
    """
    async with AsyncSessionLocal() as db:
        user = await db.get(User, user_id)
        if user is None:
            raise DevboxError("Pengguna tidak ditemukan.")
        if user.is_superadmin:
            return (0, 0.0, 0.0, True)

        eff = await user_policy_svc.effective(db, user_id)
        if want_gpu:
            running = int(
                await db.scalar(
                    select(func.count())
                    .select_from(Job)
                    .where(Job.user_id == user_id, Job.status == JobStatus.running)
                )
                or 0
            )
            if eff.max_concurrent_jobs > 0 and running >= eff.max_concurrent_jobs:
                raise DevboxError(
                    f"Batas job/sesi GPU paralel tercapai ({running}/{eff.max_concurrent_jobs}). "
                    "Hentikan job atau notebook yang berjalan, atau pakai devbox mode CPU."
                )
            if eff.daily_gpu_seconds_quota > 0:
                used = await quota_svc.gpu_seconds_used(db, user_id)
                if used >= eff.daily_gpu_seconds_quota:
                    raise QuotaExhausted(
                        "Kuota GPU harian Anda sudah habis. Devbox tidak bisa dinyalakan "
                        "sampai kuota kembali penuh besok."
                    )
        return (eff.max_cpu_threads, eff.max_ram_mb, eff.max_gpu_memory_mb, False)


async def _create_devbox_job(box: Devbox) -> int | None:
    """Catat devbox sebagai Job berjalan (best-effort) agar terlihat di laporan & kuota."""
    try:
        async with AsyncSessionLocal() as db:
            job = Job(
                name=DEVBOX_JOB_NAME,
                source_type=JobSource.paste,
                is_interactive=True,
                status=JobStatus.running,
                user_id=box.user_id,
                device=JobDevice.gpu if box.gpu_index is not None else JobDevice.cpu,
                gpu_index=box.gpu_index,
                working_dir=str(workspace_svc.user_root(box.user_id)),
                log_path=str(_audit_path(box.user_id)),
                started_at=dt.datetime.now(dt.timezone.utc),
            )
            db.add(job)
            await db.commit()
            await db.refresh(job)
            _audit(
                box.user_id,
                f"SESI MULAI job={job.id} container={box.container} "
                f"device={'gpu' if box.gpu_index is not None else 'cpu'} "
                f"gpu_index={box.gpu_index if box.gpu_index is not None else '-'}",
            )
            return job.id
    except Exception as exc:  # noqa: BLE001
        logger.warning("Gagal mencatat job devbox user #%s: %s", box.user_id, exc)
        return None


async def _close_devbox_job(job_id: int, gpu_seconds: float | None = None) -> None:
    try:
        async with AsyncSessionLocal() as db:
            job = await db.get(Job, job_id)
            if job is None or job.status != JobStatus.running:
                return
            now = dt.datetime.now(dt.timezone.utc)
            job.status = JobStatus.succeeded
            job.finished_at = now
            started = job.started_at
            if started is not None:
                if started.tzinfo is None:
                    started = started.replace(tzinfo=dt.timezone.utc)
                lama = max(0.0, (now - started).total_seconds())
            else:
                lama = 0.0
            # Devbox GPU dicatat sebesar waktu GPU BENAR-BENAR dipakai (bukan lama
            # menyala) karena kolom inilah yang dijumlahkan sebagai kuota GPU harian.
            job.actual_runtime_seconds = (
                float(gpu_seconds) if gpu_seconds is not None else lama
            )
            await db.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Gagal menutup job devbox %s: %s", job_id, exc)


async def _adopt_jobs(alive: dict[int, "Devbox"]) -> None:
    """Selaraskan catatan Job devbox dengan container yang BENAR-BENAR hidup.

    Dipanggil saat backend baru menyala: job milik devbox yang masih hidup dipakai
    ulang (waktu pemakaian tetap menyambung), sisanya ditutup rapi sebagai selesai
    (bukan 'gagal' — devbox tidak pernah dipaksa berhenti oleh restart).
    """
    try:
        async with AsyncSessionLocal() as db:
            rows = (
                await db.execute(
                    select(Job).where(
                        Job.status == JobStatus.running, Job.name == DEVBOX_JOB_NAME
                    )
                )
            ).scalars().all()
            now = dt.datetime.now(dt.timezone.utc)
            taken: set[int] = set()
            for job in rows:
                box = alive.get(job.user_id)
                if box is not None and job.user_id not in taken:
                    box.job_id = job.id
                    taken.add(job.user_id)
                    continue
                job.status = JobStatus.succeeded
                job.finished_at = now
                started = job.started_at
                if started is not None:
                    if started.tzinfo is None:
                        started = started.replace(tzinfo=dt.timezone.utc)
                    lama = max(0.0, (now - started).total_seconds())
                else:
                    lama = 0.0
                # Job GPU yang ditutup tanpa pengukuran (container hilang) dicatat 0:
                # kuota GPU hanya boleh memotong waktu yang TERBUKTI dipakai.
                job.actual_runtime_seconds = 0.0 if job.gpu_index is not None else lama
            await db.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Gagal menyelaraskan job devbox: %s", exc)
    for uid, box in alive.items():
        if box.job_id is None:
            box.job_id = await _create_devbox_job(box)


class DevboxManager:
    """Kelola seluruh devbox + reaper idle/umur. Satu instance global."""

    # TTL cache pemakaian disk HOME devbox (rglob NFS mahal; jangan dihitung
    # tiap poll admin). 10 menit cukup — angka ini tak perlu real-time.
    _DEVBOX_DISK_TTL = 600.0

    def __init__(self) -> None:
        self._boxes: dict[int, Devbox] = {}
        self._queue: list[_Ticket] = []
        self._last_sweep: float = 0.0
        self._lock = asyncio.Lock()
        self._reaper: asyncio.Task | None = None
        self._stopping = False
        # Cache pemakaian disk HOME devbox: rglob di atas NFS mahal (bisa >60 dtk),
        # jadi hasil di-cache + dihitung ulang DI LATAR agar endpoint tak nge-hang.
        self._disk_cache: dict = {"ts": 0.0, "data": None, "computing": False}
        self._bg_tasks: set[asyncio.Task] = set()

    # ---------- daur hidup service ----------

    async def start(self) -> None:
        if not settings.DEVBOX_ENABLED:
            logger.info("Devbox nonaktif (DEVBOX_ENABLED=false).")
            return
        self._stopping = False
        await self._adopt_running()
        if self._reaper is None or self._reaper.done():
            self._reaper = asyncio.create_task(self._reap_loop())
        logger.info("Devbox aktif (maks %d menyala).", settings.DEVBOX_MAX_RUNNING)

    async def stop(self) -> None:
        """Hentikan reaper. Container SENGAJA dibiarkan hidup (restart backend != usir user)."""
        self._stopping = True
        if self._reaper is not None:
            self._reaper.cancel()
            try:
                await self._reaper
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self._reaper = None

    def user_for_ip(self, ip: str | None) -> int | None:
        """User pemilik devbox menyala dengan IP container ini (identitas relay Ollama)."""
        if not ip:
            return None
        for box in list(self._boxes.values()):
            if box.web_ip == ip and box.state in (STATE_RUNNING, STATE_STARTING):
                return box.user_id
        return None

    async def _launch_ollama_relay(self, box: Devbox) -> None:
        """Relay localhost:11434 di devbox -> gerbang Ollama ComputeHub (best-effort).

        Copilot Chat (provider Ollama) memakai http://localhost:11434 secara bawaan, jadi
        user tak perlu mengatur apa pun. Gagal di sini tidak menggagalkan devbox.
        """
        if not settings.DEVBOX_OLLAMA_ENABLED or not settings.OLLAMA_GATEWAY_ENABLED:
            return
        try:
            if await self._proc_matches(box, _OLLAMA_RELAY_GREP):
                return
            rc, out = await _run(
                _docker_argv(
                    "exec", "-d", box.container, "python3", "-c", _OLLAMA_RELAY_CODE,
                    _OLLAMA_RELAY_MARKER, str(int(settings.DEVBOX_OLLAMA_PORT)),
                    str(int(settings.DEVBOX_OLLAMA_BACKEND_PORT)),
                ),
                timeout=30.0,
            )
        except Exception as exc:  # noqa: BLE001
            rc, out = 1, str(exc)
        if rc != 0:
            logger.warning("Devbox #%d relay Ollama gagal: %s", box.user_id, out.strip()[:200])
            _audit(box.user_id, f"RELAY OLLAMA GAGAL: {out.strip()[:160]}")
            return
        _audit(box.user_id, f"RELAY OLLAMA DIJALANKAN port={int(settings.DEVBOX_OLLAMA_PORT)}")

    async def _adopt_running(self) -> None:
        """Pungut kembali devbox yang masih menyala setelah backend restart."""
        rc, out = await _run(
            _docker_argv(
                "ps", "--filter", f"name=^{CONTAINER_PREFIX}", "--format", "{{.Names}}"
            )
        )
        if rc != 0:
            return
        for name in [n.strip() for n in out.splitlines() if n.strip()]:
            if not name.startswith(CONTAINER_PREFIX):
                continue
            try:
                uid = int(name[len(CONTAINER_PREFIX) :])
            except ValueError:
                continue
            gpu_index = await self._inspect_gpu(name)
            box = Devbox(user_id=uid, gpu_index=gpu_index, state=STATE_RUNNING)
            box.folder = await _folder_for(uid)
            box.tunnel_url = self._read_tunnel_url(box)
            if gpu_index is not None:
                box.budget_vram_mb = settings.INTERACTIVE_DEFAULT_VRAM_MB
                reservations.reserve(
                    f"devbox:{uid}", gpu_index, box.budget_vram_mb, kind="interactive"
                )
            self._boxes[uid] = box
            tunnel_hidup = await self._tunnel_running(box)
            if web_enabled():
                # Jalur web = penentu 'running'. Tunnel hanya dicatat apa adanya.
                box.tunnel_state = TUNNEL_RUNNING if tunnel_hidup and box.tunnel_url else TUNNEL_OFF
                if not tunnel_hidup:
                    box.tunnel_url = ""
                try:
                    await asyncio.to_thread(self._prepare_dirs, uid)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Devbox #%d gagal menyiapkan folder saat adopsi: %s", uid, exc)
                box.web_token = await asyncio.to_thread(self._web_token_for, uid)
                box.web_ip = await self._container_ip(name)
                if box.web_token and box.web_ip and await self._web_running(box):
                    box.web_ready = await self._web_healthy(box)
                box.ssh_ready = ssh_enabled() and await self._ssh_running(box)
                if not box.web_ready:
                    box.state = STATE_STARTING
                    box._task = asyncio.create_task(self._bring_up(box))
                elif ssh_enabled() and not box.ssh_ready:
                    box._task = asyncio.create_task(self._launch_ssh(box))
                if box.web_ready:
                    t = asyncio.create_task(self._launch_ollama_relay(box))
                    self._bg_tasks.add(t)
                    t.add_done_callback(self._bg_tasks.discard)
            elif not tunnel_hidup:
                # Container hidup tapi tunnel mati (mis. backend restart lama) -> pulihkan.
                box.state = STATE_STARTING
                box._task = asyncio.create_task(self._bring_up_tunnel(box))
            logger.info("Devbox user #%d dipungut kembali (container %s).", uid, name)
            _audit(
                uid,
                f"DIADOPSI ULANG setelah backend restart container={name} "
                f"gpu_index={gpu_index if gpu_index is not None else '-'} "
                f"web={'hidup' if box.web_ready else 'dipulihkan' if web_enabled() else '-'} "
                f"ssh={'hidup' if box.ssh_ready else 'dipulihkan' if ssh_enabled() else '-'} "
                f"tunnel={'hidup' if tunnel_hidup else 'mati'}",
            )
        await _adopt_jobs(self._boxes)

    async def _inspect_gpu(self, name: str) -> int | None:
        """Baca indeks GPU container dari env NVIDIA_VISIBLE_DEVICES (bila ada)."""
        rc, out = await _run(
            _docker_argv("inspect", "-f", "{{range .Config.Env}}{{println .}}{{end}}", name)
        )
        if rc != 0:
            return None
        for line in out.splitlines():
            if line.startswith("NVIDIA_VISIBLE_DEVICES="):
                val = line.split("=", 1)[1].strip()
                if val and val not in {"void", "none", "all"}:
                    try:
                        return int(val.split(",")[0])
                    except ValueError:
                        return None
        return None

    # ---------- query ----------

    def get(self, user_id: int) -> Devbox | None:
        return self._boxes.get(int(user_id))

    def list_all(self) -> list[dict]:
        return [b.info() for b in self._boxes.values()]

    def _compute_disk_usage(self) -> dict:
        """Hitung pemakaian disk HOME devbox (rglob + stat per file).

        MAHAL di atas NFS (ratusan ribu file kecil VS Code server/extension) —
        jalankan HANYA di latar via :meth:`disk_usage`, jangan panggil langsung
        dari request HTTP.
        """
        root = settings.devbox_home_root
        total = 0
        per_user: list[dict] = []
        try:
            anak = sorted(root.iterdir()) if root.exists() else []
        except OSError:
            anak = []
        for d in anak:
            if not d.is_dir() or not d.name.isdigit():
                continue
            besar = 0
            for f in d.rglob("*"):
                try:
                    if f.is_file() and not f.is_symlink():
                        besar += f.stat().st_size
                except OSError:
                    continue
            total += besar
            per_user.append({"user_id": int(d.name), "bytes": besar})
        per_user.sort(key=lambda x: x["bytes"], reverse=True)
        return {
            "total_bytes": total,
            "users": per_user,
            "retention_days": int(settings.DEVBOX_HOME_RETENTION_DAYS),
        }

    async def disk_usage(self) -> dict:
        """Ringkasan disk HOME devbox (server VS Code + extension per user).

        Tidak dihitung dalam kuota /persist user, jadi perlu terlihat admin: satu user
        yang sudah pernah menyambung memakai ratusan MB.

        Hasil DI-CACHE (TTL) dan dihitung ULANG DI LATAR (thread) saat basi, lalu
        data lama dikembalikan dulu dengan flag ``computing`` agar endpoint TIDAK
        nge-hang walau walk NFS lambat. Penjadwalan dobel dihindari.
        """
        now = time.time()
        c = self._disk_cache
        data = c["data"]
        fresh = data is not None and now - c["ts"] < self._DEVBOX_DISK_TTL
        if not fresh and not c["computing"]:
            c["computing"] = True

            async def _bg() -> None:
                try:
                    c["data"] = await asyncio.to_thread(self._compute_disk_usage)
                    c["ts"] = time.time()
                finally:
                    c["computing"] = False

            asyncio.create_task(_bg())
        if data is not None:
            return {**data, "computing": c["computing"]}
        return {
            "total_bytes": 0,
            "users": [],
            "retention_days": int(settings.DEVBOX_HOME_RETENTION_DAYS),
            "computing": True,
        }

    def running_count(self) -> int:
        # needs_login IKUT dihitung: containernya sudah menyala & memakai resource.
        return sum(
            1
            for b in self._boxes.values()
            if b.state in (STATE_RUNNING, STATE_STARTING, STATE_NEEDS_LOGIN)
        )

    # ---------- antrian giliran ----------

    def _ticket_for(self, user_id: int) -> _Ticket | None:
        for t in self._queue:
            if t.user_id == user_id:
                return t
        return None

    def _ensure_ticket(self, user_id: int, want_gpu: bool | None) -> _Ticket:
        t = self._ticket_for(user_id)
        if t is not None:
            t.last_seen = time.time()
            t.want_gpu = want_gpu
            return t
        t = _Ticket(user_id=user_id, want_gpu=want_gpu)
        self._queue.append(t)
        logger.info("Devbox: user #%d masuk antrian.", user_id)
        _audit(user_id, "ANTRI: kapasitas devbox penuh, masuk antrian FIFO")
        return t

    def _drop_ticket(self, user_id: int) -> None:
        self._queue = [t for t in self._queue if t.user_id != user_id]

    def _waiting_position(self, ticket: _Ticket) -> int:
        waiting = [t for t in self._queue if t.granted_at is None]
        return (waiting.index(ticket) + 1) if ticket in waiting else 1

    def _queue_info(self, t: _Ticket) -> dict:
        return {
            "user_id": t.user_id,
            "state": STATE_QUEUED,
            "enabled": True,
            "allow_gpu": bool(settings.DEVBOX_ALLOW_GPU),
            "device": "gpu" if t.want_gpu else "cpu",
            "queue_position": self._waiting_position(t),
            "queue_waiting": sum(1 for x in self._queue if x.granted_at is None),
            "queue_ready": t.granted_at is not None,
            "message": (
                "Giliran Anda sudah tiba — devbox sedang dinyalakan."
                if t.granted_at is not None
                else "Kapasitas devbox sedang penuh. Anda dalam antrian dan akan otomatis "
                "mendapat giliran begitu ada yang selesai."
            ),
            "idle_timeout_seconds": int(settings.DEVBOX_IDLE_TIMEOUT_SECONDS),
            "disconnect_timeout_seconds": int(settings.DEVBOX_DISCONNECT_TIMEOUT_SECONDS),
            "max_lifetime_seconds": int(settings.DEVBOX_MAX_LIFETIME_SECONDS),
        }

    def _promote(self) -> None:
        """Beri giliran ke tiket terdepan saat ada slot kosong."""
        libre = max(1, int(settings.DEVBOX_MAX_RUNNING)) - self.running_count()
        if libre <= 0:
            return
        for t in self._queue:
            if libre <= 0:
                break
            if t.granted_at is None:
                t.granted_at = time.time()
                libre -= 1
                logger.info("Devbox: user #%d dapat giliran.", t.user_id)
                _audit(t.user_id, "GILIRAN TIBA: slot kosong diberikan (notifikasi dikirim)")
                asyncio.create_task(
                    _kirim_notifikasi(
                        t.user_id,
                        "devbox_ready",
                        "Giliran devbox Anda tiba",
                        "Kapasitas sudah tersedia. Buka menu Devbox untuk menyalakannya "
                        "sekarang sebelum giliran diberikan ke pengguna lain.",
                    )
                )

    def _expire_tickets(self, now: float) -> None:
        grant_ttl = int(settings.DEVBOX_GRANT_TTL_SECONDS)
        queue_ttl = int(settings.DEVBOX_QUEUE_TTL_SECONDS)
        sisa: list[_Ticket] = []
        for t in self._queue:
            basi = (
                grant_ttl > 0 and (now - t.granted_at) > grant_ttl
                if t.granted_at is not None
                else queue_ttl > 0 and (now - t.last_seen) > queue_ttl
            )
            if basi:
                logger.info("Devbox: tiket user #%d kedaluwarsa.", t.user_id)
                _audit(t.user_id, "TIKET HANGUS: giliran tidak diklaim / berhenti memantau")
            else:
                sisa.append(t)
        self._queue = sisa

    async def status(self, user_id: int) -> dict:
        """Status devbox user (sinkron dgn kondisi container sebenarnya)."""
        box = self._boxes.get(int(user_id))
        if box is None:
            tiket = self._ticket_for(int(user_id))
            if tiket is not None:
                tiket.last_seen = time.time()
                return self._queue_info(tiket)
            # Batas waktu tetap dikirim walau devbox mati: dipakai UI untuk menjelaskan
            # aturan SEBELUM user menyalakannya.
            holds = await self._read_holds([int(user_id)])
            return {
                "user_id": int(user_id),
                "state": STATE_STOPPED,
                "enabled": bool(settings.DEVBOX_ENABLED),
                "allow_gpu": bool(settings.DEVBOX_ALLOW_GPU),
                "idle_timeout_seconds": int(settings.DEVBOX_IDLE_TIMEOUT_SECONDS),
                "disconnect_timeout_seconds": int(settings.DEVBOX_DISCONNECT_TIMEOUT_SECONDS),
                "max_lifetime_seconds": int(settings.DEVBOX_MAX_LIFETIME_SECONDS),
                **_hold_fields((holds or {}).get(int(user_id))),
            }
        if box.state in (STATE_RUNNING, STATE_NEEDS_LOGIN):
            if not await self._is_container_running(box.container):
                await self._forget(box, "Container berhenti.")
            elif box.state == STATE_RUNNING and not box.tunnel_url and (
                not web_enabled() or box.tunnel_state == TUNNEL_RUNNING
            ):
                box.tunnel_url = self._read_tunnel_url(box)
        info = box.info()
        info["enabled"] = bool(settings.DEVBOX_ENABLED)
        info["allow_gpu"] = bool(settings.DEVBOX_ALLOW_GPU)
        return info

    def web_target(self, user_id: int) -> tuple[str, int, str] | None:
        """(ip, port, token) upstream serve-web milik user — None bila IDE belum siap.

        Dipakai proxy /devbox-ide/<uid>/: HANYA devbox yang state-nya running dan jalur
        web-nya sudah menjawab yang boleh di-proxy.
        """
        box = self._boxes.get(int(user_id))
        if (
            box is None
            or not web_enabled()
            or box.state != STATE_RUNNING
            or not box.web_ready
            or not box.web_ip
            or not box.web_token
        ):
            return None
        return box.web_ip, int(settings.DEVBOX_WEB_PORT), box.web_token

    def ssh_target(self, user_id: int) -> tuple[str, int] | None:
        """(ip, port) sshd devbox user — None bila belum siap. Dipakai proxy WebSocket."""
        box = self._boxes.get(int(user_id))
        if (
            box is None
            or not ssh_enabled()
            or box.state != STATE_RUNNING
            or not box.ssh_ready
            or not box.web_ip
        ):
            return None
        return box.web_ip, int(settings.DEVBOX_SSH_PORT)

    async def refresh_ssh_key(self, user_id: int) -> None:
        """Tanam ulang authorized_keys pada devbox yang sedang menyala (kunci dirotasi).

        sshd membaca authorized_keys setiap kali ada koneksi -> tidak perlu restart.
        Devbox yang mati tidak perlu apa-apa: kuncinya dipasang saat dinyalakan.
        """
        box = self._boxes.get(int(user_id))
        if box is None or not ssh_enabled():
            return
        try:
            await asyncio.to_thread(
                _prepare_ssh, box.user_id, home_dir(box.user_id), os.getuid(), os.getgid(),
                box.folder,
            )
            _audit(box.user_id, "SSH KUNCI DIROTASI (perangkat lama kehilangan akses)")
        except Exception as exc:  # noqa: BLE001
            logger.warning("Devbox #%d gagal memperbarui kunci SSH: %s", user_id, exc)

    async def start_tunnel(self, user_id: int) -> dict:
        """Nyalakan tunnel Microsoft (VS Code Desktop) atas permintaan user.

        Hanya untuk devbox yang sudah menyala. Idempoten: tunnel yang sedang disiapkan /
        menunggu otorisasi / hidup tidak diganggu.
        """
        box = self._boxes.get(int(user_id))
        if box is None or box.state not in (STATE_RUNNING, STATE_STARTING):
            raise DevboxError("Nyalakan devbox dulu sebelum menyiapkan tunnel VS Code Desktop.")
        if not web_enabled():
            return box.info()
        if box.tunnel_state in (TUNNEL_STARTING, TUNNEL_NEEDS_LOGIN, TUNNEL_RUNNING):
            if box.tunnel_state == TUNNEL_RUNNING and not await self._tunnel_running(box):
                box.tunnel_state = TUNNEL_OFF
            else:
                return box.info()
        box.tunnel_state = TUNNEL_STARTING
        box.tunnel_message = "Menyiapkan tunnel VS Code Desktop…"
        _audit(int(user_id), "TUNNEL DIMINTA oleh pemilik (VS Code Desktop)")
        asyncio.create_task(self._bring_up_tunnel(box))
        return box.info()

    # ---------- operasi utama ----------

    async def ensure(self, user_id: int, want_gpu: bool | None = None) -> dict:
        """Nyalakan devbox user (buat container bila perlu) lalu siapkan tunnel.

        want_gpu=None (default) = OTOMATIS: GPU diberikan bila masih ada kapasitas dan
        kuota harian belum habis; kalau tidak, devbox tetap menyala dengan CPU. Pengguna
        tidak perlu memilih dan tidak pernah gagal menyalakan hanya karena GPU penuh.
        """
        if not settings.DEVBOX_ENABLED:
            raise DevboxError("Fitur devbox belum diaktifkan super admin.")
        if want_gpu and not settings.DEVBOX_ALLOW_GPU:
            raise DevboxError("Devbox mode GPU dinonaktifkan super admin.")
        if not settings.devbox_cli_dir.joinpath("code").exists():
            raise DevboxError(
                "CLI VS Code belum terpasang di server. Hubungi admin "
                "(jalankan scripts/setup_devbox_cli.sh)."
            )
        user_id = int(user_id)

        async with self._lock:
            box = self._boxes.get(user_id)
            if box is not None and box.state in (STATE_RUNNING, STATE_STARTING, STATE_NEEDS_LOGIN):
                if await self._is_container_running(box.container):
                    if want_gpu is not None and want_gpu != (box.gpu_index is not None):
                        diminta = "GPU" if want_gpu else "CPU"
                        aktif = "GPU" if box.gpu_index is not None else "CPU"
                        raise DevboxError(
                            f"Devbox Anda sedang berjalan dalam mode {aktif}. "
                            f"Hentikan dulu, lalu nyalakan ulang untuk pindah ke mode {diminta}."
                        )
                    box.last_active = time.time()
                    return box.info()
                await self._forget(box, "state lama dilepas (container ternyata tidak berjalan)")

            if storage_guard.blocks_new_work() and storage_guard.is_over_quota(user_id):
                raise DevboxError(
                    "Kuota penyimpanan Anda penuh. Rapikan berkas di menu Penyimpanan "
                    "atau ajukan tambahan kuota ke admin."
                )
            if self.running_count() >= max(1, int(settings.DEVBOX_MAX_RUNNING)):
                # Kapasitas penuh -> masuk antrian FIFO (bukan sekadar ditolak).
                t = self._ensure_ticket(user_id, want_gpu)
                if t.granted_at is None:
                    return self._queue_info(t)

            # Mode OTOMATIS: coba GPU dulu, tetapi jangan pernah menggagalkan devbox
            # hanya karena GPU penuh / kuota GPU habis -> turun ke CPU dengan alasan
            # yang bisa ditampilkan ke pengguna.
            otomatis = want_gpu is None
            coba_gpu = bool(want_gpu) or (otomatis and settings.DEVBOX_ALLOW_GPU)
            alasan = ""
            try:
                cpu_threads, cap_ram_mb, cap_vram_mb, is_super = await _check_limits(
                    user_id, coba_gpu
                )
            except QuotaExhausted:
                # Kuota habis = berhenti total sampai besok (selaras notebook & job),
                # BUKAN diturunkan diam-diam ke CPU.
                raise
            except DevboxError:
                if not otomatis:
                    raise
                coba_gpu = False
                alasan = "Batas sesi paralel tercapai, jadi devbox berjalan dengan CPU."
                cpu_threads, cap_ram_mb, cap_vram_mb, is_super = await _check_limits(
                    user_id, False
                )

            gpu_index: int | None = None
            budget = 0.0
            if coba_gpu:
                budget = cap_vram_mb if cap_vram_mb > 0 else settings.INTERACTIVE_DEFAULT_VRAM_MB
                gpu_index = gpu_svc.pick_gpu_for(budget)
                if gpu_index is None:
                    if not otomatis:
                        raise DevboxError(
                            "Semua GPU sedang penuh. Coba mode CPU dulu, atau ulangi nanti."
                        )
                    budget = 0.0
                    alasan = "Semua GPU sedang dipakai, jadi devbox berjalan dengan CPU."

            box = Devbox(
                user_id=user_id,
                gpu_index=gpu_index,
                cpu_threads=cpu_threads,
                cap_ram_mb=cap_ram_mb,
                cap_vram_mb=cap_vram_mb if gpu_index is not None else 0.0,
                budget_vram_mb=budget,
                state=STATE_STARTING,
                folder=await _folder_for(user_id),
                message=alasan,
            )
            self._boxes[user_id] = box
            if gpu_index is not None:
                reservations.reserve(f"devbox:{user_id}", gpu_index, budget, kind="interactive")
            _audit(
                user_id,
                f"NYALA diminta={'gpu' if want_gpu else 'cpu' if want_gpu is not None else 'otomatis'} "
                f"hasil={'gpu' if gpu_index is not None else 'cpu'} gpu_index={gpu_index if gpu_index is not None else '-'} "
                f"vram_budget={int(budget)}MB cpu_threads={cpu_threads or '-'} ram_cap={int(cap_ram_mb) or '-'}MB "
                f"image={settings.DOCKER_USER_IMAGE} folder={box.folder}"
                + (f" | catatan: {alasan}" if alasan else ""),
            )

            try:
                await self._ensure_container(box)
            except Exception as exc:
                _audit(user_id, f"GAGAL menyiapkan container: {str(exc)[:200]}")
                await self._forget(box, "Gagal menyiapkan container.")
                raise

            box.job_id = await _create_devbox_job(box)
            box._task = asyncio.create_task(self._bring_up(box))
            self._drop_ticket(user_id)  # giliran sudah dipakai
            return box.info()

    async def shutdown_user(
        self, user_id: int, remove: bool = False, alasan: str = "dihentikan"
    ) -> bool:
        """Matikan devbox user. remove=True juga menghapus container (dibuat ulang dari image
        terbaru saat dinyalakan; /persist & HOME devbox, termasuk login GitHub, tetap).

        `alasan` masuk jejak audit: pembeda dihentikan pemilik / admin / sistem (reaper).
        """
        async with self._lock:
            box = self._boxes.get(int(user_id))
            name = container_name(user_id)
            existed = box is not None or await self._container_exists(name)
            rc, out = await _run(_docker_argv("stop", "-t", "10", name), timeout=30.0)
            if rc != 0 and "no such container" not in out.lower():
                _audit(int(user_id), f"GAGAL MENGHENTIKAN CONTAINER: {out.strip()[:200]}")
                raise DevboxError(f"Gagal menghentikan devbox: {out.strip()[:200]}")
            if box is not None:
                await self._forget(box, alasan)
            elif existed:
                _audit(int(user_id), f"CONTAINER DIHENTIKAN tanpa sesi aktif tercatat ({alasan})")
            if remove:
                await _run(_docker_argv("rm", "-f", name))
                _audit(int(user_id), "CONTAINER DIHAPUS (dibuat ulang saat dinyalakan; berkas & login GitHub tetap)")
            return existed

    # ---------- container ----------

    async def _container_exists(self, name: str) -> bool:
        rc, out = await _run(
            _docker_argv("ps", "-a", "--filter", f"name=^{name}$", "--format", "{{.Names}}")
        )
        return rc == 0 and name in out.split()

    async def _is_container_running(self, name: str) -> bool:
        rc, out = await _run(
            _docker_argv("ps", "--filter", f"name=^{name}$", "--format", "{{.Names}}")
        )
        return rc == 0 and name in out.split()

    async def _ensure_network(self) -> None:
        """Siapkan jaringan bridge ber-MTU rendah (idempoten) sebelum container dibuat.

        Logikanya dipakai BERSAMA job & kernel -> lihat `provision.ensure_network`.
        Gagal menyiapkan jaringan BUKAN alasan menggagalkan devbox: ia tetap jalan di
        bridge bawaan, hanya kembali rawan menggantung seperti sebelum perbaikan.
        """
        await provision.ensure_network()

    def _prepare_dirs(self, user_id: int, folder: str = "") -> tuple[Path, Path]:
        home = home_dir(user_id)
        home.mkdir(parents=True, exist_ok=True)
        os.chmod(home, 0o700)
        try:
            os.utime(home)  # tanda "terakhir dipakai" bagi pembersihan HOME
        except OSError:
            pass
        for sub in ("cli", "server", "extensions", "server-web"):
            (home / sub).mkdir(exist_ok=True)
        # Extension satu folder untuk kedua server (tunnel & web): server-web memakai
        # <data-dir>/extensions bawaan, jadi diarahkan ke folder extension bersama.
        ext_link = home / "server-web" / "extensions"
        try:
            if ext_link.is_dir() and not ext_link.is_symlink():
                if any(ext_link.iterdir()):
                    # Sudah berisi extension hasil serve-web lama -> pindahkan ke bersama.
                    for item in ext_link.iterdir():
                        target = home / "extensions" / item.name
                        if not target.exists():
                            shutil.move(str(item), str(target))
                ext_link.rmdir()
            if not ext_link.exists():
                ext_link.symlink_to("../extensions")
        except OSError as exc:
            logger.warning("Devbox #%d gagal menyatukan folder extension: %s", user_id, exc)
        if settings.DEVBOX_SEED_SERVER:
            _seed_server_bundle(user_id, home)
            if web_enabled():
                _seed_web_bundle(user_id, home)
        if web_enabled():
            _ensure_web_token(home)
        if ssh_enabled():
            # Harus siap SEBELUM container dibuat: berkasnya di-mount jadi /etc/passwd.
            _prepare_nss(home, os.getuid(), os.getgid(), f"/{folder}" if folder else _USER_HOME)
        # Kredensial dari tata letak lama ($HOME/.vscode/cli) -> lokasi baru, supaya
        # user yang sudah pernah login tidak diminta otorisasi ulang.
        lama = home / ".vscode" / "cli" / "token.json"
        baru = home / "cli" / "token.json"
        if lama.exists() and not baru.exists():
            try:
                shutil.copy2(lama, baru)
            except OSError as exc:
                logger.warning("Gagal memindahkan kredensial devbox #%d: %s", user_id, exc)
        persist = workspace_svc.ensure_root(user_id)
        try:
            _seed_copilot_skills(user_id, persist)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Devbox #%d gagal menyemai Agent Skill: %s", user_id, exc)
        return home, persist

    def _create_argv(self, box: Devbox, home: Path, persist: Path) -> list[str]:
        """Argumen `docker create` untuk devbox (batas resource + hardening)."""
        name = box.container
        kerja = f"/{box.folder}" if box.folder else _USER_HOME
        threads = box.cpu_threads if box.cpu_threads > 0 else settings.JOB_DEFAULT_CPU_THREADS
        threads = max(1, int(threads))
        args = [
            "create",
            "--name", name,
            "--hostname", name,          # identitas mesin TETAP -> kredensial tunnel awet
            "--restart", "no",
            "--init",
            *_network_argv(),
            "-w", kerja,
            "-e", f"HOME={kerja}",
            "--label", f"ch-devbox-spec={_SPEC_VERSION}:{box.folder}",
            "-e", "PYTHONUNBUFFERED=1",
            "-e", f"OMP_NUM_THREADS={threads}",
            "-e", f"MKL_NUM_THREADS={threads}",
            "-e", f"OPENBLAS_NUM_THREADS={threads}",
            "-e", f"NUMEXPR_NUM_THREADS={threads}",
            "--cpus", str(threads),
            "-v", f"{settings.devbox_cli_dir}:{_CLI_MOUNT}:ro",
            "-v", f"{home}:{_HOME_MOUNT}",
            "-v", f"{persist}:{_USER_HOME}",
        ]
        # Folder yang sama juga tampil dengan nama ramah (yang dibuka user di VS Code).
        if kerja != _USER_HOME:
            args += ["-v", f"{persist}:{kerja}"]
        if ssh_enabled():
            # sshd hanya mau melayani user yang ADA di /etc/passwd; uid container tidak
            # ada di image, jadi kita sisipkan versi kita (read-only).
            args += [
                "-v", f"{home}/ssh/passwd:/etc/passwd:ro",
                "-v", f"{home}/ssh/group:/etc/group:ro",
            ]
        args += provision.hardening_argv()
        pids = int(settings.DOCKER_USER_PIDS_LIMIT or 0)
        if pids > 0:
            args += ["--pids-limit", str(pids)]
        if box.cap_ram_mb and box.cap_ram_mb > 0:
            if settings.SOFT_LIMIT_ENABLED:
                mult = float(settings.SOFT_LIMIT_RAM_HARD_MULT)
                args += ["--memory-reservation", f"{int(box.cap_ram_mb)}m"]
                if mult > 0:
                    args += ["--memory", f"{int(box.cap_ram_mb * mult)}m"]
            else:
                args += ["--memory", f"{int(box.cap_ram_mb)}m"]
        if box.gpu_index is not None:
            if (settings.DOCKER_GPU_MODE or "gpus").strip().lower() == "legacy":
                args += [
                    "--runtime", "nvidia",
                    "-e", f"NVIDIA_VISIBLE_DEVICES={box.gpu_index}",
                ]
            else:
                args += ["--gpus", f"device={box.gpu_index}"]
            args += [
                "-e", "NVIDIA_DRIVER_CAPABILITIES=compute,utility",
                "-e", "CUDA_DEVICE_ORDER=PCI_BUS_ID",
            ]
            args += provision.vram_guard_argv(box.cap_vram_mb)
            args += provision.gpu_growth_argv()
            # JANGAN set CUDA_VISIBLE_DEVICES ke indeks GPU host: container hanya
            # melihat satu GPU dan di dalamnya selalu bernomor 0, sehingga menyetel
            # indeks host (mis. 1) membuat torch.cuda.is_available() False.
        models = settings.shared_models_path
        if models.exists():
            args += [
                "-v", f"{models}:/opt/ch-models:ro",
                "-e", "CH_SHARED_MODELS=/opt/ch-models",
            ]
        args += [settings.DOCKER_USER_IMAGE, "sleep", "infinity"]
        return _docker_argv(*args)

    async def _image_outdated(self, name: str) -> bool:
        """True bila image compute sudah dibangun ulang sejak container ini dibuat."""
        rc_c, img_c = await _run(_docker_argv("inspect", "-f", "{{.Image}}", name))
        rc_i, img_i = await _run(
            _docker_argv("image", "inspect", "-f", "{{.Id}}", settings.DOCKER_USER_IMAGE)
        )
        if rc_c != 0 or rc_i != 0 or not img_c.strip() or not img_i.strip():
            return False
        return img_c.strip() != img_i.strip()

    async def _ensure_container(self, box: Devbox) -> None:
        """Buat container bila belum ada (atau spesifikasinya berubah) lalu nyalakan."""
        name = box.container
        home, persist = await asyncio.to_thread(self._prepare_dirs, box.user_id, box.folder)
        await self._ensure_network()

        if await self._container_exists(name):
            current_gpu = await self._inspect_gpu(name)
            rc_spec, spec = await _run(
                _docker_argv(
                    "inspect", "-f",
                    '{{index .Config.Labels "ch-devbox-spec"}}', name,
                )
            )
            spec_lama = spec.strip() if rc_spec == 0 else ""
            image_basi = await self._image_outdated(name)
            if (
                current_gpu != box.gpu_index
                or spec_lama != f"{_SPEC_VERSION}:{box.folder}"
                or image_basi
            ):
                # Mode perangkat / spesifikasi berubah -> container harus dibuat ulang.
                # Aman: kode & data user ada di volume /persist + data devbox.
                logger.info("Devbox #%d dibuat ulang (spesifikasi berubah).", box.user_id)
                _audit(
                    box.user_id,
                    f"CONTAINER DIBUAT ULANG spesifikasi berubah: gpu {current_gpu}->"
                    f"{box.gpu_index} spec '{spec_lama}' -> '{_SPEC_VERSION}:{box.folder}' "
                    f"image_baru={image_basi} (data aman di /persist)",
                )
                await _run(_docker_argv("rm", "-f", name))
            elif not await self._is_container_running(name):
                rc, out = await _run(_docker_argv("start", name), timeout=60.0)
                if rc != 0 and _NET_BASI_RE.search(out):
                    # Jaringan pernah dibuat ulang -> container menyimpan ID jaringan lama
                    # sehingga start gagal "network <id> not found". Sambungkan ulang
                    # endpoint-nya (container TIDAK dihapus, data & kredensial utuh).
                    logger.info("Devbox #%d: ID jaringan basi, disambungkan ulang.", box.user_id)
                    _audit(box.user_id, "JARINGAN DISAMBUNG ULANG (ID jaringan basi; container tidak dihapus)")
                    await provision.reattach_network(name)
                    rc, out = await _run(_docker_argv("start", name), timeout=60.0)
                if rc != 0:
                    raise DevboxError(f"Gagal menyalakan devbox: {out.strip()[:200]}")
                _audit(box.user_id, f"CONTAINER DINYALAKAN ulang (start) {name}")
                return
            else:
                _audit(box.user_id, f"CONTAINER DIPAKAI ULANG (sudah berjalan) {name}")
                return

        rc, out = await _run(self._create_argv(box, home, persist), timeout=120.0)
        if rc != 0:
            raise DevboxError(f"Gagal membuat devbox: {out.strip()[:200]}")
        rc, out = await _run(_docker_argv("start", name), timeout=60.0)
        if rc != 0:
            raise DevboxError(f"Gagal menyalakan devbox: {out.strip()[:200]}")
        _audit(box.user_id, f"CONTAINER BARU DIBUAT & DINYALAKAN {name}")

    # ---------- tunnel ----------

    async def _is_logged_in(self, box: Devbox) -> bool:
        rc, out = await _run(
            _docker_argv(
                "exec", box.container, f"{_CLI_MOUNT}/code",
                "tunnel", "--cli-data-dir", _CLI_DATA, "user", "show",
            ),
            timeout=30.0,
        )
        return rc == 0 and "not logged in" not in out.lower()

    async def _tunnel_running(self, box: Devbox) -> bool:
        """Cek proses `code tunnel` yang MELAYANI di dalam container.

        Penanda `--accept-server-license-terms` hanya dipakai perintah serve, sehingga
        proses `code tunnel user login` (yang juga mengandung "code tunnel") tidak
        salah dikira tunnel siap.
        """
        return await self._proc_matches(box, _SERVE_GREP)

    async def _web_running(self, box: Devbox) -> bool:
        return await self._proc_matches(box, _WEB_GREP)

    async def _ssh_running(self, box: Devbox) -> bool:
        return await self._proc_matches(box, _SSH_GREP)

    async def _launch_ssh(self, box: Devbox) -> None:
        """Jalankan sshd non-root di devbox (untuk Remote-SSH lewat proxy domain kampus).

        Best-effort: kegagalan di sini TIDAK menggagalkan devbox — jalur browser tetap
        jalan, hanya VS Code Desktop yang belum bisa dipakai.
        """
        if not ssh_enabled():
            return
        try:
            await asyncio.to_thread(
                _prepare_ssh, box.user_id, home_dir(box.user_id), os.getuid(), os.getgid(),
                box.folder,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Devbox #%d gagal menyiapkan sshd: %s", box.user_id, exc)
            _audit(box.user_id, f"SSH GAGAL disiapkan: {str(exc)[:160]}")
            return
        if not await self._ssh_running(box):
            cmd = (
                f"exec /usr/sbin/sshd -D -f {_SSH_DIR}/sshd_config "
                f"-E {_DATA_MOUNT}/{_SSH_LOG_NAME}"
            )
            rc, out = await _run(
                _docker_argv("exec", "-d", box.container, "sh", "-c", cmd), timeout=30.0
            )
            if rc != 0:
                logger.warning("Devbox #%d sshd tidak bisa dijalankan: %s", box.user_id, out[:200])
                _audit(box.user_id, f"SSH GAGAL dijalankan: {out.strip()[:160]}")
                return
        for _ in range(10):
            await asyncio.sleep(1.0)
            if await self._ssh_running(box):
                box.ssh_ready = True
                _audit(box.user_id, f"SSH SIAP host={ssh_host_alias(box.user_id)} port={int(settings.DEVBOX_SSH_PORT)}")
                return
        _audit(box.user_id, "SSH tidak kunjung siap (VS Code Desktop belum bisa dipakai)")

    async def _proc_matches(self, box: Devbox, pattern: str) -> bool:
        script = (
            'for p in /proc/[0-9]*; do '
            'tr "\\0" " " < "$p/cmdline" 2>/dev/null '
            f'| grep -qE "{pattern}" && exit 0; '
            'done; exit 1'
        )
        rc, _ = await _run(
            _docker_argv("exec", box.container, "sh", "-c", script), timeout=30.0
        )
        return rc == 0

    async def _container_ip(self, name: str) -> str:
        rc, out = await _run(
            _docker_argv(
                "inspect", "-f",
                "{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}", name,
            )
        )
        if rc != 0:
            return ""
        for ip in out.split():
            if re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", ip):
                return ip
        return ""

    def _web_token_for(self, user_id: int) -> str:
        try:
            return _ensure_web_token(home_dir(user_id))
        except OSError as exc:
            logger.warning("Devbox #%d token web tak bisa disiapkan: %s", user_id, exc)
            return ""

    async def _web_healthy(self, box: Devbox) -> bool:
        """serve-web menjawab? 200 = siap; 202 = bundel masih diunduh (halaman tunggu
        memuat ulang sendiri) — keduanya berarti proses hidup & bisa di-proxy."""
        if not box.web_ip or not box.web_token:
            return False
        url = f"http://{box.web_ip}:{int(settings.DEVBOX_WEB_PORT)}{web_base_path(box.user_id)}"
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                r = await client.get(url, cookies={_WEB_TOKEN_COOKIE: box.web_token})
        except httpx.HTTPError:
            return False
        return r.status_code in (200, 202)

    async def _bring_up(self, box: Devbox) -> None:
        """Latar: siapkan pintu masuk devbox. Web (domain kampus) dulu; tunnel opsional."""
        if not web_enabled():
            await self._bring_up_tunnel(box)
            return
        try:
            await self._launch_web(box)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("Devbox #%d gagal menyiapkan VS Code web: %s", box.user_id, exc)
            _audit(box.user_id, f"GALAT WEB: {str(exc)[:200]}")
            box.state = STATE_ERROR
            box.message = str(exc)[:200]
            return
        await self._launch_ssh(box)
        await self._launch_ollama_relay(box)
        if settings.DEVBOX_TUNNEL_AUTOSTART or box.tunnel_state == TUNNEL_STARTING:
            box.tunnel_state = TUNNEL_STARTING
            await self._bring_up_tunnel(box)

    async def _launch_web(self, box: Devbox) -> None:
        """Jalankan `code serve-web` di container lalu tunggu ia menjawab HTTP."""
        box.web_token = await asyncio.to_thread(self._web_token_for, box.user_id)
        if not box.web_token:
            raise DevboxError("Token koneksi IDE tidak bisa disiapkan.")
        box.web_ip = await self._container_ip(box.container)
        if not box.web_ip:
            raise DevboxError("Alamat jaringan container devbox tidak terbaca.")
        if not await self._web_running(box):
            kerja = f"/{box.folder}" if box.folder else _USER_HOME
            cmd = (
                f"exec {_CLI_MOUNT}/code serve-web {_SERVE_MARKER} "
                f"--host 0.0.0.0 --port {int(settings.DEVBOX_WEB_PORT)} "
                f"--connection-token-file {_DATA_MOUNT}/{_WEB_TOKEN_NAME} "
                f"--server-base-path {web_base_path(box.user_id)} "
                f"--cli-data-dir {_CLI_DATA} --server-data-dir {_WEB_SERVER_DATA} "
                f"--default-folder {kerja} --disable-telemetry "
                f"> {_DATA_MOUNT}/{_WEB_LOG_NAME} 2>&1"
            )
            rc, out = await _run(
                _docker_argv("exec", "-d", box.container, "sh", "-c", cmd), timeout=30.0
            )
            if rc != 0:
                raise DevboxError(f"Gagal menjalankan VS Code web: {out.strip()[:200]}")
            _audit(box.user_id, f"WEB DIJALANKAN path={web_base_path(box.user_id)} port={int(settings.DEVBOX_WEB_PORT)}")
        box.message = "Menyiapkan VS Code di server…"
        deadline = time.time() + float(settings.DEVBOX_START_TIMEOUT_SECONDS)
        while time.time() < deadline:
            await asyncio.sleep(2.0)
            if await self._web_healthy(box):
                box.web_ready = True
                box.state = STATE_RUNNING
                box.message = ""
                box.last_active = time.time()
                logger.info("Devbox #%d siap (web): %s", box.user_id, web_base_path(box.user_id))
                _audit(box.user_id, f"SIAP web={web_base_path(box.user_id)}")
                return
            if not await self._web_running(box):
                break
        try:
            ekor = box.web_log_path.read_text(encoding="utf-8", errors="replace")[-300:]
        except OSError:
            ekor = ""
        _audit(box.user_id, f"WEB GAGAL siap tepat waktu: {ekor.strip()[-200:]}")
        raise DevboxError(
            "VS Code di server belum siap tepat waktu. Coba nyalakan lagi; bila terulang, "
            "hubungi admin."
        )

    async def _relaunch_web(self, box: Devbox) -> None:
        """Nyalakan ulang serve-web pada devbox yang sudah 'running' (state utama tetap;
        hanya web_url yang kosong sampai siap lagi). Gagal -> pesan, bukan mematikan devbox."""
        try:
            await self._launch_web(box)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            box.message = f"VS Code web mati dan gagal dinyalakan ulang: {str(exc)[:160]}"
            _audit(box.user_id, f"WEB GAGAL DINYALAKAN ULANG: {str(exc)[:200]}")

    def _tunnel_phase(self, box: Devbox, phase: str, message: str = "") -> None:
        """Catat fase tunnel. Saat jalur web aktif, state UTAMA devbox tidak disentuh
        (devbox tetap 'running' walau tunnel gagal); mode tunnel-saja memakai state lama."""
        box.tunnel_state = phase
        box.tunnel_message = message
        if web_enabled():
            return
        box.message = message
        if phase == TUNNEL_NEEDS_LOGIN:
            box.state = STATE_NEEDS_LOGIN
        elif phase == TUNNEL_ERROR:
            box.state = STATE_ERROR
        elif phase == TUNNEL_RUNNING:
            box.state = STATE_RUNNING

    def _read_tunnel_url(self, box: Devbox) -> str:
        try:
            text = box.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        found = _TUNNEL_URL_RE.findall(text)
        return found[-1] if found else ""

    async def _bring_up_tunnel(self, box: Devbox) -> None:
        """Latar: pastikan login (device code) lalu jalankan `code tunnel`."""
        try:
            if not await self._is_logged_in(box):
                self._tunnel_phase(box, TUNNEL_NEEDS_LOGIN, "Menunggu otorisasi akun GitHub Anda.")
                _audit(box.user_id, "OTORISASI GITHUB DIPERLUKAN (belum ada kredensial di container ini)")
                ok = await self._device_login(box)
                if not ok:
                    pesan = box.tunnel_message or "Login GitHub gagal / kedaluwarsa."
                    self._tunnel_phase(box, TUNNEL_ERROR, pesan)
                    _audit(box.user_id, f"LOGIN GITHUB GAGAL: {pesan}")
                    return
                _audit(box.user_id, "LOGIN GITHUB BERHASIL (kredensial tersimpan di HOME devbox)")
            box.device_code = ""
            self._tunnel_phase(box, TUNNEL_STARTING, "")
            await self._launch_tunnel(box)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("Devbox #%d gagal menyalakan tunnel: %s", box.user_id, exc)
            _audit(box.user_id, f"GALAT TUNNEL: {str(exc)[:200]}")
            self._tunnel_phase(box, TUNNEL_ERROR, str(exc)[:200])

    async def _device_login(self, box: Devbox) -> bool:
        """Jalankan device-login GitHub; publikasikan kodenya ke frontend."""
        argv = _docker_argv(
            "exec", box.container,
            f"{_CLI_MOUNT}/code", "tunnel", "--cli-data-dir", _CLI_DATA,
            "user", "login", "--provider", "github",
        )
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
            )
        except Exception as exc:  # noqa: BLE001
            box.tunnel_message = f"Gagal memulai login: {exc}"
            if not web_enabled():
                box.message = box.tunnel_message
            return False

        deadline = time.time() + float(settings.DEVBOX_LOGIN_TIMEOUT_SECONDS)
        assert proc.stdout is not None
        try:
            while True:
                remaining = deadline - time.time()
                if remaining <= 0:
                    raise asyncio.TimeoutError
                line_b = await asyncio.wait_for(proc.stdout.readline(), timeout=remaining)
                if not line_b:
                    break
                line = line_b.decode("utf-8", "replace")
                m = _DEVICE_CODE_RE.search(line)
                if m:
                    box.device_code = m.group(1).upper()
                    self._tunnel_phase(
                        box, TUNNEL_NEEDS_LOGIN,
                        "Buka github.com/login/device lalu masukkan kode ini.",
                    )
                    logger.info("Devbox #%d menunggu otorisasi GitHub.", box.user_id)
                    _audit(box.user_id, "KODE PERANGKAT DITERBITKAN (nilai kode tidak dicatat)")
            await asyncio.wait_for(proc.wait(), timeout=30.0)
        except asyncio.TimeoutError:
            box.tunnel_message = (
                'Kode GitHub kedaluwarsa. Klik "Coba siapkan tunnel lagi" untuk kode baru.'
                if web_enabled()
                else "Waktu otorisasi habis. Klik Mulai lagi untuk kode baru."
            )
            if not web_enabled():
                box.message = box.tunnel_message
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            return False
        finally:
            box.device_code = box.device_code if proc.returncode is None else ""
        return proc.returncode == 0

    async def _launch_tunnel(self, box: Devbox) -> None:
        """Jalankan `code tunnel` terlepas (detached) + tulis log ke HOME devbox."""
        if await self._tunnel_running(box):
            box.tunnel_url = self._read_tunnel_url(box)
            self._tunnel_phase(box, TUNNEL_RUNNING, "")
            _audit(box.user_id, f"TUNNEL DIPAKAI ULANG (masih hidup) url={box.tunnel_url or '-'}")
            return
        # Belum ada tunnel -> tidak ada server tunnel yang hidup; pid.txt sisa container
        # lama pasti basi dan membuat klien dilempar ke proses hantu.
        dibuang = await asyncio.to_thread(_sapu_pid_server_basi, home_dir(box.user_id))
        if dibuang:
            _audit(box.user_id, f"PID SERVER TUNNEL BASI DIBERSIHKAN ({dibuang} berkas)")
        log_in_container = f"{_DATA_MOUNT}/{_LOG_NAME}"
        cmd = (
            f"exec {_CLI_MOUNT}/code tunnel {_SERVE_MARKER} "
            f"--cli-data-dir {_CLI_DATA} --server-data-dir {_SERVER_DATA} "
            f"--extensions-dir {_EXT_DIR} "
            f"--name {tunnel_name(box.user_id)} > {log_in_container} 2>&1"
        )
        rc, out = await _run(
            _docker_argv("exec", "-d", box.container, "sh", "-c", cmd), timeout=30.0
        )
        if rc != 0:
            raise DevboxError(f"Gagal menjalankan tunnel: {out.strip()[:200]}")

        percobaan = max(1, int(settings.DEVBOX_TUNNEL_ATTEMPTS))
        self._tunnel_phase(box, TUNNEL_STARTING, "Menghubungkan ke layanan tunnel VS Code…")
        _audit(box.user_id, f"TUNNEL DIJALANKAN nama={tunnel_name(box.user_id)} percobaan=1/{percobaan}")
        for ke in range(1, percobaan + 1):
            if await self._tunggu_tunnel(box):
                return
            if ke >= percobaan:
                break
            await asyncio.sleep(5.0)
            self._tunnel_phase(
                box, TUNNEL_STARTING,
                f"Jaringan ke layanan tunnel sedang tersendat — mencoba lagi "
                f"({ke + 1} dari {percobaan}).",
            )
            _audit(box.user_id, f"TUNNEL DICOBA ULANG percobaan={ke + 1}/{percobaan} (jaringan tersendat)")
            rc, out = await _run(
                _docker_argv("exec", "-d", box.container, "sh", "-c", cmd), timeout=30.0
            )
            if rc != 0:
                raise DevboxError(f"Gagal menjalankan tunnel: {out.strip()[:200]}")
        _audit(box.user_id, f"TUNNEL GAGAL total setelah {percobaan} percobaan (relay Microsoft tak terjangkau)")
        raise DevboxError(
            "Server kampus belum berhasil menjangkau layanan tunnel VS Code (Microsoft). "
            "Ini gangguan jaringan, bukan berkas Anda — coba nyalakan lagi sebentar lagi."
        )

    async def _tunggu_tunnel(self, box: Devbox) -> bool:
        """Tunggu URL tunnel muncul di log. False = layak dicoba ulang.

        Berhenti LEBIH CEPAT begitu log menunjukkan galat jaringan DAN prosesnya sudah
        mati: menunggu batas waktu penuh hanya membuat user menatap tombol menggantung.
        """
        deadline = time.time() + float(settings.DEVBOX_START_TIMEOUT_SECONDS)
        while time.time() < deadline:
            await asyncio.sleep(2.0)
            url = self._read_tunnel_url(box)
            if url:
                box.tunnel_url = url
                self._tunnel_phase(box, TUNNEL_RUNNING, "")
                box.last_active = time.time()
                logger.info("Devbox #%d siap: %s", box.user_id, url)
                _audit(box.user_id, f"SIAP url={url}")
                return True
            if self._log_galat_jaringan(box) and not await self._tunnel_running(box):
                logger.warning(
                    "Devbox #%d: tunnel gagal menjangkau relay Microsoft.", box.user_id
                )
                return False
        return False

    def _log_galat_jaringan(self, box: Devbox) -> bool:
        try:
            teks = box.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return False
        return bool(_NET_ERROR_RE.search(teks))

    # ---------- reaper ----------

    async def _forget(self, box: Devbox, message: str) -> None:
        """Lepas state + reservasi GPU + tutup job (TIDAK menghapus container)."""
        self._boxes.pop(box.user_id, None)
        reservations.release(f"devbox:{box.user_id}")
        if box._task is not None and not box._task.done():
            box._task.cancel()
        _audit(
            box.user_id,
            f"SESI SELESAI job={box.job_id if box.job_id is not None else '-'} "
            f"alasan={message or '-'} menyala={int(time.time() - box.created_at)}s "
            f"gpu_terpakai={box.gpu_seconds:.0f}s",
        )
        if box.job_id is not None:
            await _close_devbox_job(
                box.job_id, box.gpu_seconds if box.gpu_index is not None else None
            )
            box.job_id = None
        box.state = STATE_STOPPED
        box.message = message

    async def _cpu_percent(self, names: list[str]) -> dict[str, float]:
        metrics = await self._resource_stats(names)
        return {
            name: values["cpu_percent"]
            for name, values in metrics.items() if values["cpu_percent"] is not None
        }

    async def _resource_stats(self, names: list[str]) -> dict[str, dict[str, float | None]]:
        if not names:
            return {}
        rc, out = await _run(
            _docker_argv("stats", "--no-stream", "--format", "{{json .}}", *names),
            timeout=45.0,
        )
        if rc != 0:
            return {}
        result: dict[str, dict[str, float | None]] = {}
        for line in out.splitlines():
            try:
                row = json.loads(line)
            except (ValueError, TypeError):
                continue
            if isinstance(row, dict) and row.get("Name") in names:
                result[row["Name"]] = _parse_container_metrics(row)
        return result

    async def _sample_resources(
        self, boxes: list[Devbox], stats: dict[str, dict[str, float | None]],
    ) -> None:
        for box in boxes:
            if self._boxes.get(box.user_id) is not box or box.job_id is None:
                continue
            try:
                metrics = dict(stats.get(box.container, {}))
                if box.gpu_index is not None:
                    pids = await self._container_pids(box.container)
                    vram, utilization = await asyncio.to_thread(
                        gpu_svc.process_gpu_metrics, box.gpu_index, pids,
                    )
                    metrics["gpu_mem_used_mb"] = vram
                    metrics["gpu_util_percent"] = utilization
                    if vram is not None:
                        reservations.update_usage(f"devbox:{box.user_id}", vram)
                await _record_devbox_sample(box, metrics)
            except Exception as exc:
                logger.warning("Metrik Devbox #%d belum tersedia: %s", box.user_id, exc)

    def _log_touched(self, box: Devbox) -> bool:
        """True bila log tunnel berubah sejak cek terakhir (indikasi klien menyambung)."""
        try:
            mtime = box.log_path.stat().st_mtime
        except OSError:
            return False
        changed = mtime > box._log_mtime
        box._log_mtime = mtime
        return changed

    async def _client_connected(self, box: Devbox) -> bool | None:
        if ssh_sessions(box.user_id) > 0:
            return True
        rc, started = await _run(
            _docker_argv("inspect", "-f", "{{.State.StartedAt}}", box.container),
            timeout=30.0,
        )
        if rc != 0:
            return None
        try:
            stamp = re.sub(r"(\.\d{6})\d+", r"\1", started.strip().replace("Z", "+00:00"))
            started_at = dt.datetime.fromisoformat(stamp)
        except ValueError:
            return None
        return await asyncio.to_thread(
            _read_client_connection, box.user_id, started_at.timestamp()
        )

    async def _owner_online(self, user_id: int) -> bool:
        """Pemilik masih membuka ComputeHub (heartbeat baru)? Gagal membaca = False."""
        window = int(settings.DEVBOX_DISCONNECT_ONLINE_GRACE_SECONDS)
        if window <= 0:
            return False
        try:
            async with AsyncSessionLocal() as db:
                seen = await db.scalar(select(User.last_seen_at).where(User.id == int(user_id)))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Status online user #%d tak terbaca: %s", user_id, exc)
            return False
        return _baru_terlihat(seen, window)

    async def _read_holds(self, user_ids: list[int]) -> dict[int, float] | None:
        """Izin admin 'jalan terus' yang masih berlaku (uid -> epoch). None = DB gagal dibaca."""
        if not user_ids:
            return {}
        try:
            async with AsyncSessionLocal() as db:
                rows = (
                    await db.execute(
                        select(User.id, User.devbox_hold_until).where(
                            User.id.in_([int(u) for u in user_ids]),
                            User.devbox_hold_until.is_not(None),
                        )
                    )
                ).all()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Izin devbox tak terbaca: %s", exc)
            return None
        now = time.time()
        holds: dict[int, float] = {}
        for uid, until in rows:
            t = _epoch(until)
            if t is not None and t > now:
                holds[int(uid)] = t
        return holds

    async def _refresh_hold(
        self, box: Devbox, holds: dict[int, float] | None, now: float
    ) -> bool:
        """Selaraskan izin admin dari DB; True = penghentian otomatis ditunda.

        DB gagal dibaca (holds None) -> nilai di memori dipakai apa adanya, supaya
        gangguan sesaat tidak mematikan devbox yang sedang diizinkan.
        """
        sebelumnya = box.hold_until
        if holds is not None:
            box.hold_until = holds.get(box.user_id)
        izin = box.held(now)
        if izin:
            box._hold_ended = False
            sisa = (box.hold_until or now) - now
            warn = int(settings.DEVBOX_HOLD_WARN_SECONDS)
            if warn > 0 and sisa <= warn and not box._hold_warned:
                box._hold_warned = True
                _audit(box.user_id, f"PERINGATAN IZIN BERAKHIR sisa={int(sisa)}s (notifikasi dikirim)")
                await _kirim_notifikasi(
                    box.user_id,
                    "devbox_hold_ending",
                    "Izin devbox jalan terus segera berakhir",
                    f"Izin dari admin berakhir sekitar {max(1, int(sisa // 60))} menit lagi "
                    f"({_jam_lokal(box.hold_until or now)}). Setelah itu aturan biasa berlaku: "
                    "devbox berhenti bila VS Code terputus, menganggur, atau sudah melewati "
                    "batas umur. Simpan hasil pekerjaan Anda.",
                )
        elif sebelumnya is not None:
            _audit(box.user_id, "IZIN JALAN TERUS BERAKHIR -> aturan biasa berlaku lagi")
            self._end_hold(box, now)
        return izin

    @staticmethod
    def _end_hold(box: Devbox, now: float) -> None:
        # Hitungan menganggur dimulai dari sekarang (dengan peringatan seperti biasa),
        # bukan langsung dimatikan karena menganggur selama izin berlaku.
        box.hold_until = None
        box._hold_warned = False
        box._hold_ended = True
        box.last_active = now
        box.warned = False

    async def grant_hold(self, user_id: int, until: float | None, oleh: str) -> None:
        """Terapkan izin admin pada devbox yang sedang menyala + kabari pemiliknya.

        Nilai di DB sudah disimpan pemanggil; ini hanya menyegarkan memori agar
        berlaku seketika (tanpa menunggu siklus reaper berikutnya).
        """
        uid = int(user_id)
        box = self._boxes.get(uid)
        if until is None:
            if box is not None and box.hold_until is not None:
                self._end_hold(box, time.time())
            _audit(uid, f"IZIN JALAN TERUS DICABUT oleh {oleh}")
            await _kirim_notifikasi(
                uid,
                "devbox_hold",
                "Izin devbox jalan terus dicabut",
                "Admin mencabut izin devbox Anda untuk tetap menyala. Aturan biasa berlaku "
                "lagi: devbox berhenti bila VS Code terputus, menganggur, atau melewati batas umur.",
            )
            return
        if box is not None:
            box.hold_until = until
            box._hold_warned = False
            box._hold_ended = False
            box._disconnected_at = None
        _audit(uid, f"IZIN JALAN TERUS sampai {_jam_lokal(until)} oleh {oleh}")
        await _kirim_notifikasi(
            uid,
            "devbox_hold",
            "Devbox diizinkan tetap menyala",
            f"Admin mengizinkan devbox Anda tetap menyala sampai {_jam_lokal(until)}, walau "
            "VS Code atau laptop ditutup. Kuota GPU tetap berlaku. Setelah itu aturan biasa "
            "berlaku lagi.",
        )

    async def _reap_disconnected(
        self, box: Devbox, connected: bool | None, now: float, online: bool = False,
        izin: bool = False,
    ) -> bool:
        previous = box.client_connected
        box.client_connected = connected
        timeout = int(settings.DEVBOX_DISCONNECT_TIMEOUT_SECONDS)
        if connected is not False or timeout <= 0:
            if connected is True and previous is not True:
                _audit(box.user_id, "KLIEN VS CODE TERSAMBUNG (penghentian otomatis dibatalkan)")
            box._disconnected_at = None
            box._disconnect_held = False
            return False
        if izin:
            if previous is not False:
                _audit(box.user_id, "KLIEN VS CODE TERPUTUS, izin admin berlaku (penghentian ditahan)")
            box._disconnected_at = None
            box._disconnect_held = False
            return False
        if online:
            # Pemilik masih di ComputeHub (mis. sedang login GitHub di halaman Devbox):
            # jangan hitung mundur. Batas menganggur & umur maks tetap berlaku.
            if not box._disconnect_held:
                _audit(
                    box.user_id,
                    "KLIEN VS CODE TERPUTUS, pemilik masih membuka ComputeHub (penghentian ditahan)",
                )
            box._disconnect_held = True
            box._disconnected_at = None
            return False
        box._disconnect_held = False
        if box._disconnected_at is None:
            box._disconnected_at = now
            _audit(box.user_id, f"KLIEN VS CODE TERPUTUS jeda_penghentian={timeout}s")
            return False
        if now - box._disconnected_at < timeout:
            return False
        await self._stop_and_notify(
            box,
            "Devbox dihentikan (koneksi VS Code terputus)",
            f"Tidak ada koneksi VS Code selama sedikitnya {timeout} detik. "
            "Devbox dan program di dalamnya dihentikan agar sumber daya kembali tersedia. "
            "Berkas yang sudah disimpan tetap ada di Penyimpanan.",
        )
        return True

    async def _sweep_stale(self) -> None:
        """Hemat disk: buang container devbox lama & bundel server VS Code di HOME yang
        lama tak dipakai. Login di HOME disimpan selama akun ada & aktif; HOME akun yang
        dihapus / dinonaktifkan dibuang seluruhnya."""
        hari_c = int(settings.DEVBOX_CONTAINER_RETENTION_DAYS)
        hari_h = int(settings.DEVBOX_HOME_RETENTION_DAYS)
        batas_c = hari_c * 86400
        batas_h = hari_h * 86400
        now = time.time()

        if hari_c > 0:
            rc, out = await _run(
                _docker_argv(
                    "ps", "-a", "--filter", f"name=^{CONTAINER_PREFIX}",
                    "--filter", "status=exited", "--format", "{{.Names}}",
                )
            )
            if rc == 0:
                for name in [n.strip() for n in out.splitlines() if n.strip()]:
                    rc2, finished = await _run(
                        _docker_argv("inspect", "-f", "{{.State.FinishedAt}}", name)
                    )
                    if rc2 != 0:
                        continue
                    try:
                        selesai = dt.datetime.fromisoformat(
                            finished.strip().replace("Z", "+00:00")
                        ).timestamp()
                    except ValueError:
                        continue
                    if (now - selesai) > batas_c:
                        await _run(_docker_argv("rm", "-f", name))
                        logger.info("Devbox: container lama %s dihapus (hemat disk).", name)

        root = settings.devbox_home_root
        try:
            anak = list(root.iterdir()) if root.exists() else []
        except OSError:
            anak = []
        akun = await self._account_status() if anak else None
        for d in anak:
            if not d.is_dir() or not d.name.isdigit():
                continue
            uid = int(d.name)
            if uid in self._boxes:
                continue
            if akun is not None and not akun.get(uid, False):
                # Akun dihapus / dinonaktifkan -> seluruh HOME, termasuk login GitHub.
                if await self._is_container_running(container_name(uid)):
                    continue
                try:
                    await asyncio.to_thread(shutil.rmtree, d, True)
                    logger.info(
                        "Devbox: HOME user #%d dihapus (akun %s).",
                        uid, "nonaktif" if uid in akun else "sudah dihapus",
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Gagal menghapus HOME devbox #%d: %s", uid, exc)
                continue
            if hari_h <= 0 or (now - _home_last_used(uid, d)) <= batas_h:
                continue
            if await self._container_exists(container_name(uid)):
                continue  # container masih ada -> HOME-nya masih terpakai
            try:
                if await asyncio.to_thread(_prune_home, d):
                    logger.info(
                        "Devbox: server VS Code user #%d dibersihkan (lama tak dipakai; "
                        "login disimpan).", uid,
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Gagal membersihkan HOME devbox #%d: %s", uid, exc)

    async def _account_status(self) -> dict[int, bool] | None:
        """{user_id: is_active} semua akun. None bila gagal dibaca / kosong — pembersihan
        berbasis akun dilewati, jangan pernah menghapus login karena DB tak terjangkau."""
        try:
            async with AsyncSessionLocal() as db:
                rows = (await db.execute(select(User.id, User.is_active))).all()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Devbox: status akun tak terbaca, pembersihan HOME ditunda: %s", exc)
            return None
        return {int(uid): bool(aktif) for uid, aktif in rows} or None

    async def _container_pids(self, name: str) -> set[int]:
        """PID (namespace HOST) semua proses di dalam container.

        Memakai `docker top` — bukan pohon proses dari State.Pid — karena proses yang
        dijalankan lewat `docker exec` (termasuk tunnel & perintah pengguna) BUKAN anak
        dari PID utama container sehingga tak akan terjaring bila ditelusuri lewat induk.
        """
        rc, out = await _run(_docker_argv("top", name, "-eo", "pid"))
        if rc != 0:
            return set()
        pids: set[int] = set()
        for baris in out.splitlines():
            s = baris.strip()
            if s.isdigit():
                pids.add(int(s))
        return pids

    async def _gpu_busy(self, box: Devbox) -> bool:
        """True bila ada proses di dalam devbox yang benar-benar memakai GPU.

        Dipakai agar kuota GPU hanya berkurang saat komputasi berjalan. Mengetik,
        membaca kode, atau menjalankan perintah CPU tidak menyentuh GPU sehingga
        tidak memotong jatah harian pengguna.
        """
        if box.gpu_index is None:
            return False
        pids = await self._container_pids(box.container)
        if not pids:
            return False
        # Proses tanpa konteks CUDA tidak muncul di daftar pemakai memori GPU.
        return gpu_svc.gpu_process_memory_mb(box.gpu_index, pids) > 0.0

    async def _quota_habis(self, box: Devbox) -> bool:
        """True bila jatah GPU harian user sudah tercapai (termasuk pemakaian berjalan)."""
        if box.gpu_index is None:
            return False
        async with AsyncSessionLocal() as db:
            user = await db.get(User, box.user_id)
            if user is None or user.is_superadmin:
                return False
            eff = await user_policy_svc.effective(db, box.user_id)
            if eff.daily_gpu_seconds_quota <= 0:
                return False
            terpakai = await quota_svc.gpu_seconds_used(db, box.user_id)
        return (terpakai + box.gpu_seconds) >= eff.daily_gpu_seconds_quota

    async def _reap_loop(self) -> None:
        interval = max(10.0, float(settings.DEVBOX_SAMPLE_INTERVAL_SECONDS))
        while True:
            try:
                await asyncio.sleep(interval)
            except asyncio.CancelledError:
                break
            if self._stopping:
                break
            try:
                boxes = [b for b in self._boxes.values() if b.state == STATE_RUNNING]
                resource_stats = await self._resource_stats([box.container for box in boxes])
                await self._sample_resources(boxes, resource_stats)
                stats = {
                    name: values["cpu_percent"]
                    for name, values in resource_stats.items() if values["cpu_percent"] is not None
                }
                now = time.time()
                life = int(settings.DEVBOX_MAX_LIFETIME_SECONDS)
                warn = int(settings.DEVBOX_IDLE_WARN_SECONDS)

                # Devbox yang mandek sebelum siap (otorisasi tak pernah selesai / gagal)
                # tetap memegang container & slot -> bebaskan supaya antrian jalan.
                # Menunggu kode GitHub diberi waktu selama kodenya berlaku; mandek saat
                # menyala/galat tetap dibatasi ±7 menit agar GPU cepat kembali.
                batas_login = float(settings.DEVBOX_LOGIN_TIMEOUT_SECONDS) + 120.0
                batas_mulai = float(settings.DEVBOX_START_TIMEOUT_SECONDS) + 300.0
                for box in [
                    b
                    for b in self._boxes.values()
                    if b.state in (STATE_STARTING, STATE_NEEDS_LOGIN, STATE_ERROR)
                ]:
                    login = box.state == STATE_NEEDS_LOGIN
                    if (now - box.created_at) > (batas_login if login else batas_mulai):
                        logger.info(
                            "Devbox #%d tak kunjung siap (%s) -> dibebaskan.",
                            box.user_id,
                            box.state,
                        )
                        await self._stop_and_notify(
                            box,
                            "Devbox dibatalkan",
                            "Otorisasi tidak selesai tepat waktu sehingga devbox dilepas "
                            "agar bisa dipakai pengguna lain. Silakan mulai lagi."
                            if login else
                            "Devbox tidak kunjung siap sehingga dilepas agar bisa dipakai "
                            "pengguna lain. Silakan nyalakan lagi.",
                        )

                # Kuota GPU dihitung untuk SEMUA devbox yang memegang GPU (termasuk yang
                # masih menunggu otorisasi), karena GPU sudah dipesan atas nama mereka.
                # Yang ditambahkan hanya detik saat GPU BENAR-BENAR dipakai.
                for box in [
                    b
                    for b in self._boxes.values()
                    if b.gpu_index is not None
                    and b.state in (STATE_RUNNING, STATE_STARTING, STATE_NEEDS_LOGIN)
                ]:
                    if not await self._gpu_busy(box):
                        continue
                    box.gpu_seconds += interval
                    if await self._quota_habis(box):
                        logger.info("Devbox #%d kuota GPU habis -> dihentikan.", box.user_id)
                        await self._stop_and_notify(
                            box,
                            "Kuota GPU harian habis",
                            "Devbox dihentikan karena jatah GPU harian Anda sudah terpakai. "
                            "Kuota penuh lagi besok. Berkas Anda aman di Penyimpanan.",
                        )

                holds = await self._read_holds([b.user_id for b in boxes])
                for box in boxes:
                    if self._boxes.get(box.user_id) is not box:
                        continue
                    if not await self._is_container_running(box.container):
                        await self._forget(box, "Container berhenti di luar aplikasi.")
                        continue
                    # Proses serve-web mati (mis. crash) sementara container hidup ->
                    # nyalakan ulang di latar; IDE user kembali tanpa nyala ulang devbox.
                    if (
                        web_enabled()
                        and box.web_ready
                        and (box._task is None or box._task.done())
                        and not await self._web_running(box)
                    ):
                        box.web_ready = False
                        _audit(box.user_id, "WEB MATI terdeteksi -> dinyalakan ulang")
                        box._task = asyncio.create_task(self._relaunch_web(box))
                    # sshd mati (mis. dibunuh user) -> hidupkan lagi supaya Remote-SSH pulih.
                    elif (
                        ssh_enabled()
                        and box.ssh_ready
                        and (box._task is None or box._task.done())
                        and not await self._ssh_running(box)
                    ):
                        box.ssh_ready = False
                        _audit(box.user_id, "SSH MATI terdeteksi -> dinyalakan ulang")
                        box._task = asyncio.create_task(self._launch_ssh(box))
                    # Ambang "sibuk" dilonggarkan saat klien VS Code tersambung supaya
                    # pengguna yang sedang MEMBACA kode tidak dikira menganggur.
                    izin = await self._refresh_hold(box, holds, now)
                    tersambung = await self._client_connected(box)
                    online = (
                        tersambung is False and not izin and await self._owner_online(box.user_id)
                    )
                    if await self._reap_disconnected(box, tersambung, time.time(), online, izin):
                        continue
                    ambang = (
                        float(settings.DEVBOX_BUSY_CPU_CONNECTED_PERCENT)
                        if tersambung
                        else float(settings.DEVBOX_BUSY_CPU_PERCENT)
                    )
                    if stats.get(box.container, 0.0) >= ambang or self._log_touched(box):
                        box.last_active = now
                        box.warned = False
                    if izin:
                        # Izin admin: umur maks & menganggur ditunda (kuota GPU di atas tetap).
                        continue
                    if life > 0 and (now - box.created_at) > life:
                        logger.info("Devbox #%d melewati umur maks -> dimatikan.", box.user_id)
                        await self._stop_and_notify(
                            box,
                            "Devbox dihentikan (batas waktu)",
                            (
                                "Izin admin untuk tetap menyala sudah berakhir dan devbox Anda "
                                "sudah melewati batas umur maksimum. "
                                if box._hold_ended
                                else "Devbox Anda sudah menyala melewati batas maksimum. "
                            )
                            + "Berkas Anda aman di Penyimpanan — silakan nyalakan lagi bila "
                            "masih diperlukan.",
                        )
                        continue
                    timeout = box.idle_timeout
                    if timeout <= 0:
                        continue
                    menganggur = now - box.last_active
                    if menganggur > timeout:
                        logger.info("Devbox #%d menganggur -> dimatikan.", box.user_id)
                        await self._stop_and_notify(
                            box,
                            "Devbox dihentikan (tidak aktif)",
                            "Devbox Anda dimatikan karena lama tidak dipakai agar sumber daya "
                            "bisa dipakai pengguna lain. Berkas Anda aman di Penyimpanan.",
                        )
                    elif warn > 0 and not box.warned and menganggur > (timeout - warn):
                        box.warned = True
                        sisa = max(1, int((timeout - menganggur) // 60))
                        _audit(
                            box.user_id,
                            f"PERINGATAN IDLE menganggur={int(menganggur)}s batas={timeout}s "
                            "(notifikasi dikirim)",
                        )
                        await _kirim_notifikasi(
                            box.user_id,
                            "devbox_idle_warning",
                            "Devbox akan dimatikan sebentar lagi",
                            f"Tidak ada aktivitas terdeteksi. Devbox dimatikan dalam sekitar "
                            f"{sisa} menit. Kembali ke VS Code Anda untuk membatalkannya.",
                        )

                self._expire_tickets(now)
                self._promote()

                # Selaraskan catatan job dgn devbox yang benar-benar hidup. Tanpa ini,
                # job devbox yatim (container hilang di luar aplikasi) akan menggantung
                # 'running' selamanya dan mengunci batas sesi paralel pemiliknya --
                # scheduler sengaja TIDAK menyentuh job devbox.
                await _adopt_jobs(self._boxes)

                # Pembersihan disk cukup sekali per jam (operasi docker/berkas mahal).
                if (now - self._last_sweep) > 3600:
                    self._last_sweep = now
                    await self._sweep_stale()
            except asyncio.CancelledError:
                break
            except Exception as exc:  # noqa: BLE001
                logger.warning("Devbox reaper error: %s", exc)

    async def _stop_and_notify(self, box: Devbox, judul: str, isi: str) -> None:
        uid = box.user_id
        await self.shutdown_user(uid, alasan=f"oleh sistem: {judul}")
        await _kirim_notifikasi(uid, "devbox_stopped", judul, isi)


devbox_manager = DevboxManager()
