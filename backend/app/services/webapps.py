"""Hosting Web pengguna ("Web Saya") — siklus hidup container per web.

Rancangan: docs/RENCANA-HOSTING-WEB.md. Ringkas:
  - Satu web = container `ch-web-<id>` (Node/Python/statis, TANPA GPU) di jaringan Docker
    pribadinya `ch-web-<id>` (bridge `chweb<id>`), alias "app".
  - Akses jaringan kampus: port tetap dari WEB_PORT_MIN..MAX, dipublikasikan HANYA di
    WEB_LAN_BIND_IP. Domain sendiri: sidecar `ch-web-<id>-tunnel` (cloudflared, token
    milik pengguna) -> `http://app:<port>`.
  - Lalu lintas KELUAR disaring skrip host `ch-web-firewall` (fail-closed: web tidak
    dinyalakan bila penyaringan belum aktif).
  - Restart policy Docker = "no": penyalaan saat boot & setelah crash diatur supervisor
    ini (backend baru jalan setelah NFS siap -> web tak pernah melihat folder kosong).
    Restart backend TIDAK mematikan web.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import os
import re
import shlex
import socket
import time
import uuid
from pathlib import Path

from sqlalchemy import select

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.logging import get_logger
from app.models.notification import Notification
from app.models.user import User, UserRole
from app.models.web_app import (
    RUN_DEPLOYING,
    RUN_ERROR,
    RUN_RUNNING,
    RUN_STOPPED,
    RUNTIMES,
    STATUS_APPROVED,
    STATUS_EXPIRED,
    WebApp,
)
from app.services import policy as policy_svc
from app.services import provision, web_secrets
from app.services import workspace as workspace_svc

logger = get_logger(__name__)

LABEL = "computehub.web"
SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?$")
ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
RESERVED_ENV = {"PORT", "HOME", "PATH", "HOSTNAME"}
MAX_ENV_VARS = 50
MAX_ENV_VALUE = 4096
MAX_CMD = 2000
_FW_CSV_RE = re.compile(r"^(-|[0-9]{1,9}(,[0-9]{1,9}){0,499})$")
FW_RESYNC_SECONDS = 600

# Perintah bawaan per runtime (bisa diubah pemilik). Web WAJIB mendengar di $PORT.
RUNTIME_DEFAULTS: dict[str, dict] = {
    "node": {
        "label": "Node.js 22",
        "install_cmd": "npm install --omit=dev",
        "start_cmd": "npm start",
        "app_port": 8080,
    },
    "python": {
        "label": "Python 3.12",
        "install_cmd": (
            "python -m venv .venv && .venv/bin/pip install --no-cache-dir -r requirements.txt"
        ),
        "start_cmd": ".venv/bin/python app.py",
        "app_port": 8080,
    },
    "static": {
        "label": "Situs statis (HTML/CSS/JS)",
        "install_cmd": "",
        "start_cmd": "",
        "app_port": 8080,
    },
}

# Ketentuan pemakaian (ditampilkan & wajib disetujui saat mengajukan).
TERMS_VERSION = "2026-12-10"
TERMS: list[str] = [
    "Web dipakai untuk kegiatan akademik/riset atau proyek yang sah. Admin dapat menolak, "
    "menangguhkan, atau menghentikan web yang melanggar, tanpa pemberitahuan lebih dulu bila mendesak.",
    "Dilarang: penambangan kripto; phishing, penipuan, malware; konten melanggar hukum atau hak "
    "cipta; spam/kirim email massal; proxy/VPN/tor; torrent; memindai atau menyerang jaringan "
    "kampus maupun pihak lain; menjual akses server ke pihak lain.",
    "Sumber daya mengikuti kebijakan akun (jumlah web, CPU, RAM, masa berlaku). Web tidak memakai "
    "GPU. Berkas web memakai kuota Penyimpanan Anda.",
    "Data pribadi pengunjung menjadi tanggung jawab pemilik web; simpan seperlunya dan lindungi "
    "dengan login bila perlu. Web di jaringan kampus bisa dibuka siapa pun di jaringan kampus.",
    "Tanpa jaminan ketersediaan: web berhenti saat server dipelihara, di-reboot, atau listrik "
    "padam, lalu menyala lagi sendiri setelah server normal.",
    "Web tidak bisa menghubungi jaringan kampus atau layanan internal server, kecuali diizinkan "
    "admin. Akses ke internet tetap tersedia.",
    "Token dan variabel rahasia disimpan terenkripsi; pemilik tetap bertanggung jawab merotasinya "
    "bila bocor. Domain sepenuhnya urusan pemilik (biaya, DNS, akun Cloudflare).",
    "Aktivitas web (penyalaan, deploy, pemakaian sumber daya) dicatat untuk keamanan dan audit.",
]


class WebError(Exception):
    """Kesalahan yang aman ditampilkan ke pengguna."""


# ------------------------------------------------------------------ nama & util

def container_name(app_id: int) -> str:
    return f"ch-web-{int(app_id)}"


def tunnel_name(app_id: int) -> str:
    return f"ch-web-{int(app_id)}-tunnel"


def install_name(app_id: int) -> str:
    return f"ch-web-{int(app_id)}-install"


def network_name(app_id: int) -> str:
    return f"ch-web-{int(app_id)}"


def bridge_name(app_id: int) -> str:
    return f"chweb{int(app_id)}"


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:40].strip("-")
    return s or "web"


def lan_available() -> bool:
    return bool((settings.WEB_LAN_BIND_IP or "").strip())


def lan_host() -> str:
    return (settings.WEB_LAN_HOST or settings.WEB_LAN_BIND_IP or "").strip()


def lan_url(app: WebApp) -> str:
    if app.lan_enabled and app.lan_port and lan_available():
        return f"http://{lan_host()}:{app.lan_port}"
    return ""


def runtime_image(runtime: str) -> str:
    return {
        "node": settings.WEB_IMAGE_NODE,
        "python": settings.WEB_IMAGE_PYTHON,
        "static": settings.WEB_IMAGE_STATIC,
    }[runtime]


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _aware(value: dt.datetime | None) -> dt.datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=dt.timezone.utc)
    return value


def validate_source_dir(user_id: int, rel: str) -> str:
    """Folder sumber relatif & di DALAM ruang kerja pemilik (bukan akarnya)."""
    rel = (rel or "").strip().strip("/")
    if not rel or rel.startswith((".", "~")) or "\\" in rel or len(rel) > 255:
        raise WebError("Folder sumber tidak sah.")
    parts = [p for p in rel.split("/") if p]
    if any(p in (".", "..") or p.startswith(".") for p in parts):
        raise WebError("Folder sumber tidak boleh berisi '..' atau folder tersembunyi.")
    try:
        workspace_svc._safe(user_id, rel)
    except ValueError as exc:
        raise WebError("Folder sumber harus di dalam Penyimpanan Anda.") from exc
    return "/".join(parts)


def host_dir(app: WebApp) -> Path:
    return workspace_svc._safe(app.user_id, app.source_dir)


def validate_cmd(cmd: str, field: str) -> str:
    cmd = (cmd or "").strip()
    if len(cmd) > MAX_CMD or "\x00" in cmd:
        raise WebError(f"{field} terlalu panjang atau tidak sah.")
    return cmd


def validate_env(changes: dict[str, str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in (changes or {}).items():
        if not ENV_KEY_RE.match(str(key)) or key.upper() in RESERVED_ENV:
            raise WebError(f"Nama variabel tidak sah: {key}")
        value = str(value)
        if len(value) > MAX_ENV_VALUE or "\n" in value or "\r" in value or "\x00" in value:
            raise WebError(f"Nilai variabel {key} terlalu panjang atau berisi baris baru.")
        out[str(key)] = value
    return out


# ------------------------------------------------------------- argumen docker

def _docker(*args: str) -> list[str]:
    return [*shlex.split(settings.DOCKER_CMD), *args]


def _log_argv() -> list[str]:
    return ["--log-driver", "json-file", "--log-opt", "max-size=10m", "--log-opt", "max-file=3"]


def _limit_argv(cpu: float, ram_mb: float, pids: int) -> list[str]:
    args: list[str] = []
    if cpu and cpu > 0:
        args += ["--cpus", f"{float(cpu):g}"]
    if ram_mb and ram_mb > 0:
        mem = f"{int(ram_mb)}m"
        args += ["--memory", mem, "--memory-swap", mem]
    if pids > 0:
        args += ["--pids-limit", str(int(pids))]
    return args


def network_create_argv(app_id: int) -> list[str]:
    args = [
        "network", "create", "--driver", "bridge",
        "-o", f"com.docker.network.bridge.name={bridge_name(app_id)}",
        "--label", f"{LABEL}={int(app_id)}",
    ]
    if settings.WEB_NETWORK_MTU > 0:
        args += ["-o", f"com.docker.network.driver.mtu={int(settings.WEB_NETWORK_MTU)}"]
    return _docker(*args, network_name(app_id))


def _common_argv(app: WebApp, src: Path, tmpfs_mb: int) -> list[str]:
    return [
        "--network", network_name(app.id),
        "-w", "/app",
        "-v", f"{src}:/app",
        "--read-only",
        "--tmpfs", f"/tmp:rw,nosuid,nodev,size={int(tmpfs_mb)}m",
        "-e", "HOME=/tmp",
        "-e", f"PORT={int(app.app_port)}",
        "-e", "PYTHONUNBUFFERED=1",
        "--label", f"{LABEL}={app.id}",
        "--label", f"{LABEL}.owner={app.user_id}",
        *provision.hardening_argv(),
        *_limit_argv(app.cpu, app.ram_mb, settings.WEB_PIDS_LIMIT),
    ]


def app_run_argv(app: WebApp, src: Path, env_file: str | None, lan_ip: str) -> list[str]:
    args = [
        "run", "-d", "--name", container_name(app.id),
        "--hostname", f"web-{app.id}",
        "--network-alias", "app",
        "--restart", "no", "--init",
        *_log_argv(),
        *_common_argv(app, src, settings.WEB_TMPFS_MB),
    ]
    if env_file:
        args += ["--env-file", env_file]
    if app.lan_enabled and app.lan_port and lan_ip:
        args += ["-p", f"{lan_ip}:{int(app.lan_port)}:{int(app.app_port)}"]
    image = runtime_image(app.runtime)
    if app.runtime == "static":
        args += [
            "-e", "XDG_CONFIG_HOME=/tmp/caddy", "-e", "XDG_DATA_HOME=/tmp/caddy",
            image, "caddy", "file-server", "--root", "/app", "--listen", f":{int(app.app_port)}",
        ]
    else:
        args += ["--entrypoint", "/bin/sh", image, "-c", app.start_cmd]
    return _docker(*args)


def install_run_argv(app: WebApp, src: Path, env_file: str | None) -> list[str]:
    args = [
        "run", "--rm", "--name", install_name(app.id),
        *_common_argv(app, src, max(1024, settings.WEB_TMPFS_MB)),
    ]
    if env_file:
        args += ["--env-file", env_file]
    args += ["--entrypoint", "/bin/sh", runtime_image(app.runtime), "-c", app.install_cmd]
    return _docker(*args)


def tunnel_run_argv(app: WebApp, token_file: str) -> list[str]:
    return _docker(
        "run", "-d", "--name", tunnel_name(app.id),
        "--hostname", f"web-{app.id}-tunnel",
        "--network", network_name(app.id),
        "--restart", "no",
        *_log_argv(),
        "--read-only", "--tmpfs", "/tmp:rw,nosuid,nodev,size=16m",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        *_limit_argv(0.25, 128, 64),
        "--label", f"{LABEL}={app.id}",
        "--label", f"{LABEL}.owner={app.user_id}",
        "--env-file", token_file,
        settings.WEB_IMAGE_TUNNEL, "tunnel", "run",
    )


# ------------------------------------------------------------------ firewall

def firewall_host_cmd(allow_lan: bool, exceptions: list[int]) -> list[str]:
    csv = ",".join(str(int(i)) for i in sorted(set(exceptions))) or "-"
    return [settings.WEB_FIREWALL_SCRIPT, "sync", "1" if allow_lan else "0", csv]


def firewall_cmd_allowed(host_cmd: list[str]) -> bool:
    """Daftar-putih ketat: hanya `<skrip> sync <0|1> <csv>` atau `<skrip> status`."""
    script = settings.WEB_FIREWALL_SCRIPT
    if not script or not host_cmd or host_cmd[0] != script:
        return False
    if host_cmd[1:] == ["status"]:
        return True
    return (
        len(host_cmd) == 4
        and host_cmd[1] == "sync"
        and host_cmd[2] in ("0", "1")
        and bool(_FW_CSV_RE.match(host_cmd[3]))
    )


def firewall_helper_argv(name: str, host_cmd: list[str]) -> list[str]:
    """Jalankan skrip firewall di HOST (namespace mount+jaringan PID 1) lewat nsenter.
    Pola sama dengan linux_limits; tambahan -n + NET_ADMIN/NET_RAW untuk iptables."""
    return _docker(
        "run", "--rm", "--pull=never", "--name", name,
        "--label", "computehub.helper=web-firewall",
        "--network", "none", "--pid=host", "--read-only", "--user", "0:0",
        "--cap-drop", "ALL",
        "--cap-add", "SYS_ADMIN", "--cap-add", "SYS_PTRACE", "--cap-add", "SYS_CHROOT",
        "--cap-add", "NET_ADMIN", "--cap-add", "NET_RAW",
        "--security-opt", "no-new-privileges", "--security-opt", "apparmor=unconfined",
        "--pids-limit", "32", "--memory", "64m", "--cpus", "0.25",
        "--entrypoint", "nsenter", settings.DISK_SCAN_IMAGE,
        "-t", "1", "-m", "-u", "-i", "-n", "--", *host_cmd,
    )


# ------------------------------------------------------------------ eksekusi

async def _run(argv: list[str], timeout: float | None = None) -> tuple[int, str]:
    """Jalankan perintah TANPA shell. (rc, output gabungan). Tidak melempar."""
    limit = timeout if timeout is not None else settings.DOCKER_CMD_TIMEOUT_SECONDS
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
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
        await proc.wait()
        return 124, "Waktu habis."
    return (proc.returncode or 0), (out or b"").decode("utf-8", "replace")


def _web_dir(app_id: int) -> Path:
    """Jejak per web (ikut backup: backup.sh memungut session.log di bawah _jobs)."""
    return settings.jobs_path / "_web" / str(int(app_id))


def event(app_id: int, text: str) -> None:
    try:
        d = _web_dir(app_id)
        d.mkdir(parents=True, exist_ok=True)
        stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(d / "session.log", "a", encoding="utf-8") as f:
            f.write(f"[{stamp}] {text}\n")
    except Exception:  # noqa: BLE001
        pass


def _write_secret_file(app_id: int, name: str, lines: list[str]) -> str:
    d = _web_dir(app_id)
    d.mkdir(parents=True, exist_ok=True)
    path = d / f".{name}-{uuid.uuid4().hex[:8]}"
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(fd, ("\n".join(lines) + "\n").encode("utf-8"))
    finally:
        os.close(fd)
    return str(path)


def _remove(path: str | None) -> None:
    if path:
        try:
            os.unlink(path)
        except OSError:
            pass


def port_free(ip: str, port: int) -> bool:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind((ip or "0.0.0.0", int(port)))
        return True
    except OSError:
        return False


async def allocate_port(session) -> int:
    used = {
        p for p in (await session.scalars(
            select(WebApp.lan_port).where(WebApp.lan_port.is_not(None))
        )).all()
    }
    ip = (settings.WEB_LAN_BIND_IP or "").strip()
    for port in range(int(settings.WEB_PORT_MIN), int(settings.WEB_PORT_MAX) + 1):
        if port not in used and port_free(ip, port):
            return port
    raise WebError("Port jaringan kampus untuk web sudah habis. Hubungi admin.")


async def notify(user_id: int, title: str, body: str, link: str = "/web") -> None:
    try:
        async with AsyncSessionLocal() as db:
            db.add(Notification(
                user_id=int(user_id), type="web_app", title=title[:200], body=body[:400], link=link,
            ))
            await db.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Notifikasi web user #%s gagal: %s", user_id, exc)


async def notify_admins(title: str, body: str) -> None:
    try:
        async with AsyncSessionLocal() as db:
            ids = (await db.scalars(
                select(User.id).where(User.role == UserRole.admin, User.is_active.is_(True))
            )).all()
            for uid in ids:
                db.add(Notification(
                    user_id=uid, type="web_app_admin", title=title[:200], body=body[:400],
                    link="/admin/web",
                ))
            await db.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Notifikasi admin web gagal: %s", exc)


def info(app: WebApp, owner: User | None = None, stats: dict | None = None) -> dict:
    env = web_secrets.decrypt_env(app.env_enc)
    data = {
        "id": app.id,
        "user_id": app.user_id,
        "name": app.name,
        "slug": app.slug,
        "description": app.description,
        "runtime": app.runtime,
        "source_dir": app.source_dir,
        "install_cmd": app.install_cmd,
        "start_cmd": app.start_cmd,
        "app_port": app.app_port,
        "lan_enabled": app.lan_enabled,
        "lan_port": app.lan_port,
        "lan_url": lan_url(app),
        "tunnel_enabled": app.tunnel_enabled,
        "tunnel_configured": bool(web_secrets.decrypt(app.tunnel_token_enc)),
        "tunnel_service": f"http://app:{int(app.app_port)}",
        "env_keys": sorted(env),
        "cpu": app.cpu,
        "ram_mb": app.ram_mb,
        "allow_lan_egress": app.allow_lan_egress,
        "status": app.status,
        "run_state": app.run_state,
        "want_running": app.want_running,
        "admin_note": app.admin_note,
        "last_error": app.last_error,
        "approved_at": _iso(app.approved_at),
        "expires_at": _iso(app.expires_at),
        "extension_requested_at": _iso(app.extension_requested_at),
        "last_deploy_at": _iso(app.last_deploy_at),
        "created_at": _iso(app.created_at),
        "stats": stats,
    }
    if owner is not None:
        data["owner"] = {
            "id": owner.id, "name": owner.name, "username": owner.username,
            "email": owner.email, "role": owner.role.value,
        }
    return data


def _iso(value: dt.datetime | None) -> str | None:
    value = _aware(value)
    return value.isoformat() if value else None


# ------------------------------------------------------------------ manager

class WebAppManager:
    def __init__(self) -> None:
        self._tasks: dict[int, asyncio.Task] = {}
        self._restarts: dict[int, list[float]] = {}
        self._crash_notified: set[int] = set()
        self._loop: asyncio.Task | None = None
        self._stopping = False
        self.fw_ok = False
        self.fw_message = "Belum disinkronkan."
        self._fw_synced_at = 0.0
        self._fw_lock = asyncio.Lock()

    # ---------- daur hidup layanan ----------

    async def start(self) -> None:
        if not settings.WEB_ENABLED:
            logger.info("Hosting Web nonaktif (WEB_ENABLED=false).")
            return
        self._stopping = False
        self._loop = asyncio.create_task(self._run_loop())

    async def stop(self) -> None:
        """Hentikan supervisor saja; container web DIBIARKAN berjalan."""
        self._stopping = True
        if self._loop is not None:
            self._loop.cancel()
            try:
                await self._loop
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        for task in list(self._tasks.values()):
            task.cancel()

    async def _run_loop(self) -> None:
        try:
            await self.sync_firewall()
            await self._boot_start()
        except asyncio.CancelledError:
            return
        except Exception as exc:  # noqa: BLE001
            logger.warning("Penyalaan awal web gagal: %s", exc)
        interval = max(10.0, float(settings.WEB_SUPERVISE_INTERVAL_SECONDS))
        while not self._stopping:
            try:
                await asyncio.sleep(interval)
                if time.time() - self._fw_synced_at > FW_RESYNC_SECONDS:
                    await self.sync_firewall()
                await self.supervise()
            except asyncio.CancelledError:
                break
            except Exception as exc:  # noqa: BLE001
                logger.warning("Supervisor web error: %s", exc)

    # ---------- firewall ----------

    async def sync_firewall(self) -> bool:
        async with self._fw_lock:
            if not settings.WEB_FIREWALL_SCRIPT:
                self.fw_ok, self.fw_message = False, "Skrip penyaringan tidak diatur."
                return False
            try:
                async with AsyncSessionLocal() as db:
                    ids = list((await db.scalars(
                        select(WebApp.id).where(
                            WebApp.allow_lan_egress.is_(True), WebApp.status == STATUS_APPROVED,
                        )
                    )).all())
            except Exception as exc:  # noqa: BLE001
                self.fw_ok, self.fw_message = False, f"Database tak terbaca: {exc}"
                return False
            host_cmd = firewall_host_cmd(policy_svc.get().web_allow_lan_egress, ids)
            rc, out = await self._run_host(host_cmd)
            self._fw_synced_at = time.time()
            self.fw_ok = rc == 0
            self.fw_message = (out.strip().splitlines() or [""])[-1][:300]
            if not self.fw_ok:
                logger.warning("Sinkron firewall web gagal (rc=%s): %s", rc, out.strip()[:300])
            return self.fw_ok

    async def _run_host(self, host_cmd: list[str]) -> tuple[int, str]:
        if not firewall_cmd_allowed(host_cmd):
            return 126, "Perintah firewall ditolak (tidak sesuai daftar putih)."
        if Path("/.dockerenv").exists():
            name = f"ch-web-fw-{uuid.uuid4().hex[:12]}"
            rc, out = await _run(firewall_helper_argv(name, host_cmd), timeout=30)
            if rc == 124:
                await _run(_docker("rm", "-f", name))
            return rc, out
        return await _run(["sudo", "-n", *host_cmd], timeout=30)

    # ---------- aksi ----------

    def busy(self, app_id: int) -> bool:
        task = self._tasks.get(int(app_id))
        return task is not None and not task.done()

    def deploy(self, app_id: int, install: bool = True) -> None:
        app_id = int(app_id)
        if self.busy(app_id):
            raise WebError("Web sedang diproses. Tunggu sampai selesai.")
        self._restarts.pop(app_id, None)
        self._crash_notified.discard(app_id)
        task = asyncio.create_task(self._deploy(app_id, install=install, reason="pemilik"))
        self._tasks[app_id] = task

    async def stop_app(self, app_id: int, *, want_running: bool = False, note: str = "") -> None:
        app_id = int(app_id)
        task = self._tasks.pop(app_id, None)
        if task is not None and not task.done():
            task.cancel()
        await _run(_docker("rm", "-f", install_name(app_id)))
        await _run(_docker("rm", "-f", container_name(app_id), tunnel_name(app_id)))
        async with AsyncSessionLocal() as db:
            app = await db.get(WebApp, app_id)
            if app is not None:
                app.run_state = RUN_STOPPED
                app.want_running = want_running
                if note:
                    app.last_error = note
                await db.commit()
        event(app_id, f"DIHENTIKAN {note}".strip())

    async def remove_app(self, app_id: int) -> None:
        await self.stop_app(app_id)
        await _run(_docker("network", "rm", network_name(app_id)))
        event(app_id, "DIHAPUS")

    async def apply_limits(self, app: WebApp) -> None:
        """Ubah CPU/RAM web yang sedang berjalan tanpa restart (best-effort)."""
        args = _limit_argv(app.cpu, app.ram_mb, 0)
        if args:
            await _run(_docker("update", *args, container_name(app.id)))

    async def logs(self, app_id: int, tail: int = 300) -> dict:
        tail = max(10, min(int(tail), 2000))
        rc, app_log = await _run(_docker("logs", "--tail", str(tail), "--timestamps",
                                         container_name(app_id)))
        rc2, tun_log = await _run(_docker("logs", "--tail", "100", "--timestamps",
                                          tunnel_name(app_id)))
        install_log = ""
        try:
            p = _web_dir(app_id) / "install.log"
            if p.exists():
                install_log = p.read_text(encoding="utf-8", errors="replace")[-40000:]
        except OSError:
            pass
        return {
            "app": app_log if rc == 0 else "",
            "tunnel": tun_log if rc2 == 0 else "",
            "install": install_log,
        }

    async def stats(self, app_ids: list[int]) -> dict[int, dict]:
        names = [container_name(i) for i in app_ids]
        if not names:
            return {}
        rc, out = await _run(_docker(
            "stats", "--no-stream", "--format", "{{.Name}}|{{.CPUPerc}}|{{.MemUsage}}", *names,
        ), timeout=20)
        result: dict[int, dict] = {}
        for line in out.splitlines() if rc == 0 else []:
            parts = line.strip().split("|")
            if len(parts) != 3 or not parts[0].startswith("ch-web-"):
                continue
            try:
                app_id = int(parts[0][len("ch-web-"):])
            except ValueError:
                continue
            result[app_id] = {"cpu": parts[1], "mem": parts[2]}
        return result

    # ---------- inti deploy ----------

    async def _set(self, app_id: int, **fields) -> WebApp | None:
        async with AsyncSessionLocal() as db:
            app = await db.get(WebApp, app_id)
            if app is None:
                return None
            for k, v in fields.items():
                setattr(app, k, v)
            await db.commit()
            await db.refresh(app)
            return app

    async def _fail(self, app_id: int, message: str, notify_owner: bool = True) -> None:
        app = await self._set(app_id, run_state=RUN_ERROR, last_error=message[:2000])
        event(app_id, f"GAGAL {message[:300]}")
        if app is not None and notify_owner:
            await notify(app.user_id, f"Web \u201c{app.name}\u201d gagal dijalankan", message[:380])

    async def _ensure_image(self, image: str) -> bool:
        rc, _ = await _run(_docker("image", "inspect", image))
        if rc == 0:
            return True
        rc, out = await _run(_docker("pull", image), timeout=settings.WEB_PULL_TIMEOUT_SECONDS)
        if rc != 0:
            logger.warning("Tarik image %s gagal: %s", image, out.strip()[-300:])
        return rc == 0

    async def _ensure_network(self, app_id: int) -> bool:
        rc, _ = await _run(_docker("network", "inspect", network_name(app_id)))
        if rc == 0:
            return True
        rc, out = await _run(network_create_argv(app_id))
        if rc != 0:
            logger.warning("Buat jaringan web #%d gagal: %s", app_id, out.strip()[:300])
        return rc == 0

    async def _deploy(self, app_id: int, *, install: bool, reason: str) -> None:
        env_file = token_file = None
        try:
            async with AsyncSessionLocal() as db:
                app = await db.get(WebApp, app_id)
                owner = await db.get(User, app.user_id) if app is not None else None
            if app is None:
                return
            if app.status != STATUS_APPROVED:
                await self._fail(app_id, "Web belum disetujui atau sedang ditangguhkan.")
                return
            if owner is None or not owner.is_active:
                await self._fail(app_id, "Akun pemilik tidak aktif.", notify_owner=False)
                return
            exp = _aware(app.expires_at)
            if exp is not None and exp <= _now():
                await self._fail(app_id, "Masa berlaku web sudah habis. Minta perpanjangan.")
                return
            if app.runtime not in RUNTIMES:
                await self._fail(app_id, "Jenis web tidak dikenal.")
                return
            if app.runtime != "static" and not app.start_cmd.strip():
                await self._fail(app_id, "Perintah jalan masih kosong.")
                return
            app = await self._set(app_id, run_state=RUN_DEPLOYING, want_running=True,
                                  last_error="")
            event(app_id, f"MULAI {'deploy' if install else 'nyala'} oleh {reason}")
            if not self.fw_ok and not await self.sync_firewall():
                await self._fail(
                    app_id,
                    "Penyaringan jaringan server belum aktif, jadi web belum boleh dinyalakan. "
                    "Admin sudah diberi tahu.",
                )
                await notify_admins(
                    "Penyaringan jaringan Web Saya belum aktif",
                    f"Web #{app_id} tertahan. Pesan: {self.fw_message}",
                )
                return
            src = host_dir(app)
            await asyncio.to_thread(src.mkdir, parents=True, exist_ok=True)
            images = [runtime_image(app.runtime)]
            token = web_secrets.decrypt(app.tunnel_token_enc) if app.tunnel_enabled else ""
            if token:
                images.append(settings.WEB_IMAGE_TUNNEL)
            for image in images:
                if not await self._ensure_image(image):
                    await self._fail(app_id, f"Image {image} tidak bisa diunduh. Coba lagi nanti.")
                    return
            if not await self._ensure_network(app_id):
                await self._fail(app_id, "Jaringan web tidak bisa dibuat.")
                return
            env = web_secrets.decrypt_env(app.env_enc)
            if env:
                env_file = _write_secret_file(app_id, "env", [f"{k}={v}" for k, v in env.items()])

            if install and app.install_cmd.strip():
                await _run(_docker("rm", "-f", install_name(app_id)))
                event(app_id, "INSTALASI dimulai")
                rc, out = await _run(
                    install_run_argv(app, src, env_file),
                    timeout=settings.WEB_INSTALL_TIMEOUT_SECONDS,
                )
                try:
                    (_web_dir(app_id) / "install.log").write_text(out[-200_000:], encoding="utf-8")
                except OSError:
                    pass
                if rc != 0:
                    await _run(_docker("rm", "-f", install_name(app_id)))
                    tail = "\n".join(out.strip().splitlines()[-8:])
                    await self._fail(
                        app_id,
                        ("Instalasi melewati batas waktu." if rc == 124 else
                         f"Instalasi gagal (kode {rc}).") + (f"\n{tail}" if tail else ""),
                    )
                    return
                event(app_id, "INSTALASI selesai")

            await _run(_docker("rm", "-f", container_name(app_id)))
            rc, out = await _run(app_run_argv(app, src, env_file, settings.WEB_LAN_BIND_IP.strip()))
            if rc != 0:
                await self._fail(app_id, f"Web tidak bisa dinyalakan: {out.strip()[-500:]}")
                return

            await _run(_docker("rm", "-f", tunnel_name(app_id)))
            if token:
                token_file = _write_secret_file(app_id, "tunnel", [f"TUNNEL_TOKEN={token}"])
                rc, out = await _run(tunnel_run_argv(app, token_file))
                if rc != 0:
                    event(app_id, f"TUNNEL gagal {out.strip()[-200:]}")

            await asyncio.sleep(3)
            rc, state = await _run(_docker(
                "inspect", "-f", "{{.State.Running}}", container_name(app_id)))
            if rc != 0 or state.strip() != "true":
                _, last = await _run(_docker("logs", "--tail", "15", container_name(app_id)))
                await self._fail(
                    app_id,
                    "Web langsung berhenti setelah dinyalakan. Periksa log.\n"
                    + "\n".join(last.strip().splitlines()[-10:]),
                )
                return
            fields = {"run_state": RUN_RUNNING, "last_error": ""}
            if install:
                fields["last_deploy_at"] = _now()
            await self._set(app_id, **fields)
            event(app_id, "BERJALAN" + (f" lan={lan_url(app)}" if lan_url(app) else ""))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.exception("Deploy web #%d error", app_id)
            await self._fail(app_id, f"Kesalahan sistem: {exc}")
        finally:
            _remove(env_file)
            _remove(token_file)

    # ---------- supervisor ----------

    async def _containers(self) -> dict[str, str]:
        rc, out = await _run(_docker(
            "ps", "-a", "--filter", f"label={LABEL}", "--format", "{{.Names}}|{{.State}}",
        ))
        result: dict[str, str] = {}
        for line in out.splitlines() if rc == 0 else []:
            name, _, state = line.strip().partition("|")
            if name:
                result[name] = state
        return result

    async def _boot_start(self) -> None:
        async with AsyncSessionLocal() as db:
            apps = (await db.scalars(
                select(WebApp).where(WebApp.status == STATUS_APPROVED, WebApp.want_running.is_(True))
            )).all()
        live = await self._containers()
        for app in apps:
            if self._stopping:
                return
            if live.get(container_name(app.id)) == "running":
                await self._set(app.id, run_state=RUN_RUNNING)
                event(app.id, "DIPUNGUT KEMBALI setelah backend menyala")
                continue
            event(app.id, "MENYALAKAN setelah server/backend menyala")
            await self._deploy(app.id, install=False, reason="sistem (boot)")

    async def supervise(self) -> None:
        now = _now()
        warn_after = dt.timedelta(days=int(settings.WEB_EXPIRY_WARN_DAYS))
        async with AsyncSessionLocal() as db:
            apps = (await db.scalars(select(WebApp))).all()
            owners = {u.id: u for u in (await db.scalars(
                select(User).where(User.id.in_({a.user_id for a in apps} or {0}))
            )).all()}
        live = await self._containers()
        known = {a.id for a in apps}

        # Container yatim (web dihapus / akun dihapus) -> bersihkan.
        for name in live:
            m = re.match(r"^ch-web-(\d+)(?:-tunnel|-install)?$", name)
            if m and int(m.group(1)) not in known:
                await _run(_docker("rm", "-f", name))
                await _run(_docker("network", "rm", network_name(int(m.group(1)))))

        for app in apps:
            if self.busy(app.id):
                continue
            running = live.get(container_name(app.id)) == "running"
            exp = _aware(app.expires_at)
            owner = owners.get(app.user_id)

            if app.status == STATUS_APPROVED and exp is not None and exp <= now:
                await self.stop_app(app.id, note="Masa berlaku habis.")
                await self._set(app.id, status=STATUS_EXPIRED)
                await notify(app.user_id, f"Masa berlaku web \u201c{app.name}\u201d habis",
                             "Web dihentikan. Berkas tetap ada di Penyimpanan. Minta perpanjangan "
                             "di menu Web Saya bila masih diperlukan.")
                continue
            if (app.status == STATUS_APPROVED and exp is not None and app.expiry_warned_at is None
                    and exp - now <= warn_after):
                await self._set(app.id, expiry_warned_at=now)
                await notify(app.user_id, f"Web \u201c{app.name}\u201d segera berakhir",
                             f"Masa berlaku habis {exp.astimezone().strftime('%d/%m/%Y %H.%M')}. "
                             "Minta perpanjangan di menu Web Saya bila masih diperlukan.")

            boleh = app.status == STATUS_APPROVED and owner is not None and owner.is_active
            if not boleh:
                if running or live.get(tunnel_name(app.id)) == "running":
                    await self.stop_app(app.id, want_running=app.want_running,
                                        note="Dihentikan: web tidak aktif/ditangguhkan atau akun nonaktif.")
                continue
            if not app.want_running:
                if running:
                    await self.stop_app(app.id)
                continue
            if app.run_state == RUN_ERROR and app.id in self._crash_notified:
                continue
            if running:
                if app.run_state != RUN_RUNNING:
                    await self._set(app.id, run_state=RUN_RUNNING)
                token = app.tunnel_enabled and bool(web_secrets.decrypt(app.tunnel_token_enc))
                if token and live.get(tunnel_name(app.id)) != "running":
                    event(app.id, "TUNNEL berhenti -> dinyalakan ulang")
                    await self._restart_tunnel(app)
                continue
            # Ingin jalan tetapi tidak berjalan -> crash / hilang.
            hist = [t for t in self._restarts.get(app.id, []) if time.time() - t < 3600]
            if len(hist) >= int(settings.WEB_RESTART_MAX_PER_HOUR):
                self._crash_notified.add(app.id)
                await self._fail(
                    app.id,
                    f"Web berhenti berulang kali ({len(hist)}x dalam 1 jam), jadi tidak dinyalakan "
                    "ulang otomatis lagi. Periksa log, perbaiki, lalu tekan Nyalakan/Deploy.",
                )
                continue
            hist.append(time.time())
            self._restarts[app.id] = hist
            event(app.id, f"BERHENTI tak terduga -> dinyalakan ulang ({len(hist)})")
            self._tasks[app.id] = asyncio.create_task(
                self._deploy(app.id, install=False, reason="sistem (crash)")
            )

    async def _restart_tunnel(self, app: WebApp) -> None:
        token = web_secrets.decrypt(app.tunnel_token_enc)
        if not token or not self.fw_ok:
            return
        token_file = _write_secret_file(app.id, "tunnel", [f"TUNNEL_TOKEN={token}"])
        try:
            await _run(_docker("rm", "-f", tunnel_name(app.id)))
            await _run(tunnel_run_argv(app, token_file))
        finally:
            _remove(token_file)


web_manager = WebAppManager()
