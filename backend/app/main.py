"""Entry point FastAPI: UNISMUH AI Cloud backend."""

from __future__ import annotations

from contextlib import asynccontextmanager
import re

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from app import __version__
from app.api.routers import api_router
from app.api.routers import devbox_ssh, devbox_web, tensorboard_web
from app.api.routers import ollama_gateway
from app.core.config import settings
from app.core.database import AsyncSessionLocal, dispose_db, init_db
from app.core.logging import get_logger
from app.core.metrics import setup_metrics
from app.core.runtime_limits import apply_cpu_limits
from app.core.security import decode_access_token
from app.services import gpu as gpu_svc
from app.services import policy as policy_svc
from app.services import provision
from app.services import storage_guard as storage_guard_svc
from app.services.alerts import alert_monitor
from app.services.cleanup import cleanup_service
from app.services.devbox import devbox_manager
from app.services.tensorboard import tensorboard_manager
from app.services.interactive import kernel_manager
from app.services.monitor import monitor
from app.services.scheduler import scheduler
from app.services.storage_guard import storage_guard
from app.services.usage_history import usage_history
from app.services.webapps import web_manager
from app.services import vram_pocket
from app.services import doc_library, help_rag
from app.seed import backfill_usernames, ensure_first_admin
from app.web import mount_frontend

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # --- Startup ---
    logger.info("Memulai %s v%s (env=%s)", settings.PROJECT_NAME, __version__, settings.ENV)

    # Batasi CPU proses platform agar tidak mengganggu user lain di server bersama.
    apply_cpu_limits()

    if settings.ENV == "production" and not settings.is_secret_key_safe:
        logger.warning(
            "SECRET_KEY masih default/lemah! Ganti di .env sebelum dipakai publik."
        )

    gpus = gpu_svc.list_gpus()
    if gpus:
        logger.info(
            "GPU terdeteksi: %s",
            ", ".join(f"#{g.index} {g.name} ({g.mem_total_mb:.0f}MB)" for g in gpus),
        )
    elif settings.ENFORCE_GPU:
        logger.warning(
            "TIDAK ada GPU terdeteksi & ENFORCE_GPU=true -> job tidak akan dijalankan "
            "(CPU tidak diizinkan)."
        )

    await init_db()
    async with AsyncSessionLocal() as session:
        await ensure_first_admin(session)
        await backfill_usernames(session)
        await policy_svc.ensure_loaded(session)

    # Jaringan bridge ber-MTU rendah (devbox/job/kernel) — siapkan SEBELUM scheduler agar
    # job pertama pun sudah kebagian. Gagal = tidak fatal: semua kembali ke bridge bawaan.
    await provision.ensure_network()
    await provision.check_images()

    await scheduler.start()
    await monitor.start()
    await alert_monitor.start()
    await cleanup_service.start()
    await kernel_manager.start()
    await devbox_manager.start()
    await tensorboard_manager.start()
    await storage_guard.start()
    await usage_history.start()
    await vram_pocket.start()
    await help_rag.start()
    await doc_library.start()
    await web_manager.start()

    try:
        yield
    finally:
        # --- Shutdown ---
        logger.info("Menghentikan layanan...")
        await web_manager.stop()
        await doc_library.stop()
        await help_rag.stop()
        await vram_pocket.stop()
        await usage_history.stop()
        await storage_guard.stop()
        await tensorboard_manager.stop()
        await devbox_manager.stop()
        await kernel_manager.stop()
        await cleanup_service.stop()
        await alert_monitor.stop()
        await monitor.stop()
        await scheduler.stop()
        gpu_svc.shutdown()
        await dispose_db()
        logger.info("Shutdown selesai.")


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=__version__,
    description=(
        "Platform orkestrasi job GPU untuk lingkungan kampus (user non-admin). "
        "Job WAJIB berjalan di GPU — komputasi CPU tidak diizinkan."
    ),
    lifespan=lifespan,
    # Dokumentasi API (Swagger/ReDoc/openapi.json) bisa DIMATIKAN di produksi
    # (DOCS_ENABLED=false) agar permukaan API tidak terpetakan publik.
    docs_url="/docs" if settings.DOCS_ENABLED else None,
    redoc_url="/redoc" if settings.DOCS_ENABLED else None,
    openapi_url="/openapi.json" if settings.DOCS_ENABLED else None,
)

# --- CORS ---
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- Kompresi GZip ---
# Proxy nginx kampus HANYA gzip HTML, bukan JS/CSS/JSON -> kompres di backend agar
# bundel (~474KB JS) terkirim ~130KB. Besar dampaknya utk kunjungan pertama & jaringan
# lambat (VPN). minimum_size=500 -> respons kecil dilewati; gambar (png/jpg) otomatis
# dilewati krn sudah terkompres.
app.add_middleware(GZipMiddleware, minimum_size=500)

# --- Observability (Prometheus /metrics) ---
# Dipasang lebih awal agar middleware pencatat metrik membungkus request terluar
# (mengukur total latensi termasuk middleware lain). Endpoint /metrics digerbang
# token opsional (settings.METRICS_TOKEN).
setup_metrics(app, version=__version__)


# --- Security headers (header keamanan dasar + CSP) ---
_STATIC_CACHE_EXT = {
    "png", "jpg", "jpeg", "gif", "svg", "webp", "ico",
    "woff", "woff2", "ttf", "otf",
}
_DEVBOX_IDE_PREFIX = "/" + (settings.DEVBOX_WEB_PATH or "/devbox-ide").strip("/")
_TENSORBOARD_PREFIX = "/" + (settings.TENSORBOARD_PATH or "/tensorboard").strip("/")


@app.middleware("http")
async def _security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    # HSTS: paksa HTTPS (diabaikan browser saat via HTTP; aktif di balik TLS edge/tunnel).
    response.headers.setdefault(
        "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
    )
    response.headers.setdefault(
        "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
    )
    # /docs & /redoc (Swagger/ReDoc) butuh CDN + skrip inline -> tanpa CSP ketat.
    # IDE devbox (/devbox-ide/<uid>/) = VS Code web hasil proxy: ia memasang CSP-nya
    # sendiri dan memakai iframe same-origin untuk webview -> X-Frame-Options DENY
    # dan CSP kita akan merusaknya.
    path = request.url.path
    if path.startswith(_TENSORBOARD_PREFIX + "/"):
        # TensorBoard memasang CSP-nya sendiri (skrip ber-hash + unsafe-eval utk grafik)
        # dan memuat plugin lewat iframe same-origin.
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    elif not (
        path.startswith("/docs")
        or path.startswith("/redoc")
        or path == "/openapi.json"
        or path.startswith(_DEVBOX_IDE_PREFIX + "/")
    ):
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault(
            "Content-Security-Policy", settings.CONTENT_SECURITY_POLICY
        )
    # Aset Vite ber-hash (nama unik per build = immutable) -> cache panjang
    # supaya kunjungan ulang tak mengunduh ulang JS/CSS (mis. react-vendor).
    if path.startswith("/assets/"):
        response.headers.setdefault(
            "Cache-Control", "public, max-age=31536000, immutable"
        )
    elif "." in path and path.rsplit(".", 1)[-1].lower() in _STATIC_CACHE_EXT:
        # Logo/gambar/font (nama stabil) -> cache 1 hari supaya tak diunduh ulang
        # tiap kunjungan (perbaiki "logo lama baru terlihat").
        response.headers.setdefault("Cache-Control", "public, max-age=86400")
    return response


# --- Routers ---
_PERSIST_WRITE = re.compile(
    r"^" + re.escape(settings.API_V1_PREFIX) + r"/interactive/(workspace|sessions/)"
)


@app.middleware("http")
async def _persist_changed(request: Request, call_next):
    """Request yang mengubah berkas user (unggah/hapus/pindah/simpan) -> folder
    /persist-nya dipindai ulang segera agar angka Penyimpanan di laporan langsung ikut."""
    response = await call_next(request)
    if (
        request.method in ("POST", "PUT", "DELETE", "PATCH")
        and response.status_code < 400
        and _PERSIST_WRITE.match(request.url.path)
    ):
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            try:
                sub = decode_access_token(auth[7:].strip()).get("sub")
                if sub is not None:
                    storage_guard_svc.mark_dirty(int(sub))
            except Exception:  # noqa: BLE001 — token tak valid sudah ditolak endpoint
                pass
    return response


app.include_router(api_router, prefix=settings.API_V1_PREFIX)
# IDE devbox (VS Code web) di ROOT domain, bukan /api/v1: VS Code menyusun URL aset &
# WebSocket relatif terhadap --server-base-path, dan cookie sesinya ber-path ini.
app.include_router(devbox_web.router)
# Proxy Remote-SSH (VS Code Desktop) — WebSocket, diautentikasi token milik user.
app.include_router(
    devbox_ssh.router, prefix="/" + (settings.DEVBOX_SSH_PATH or "/devbox-ssh").strip("/")
)
# Gerbang Ollama PUBLIK di root domain (dipakai via hostname khusus + kunci API).
# Didaftarkan sebelum SPA agar /v1/* dan /api/* gerbang tidak tertutup catch-all.
app.include_router(ollama_gateway.router)
# Tampilan TensorBoard per user (proxy ber-cookie, di luar /api/v1 karena URL asetnya relatif).
app.include_router(tensorboard_web.router)


# HEAD ikut dilayani: pemantau uptime dari luar banyak yang mengetuk pakai HEAD,
# dan FastAPI (beda dari Starlette biasa) tidak menambahkannya sendiri untuk
# route GET. Tanpa ini pemantau menerima 405 dan mengira server sedang mati.
@app.api_route("/health", methods=["GET", "HEAD"], include_in_schema=False)
async def health() -> dict:
    return {"status": "ok"}


# --- Frontend (SPA) ---
# Didaftarkan paling akhir agar catch-all SPA tidak menutupi route API/docs.
mount_frontend(app)
