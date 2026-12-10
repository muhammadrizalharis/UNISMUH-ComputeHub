"""Application configuration.

Semua setting dibaca dari environment / file `.env` (lihat `.env.example`).
Tidak perlu mengubah kode untuk pindah stack (SQLite <-> PostgreSQL, dll).
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# .../backend  (file ini: backend/app/core/config.py -> parents[2] = backend)
BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Konfigurasi aplikasi (di-load sekali saat startup)."""

    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # --- Umum ---
    PROJECT_NAME: str = "UNISMUH ComputeHub"
    # URL publik aplikasi (untuk tautan login di email kredensial, dll).
    # Kosong = pakai origin https pertama di BACKEND_CORS_ORIGINS.
    APP_PUBLIC_URL: str = ""
    ENV: str = "production"
    API_V1_PREFIX: str = "/api/v1"
    HOST: str = "127.0.0.1"
    PORT: int = 8000

    # --- Keamanan ---
    SECRET_KEY: str = "CHANGE_ME_PLEASE"
    ALGORITHM: str = "HS256"
    # Access token UMUR PENDEK (dipasangkan dengan refresh token). 30 menit.
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    # Refresh token: masa berlaku per peran. Admin lama (30 hari), mahasiswa/dosen
    # pendek (1 hari) — rotasi sesi tunggal tetap mengganti token tiap login.
    REFRESH_TOKEN_EXPIRE_MINUTES: int = 1440  # 1 hari (mahasiswa & dosen)
    REFRESH_TOKEN_EXPIRE_MINUTES_ADMIN: int = 43200  # 30 hari (admin)
    # Refresh token via cookie HttpOnly (OBS-4): saat login/refresh, refresh token JUGA
    # dikirim sebagai cookie HttpOnly (tak terbaca JavaScript -> mitigasi pencurian via XSS).
    # Backward-compatible: refresh token TETAP dikembalikan di body (klien lama/cross-origin
    # yang cookie pihak-ketiganya diblokir tetap jalan). Cookie di-scope ke path /auth saja.
    #   - AUTH_COOKIE_SECURE=True + SAMESITE="none": WAJIB utk cross-site (frontend<->backend beda origin) via
    #     HTTPS. Utk deploy same-origin HTTP dev, set SECURE=False & SAMESITE="lax".
    AUTH_REFRESH_COOKIE_ENABLED: bool = True
    AUTH_REFRESH_COOKIE_NAME: str = "ch_refresh"
    AUTH_COOKIE_SECURE: bool = True
    AUTH_COOKIE_SAMESITE: str = "none"  # "none" | "lax" | "strict"
    # Content-Security-Policy (dipasang di main.py). Permisif utk Monaco editor
    # (jsdelivr + eval + worker blob) & backend tunnel dinamis (connect https/wss),
    # tetap mengunci object-src/frame-ancestors/base-uri/form-action.
    CONTENT_SECURITY_POLICY: str = (
        "default-src 'self'; base-uri 'self'; object-src 'none'; "
        "frame-ancestors 'none'; form-action 'self'; "
        "img-src 'self' data: blob: https:; "
        # Monaco kini DIBUNDEL same-origin (bukan CDN jsdelivr) -> CSP dirapatkan.
        "font-src 'self' data:; "
        "style-src 'self' 'unsafe-inline'; "
        "script-src 'self' 'unsafe-eval'; "
        "worker-src 'self' blob:; connect-src 'self' https: wss:"
    )

    # --- Rate limit login (anti brute-force) ---
    LOGIN_RATE_LIMIT_MAX_ATTEMPTS: int = 10    # maks. percobaan GAGAL per window
    LOGIN_RATE_LIMIT_WINDOW_SECONDS: int = 300  # jendela hitung percobaan (5 menit)
    LOGIN_RATE_LIMIT_BLOCK_SECONDS: int = 600   # lama diblokir setelah lewat batas
    # Di balik proxy/tunnel (cloudflared), IP TCP = 127.0.0.1 utk SEMUA user -> rate-limit
    # jadi GLOBAL. Bila True, pakai CF-Connecting-IP / X-Forwarded-For sbg IP asli (per-user).
    TRUST_PROXY_HEADERS: bool = True

    # --- Database ---
    DATABASE_URL: str = "sqlite+aiosqlite:///./unismuh_ai_cloud.db"
    DB_REQUIRE_SSL: bool = True   # wajibkan SSL utk Postgres remote (mis. Supabase)
    # Kolam koneksi DB. Default SQLAlchemy (5+10) pernah habis saat banyak polling
    # sehingga /health ikut macet; beri ruang lebih lapang.
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20
    DB_POOL_TIMEOUT_SECONDS: int = 8
    # Postgres menutup sendiri transaksi yang menggantung (request dibatalkan klien)
    # supaya koneksi kembali ke kolam. 0/kecil -> dipaksa minimal 10 detik.
    DB_IDLE_TX_TIMEOUT_SECONDS: int = 60
    # Hardening keamanan Postgres (mis. Supabase): saat startup, AKTIFKAN Row-Level Security
    # + CABUT hak peran API publik (anon/authenticated) pada tabel public MILIK peran koneksi.
    # Peran koneksi = pemilik tabel -> BYPASS RLS (aplikasi tak terpengaruh), tapi PostgREST
    # publik Supabase (/rest/v1) TERBLOKIR -> menutup celah 'rls_disabled_in_public'. Idempoten.
    DB_ENFORCE_RLS: bool = True

    # --- Logging (stdout + file dengan rotasi) ---
    LOG_DIR: str = "./logs"
    LOG_FILE: str = "app.log"
    LOG_LEVEL: str = "INFO"
    LOG_MAX_BYTES: int = 5_000_000   # ~5MB per file sebelum dirotasi
    LOG_BACKUP_COUNT: int = 5        # jumlah berkas rotasi yang disimpan
    LOG_TO_FILE: bool = True

    # --- CORS (comma-separated; lihat properti cors_origins) ---
    BACKEND_CORS_ORIGINS: str = "http://localhost:3000,http://127.0.0.1:3000"

    # --- Scheduler & monitoring ---
    SCHEDULER_MODE: str = "local"
    SCHEDULER_INTERVAL_SECONDS: float = 8.0
    MONITOR_SAMPLE_INTERVAL_SECONDS: float = 30.0
    # Interval push stream monitor LIVE (SSE) ke UI -> real-time. 500 ms = 2x/detik.
    MONITOR_STREAM_INTERVAL_MS: int = 500
    # Cache auth ringan utk endpoint baca frekuensi-tinggi (monitoring): hindari lookup
    # user ke DB (Supabase Tokyo ~800ms) tiap poll. Deaktivasi user berlaku <= TTL ini.
    AUTH_CACHE_TTL_SECONDS: int = 10
    # Plafon job paralel GLOBAL. Pembatas nyata kini = kolam GPU (VRAM) + kolam
    # CPU (core); angka ini hanya pagar atas supaya loop tidak kebablasan.
    MAX_CONCURRENT_JOBS: int = 32

    # --- Batas CPU proses platform (jadi "warga server" yang baik) ---
    # Proses orkestrasi (web + scheduler + monitor + laporan) WAJIB ringan.
    PLATFORM_NICE: int = 15            # 0..19; makin tinggi makin mengalah ke user lain
    PLATFORM_CPU_THREADS: int = 2      # plafon thread BLAS/OpenMP/torch utk proses ini
    PLATFORM_CPU_AFFINITY: str = ""    # "" = semua core; mis. "0-3" atau "0,1,2,3"
    REPORT_CACHE_TTL_SECONDS: float = 10.0  # cache scan proses OS (hemat CPU saat polling)

    # Interval cuplik riwayat pemakaian per user OS (0 = matikan perekaman).
    # Arsip permanen: dipakai menyusun laporan harian per user kapan pun diminta.
    USAGE_HISTORY_INTERVAL_SECONDS: int = 300

    # Zona waktu untuk pengelompokan tanggal & jam pada laporan. Sesi Postgres
    # berjalan di UTC, jadi tanpa ini aktivitas dini hari WITA masuk tanggal kemarin.
    REPORT_TIMEZONE: str = "Asia/Makassar"

    # Akun OS yang MENJALANKAN layanan LLM bersama (sumber angka VRAM/CPU/RAM-nya).    # Tidak diambil dari pemilik socket LISTEN karena induk layanan sering root,
    # sementara proses pekerja yang memakai GPU berjalan sebagai akun lain.
    # Kosongkan untuk memakai pemilik socket LISTEN sebagai gantinya.
    LLM_SERVICE_USER: str = "ollama"

    # Selang cuplik RINGAN socket LLM (detik). Jauh lebih rapat daripada cuplikan
    # utama karena satu permintaan LLM sering hanya berlangsung beberapa detik;
    # dari sinilah LAMA pemakaian tiap pihak diukur (bukan sekadar jumlah koneksi).
    LLM_SUBSAMPLE_SECONDS: int = 15

    # --- Peringatan (alert) batas resource + email PDF ---
    ALERT_CHECK_INTERVAL_SECONDS: int = 300   # interval cek pelanggaran batas
    ALERTS_DIR: str = "./_alerts"             # tempat simpan PDF peringatan
    # Image untuk menghitung ukuran home SEMUA user + Docker/Ollama (container sekali-pakai,
    # root, "/" host read-only, tanpa jaringan) — backend sendiri non-root sehingga tak berizin.
    DISK_SCAN_IMAGE: str = "ch-app:latest"
    # Izinkan super admin memasang batas CPU/RAM RUNTIME pada slice akun Linux dari UI
    # (systemctl --runtime set-property; hilang saat reboot; aturan IT tidak ditimpa).
    # Ini menyentuh systemd host -> default MATI; nyalakan sadar di .env.
    LINUX_LIMITS_WRITE_ENABLED: bool = False
    # Pengali ambang untuk AKUN LAYANAN (ollama/root dsb) — bebannya milik banyak
    # pemakai sekaligus, jadi ambangnya dilonggarkan; 1.0 = sama dgn user biasa.
    SERVICE_ALERT_MULT: float = 2.0
    # Ambang CPU ABSOLUT (core) khusus akun layanan (ollama dsb). Bila > 0, dipakai
    # langsung sebagai batas peringatan CPU layanan — menggantikan cpu_cores × mult.
    # Diselaraskan dengan CPUQuota nyata Ollama (40 core) agar tidak ada alarm palsu
    # saat Ollama berjalan di dalam batas resminya.
    SERVICE_CPU_CORES_LIMIT: float = 40.0
    # --- Pengelola server (user Linux ber-sudo / berakses Docker) ---
    # Mereka memelihara mesin & menjalankan layanan, jadi wajar memakai resource jauh
    # di atas mahasiswa. Tanpa pembeda, peringatan pelanggaran akan membanjir percuma.
    ADMIN_OS_GROUPS: str = "sudo,docker,wheel,adm"   # grup penanda; kosongkan utk matikan deteksi
    ADMIN_OS_USERS: str = ""                          # nama user tambahan (pisah koma)
    # Penerima default laporan peringatan (dipisah koma). Kosong = fallback email admin.
    ALERT_EMAIL_TO: str = ""
    # SMTP (kosongkan SMTP_HOST untuk menonaktifkan pengiriman email)
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = ""
    SMTP_FROM_NAME: str = ""            # nama tampilan pengirim (default: PROJECT_NAME)
    SMTP_USE_TLS: bool = True
    SMTP_USE_SSL: bool = False
    SMTP_TIMEOUT: int = 20
    # Uji sambung+login SMTP berkala (tanpa kirim); gagal -> Telegram admin. 0 = mati.
    SMTP_CHECK_INTERVAL_SECONDS: int = 21600

    # Notifikasi email status job batch (latar belakang) ke pemilik saat SELESAI/GAGAL.
    # No-op otomatis bila SMTP belum dikonfigurasi. Matikan: JOB_NOTIFY_EMAIL=false di .env.
    JOB_NOTIFY_EMAIL: bool = True

    # --- Kuota resource (0 = auto-detect) ---
    TOTAL_CPU_CORES: int = 0
    TOTAL_MEMORY_MB: int = 0
    RESERVED_MEMORY_MB: int = 2048
    RESERVED_CPU_CORES: int = 2

    # --- Eksekusi job ---
    JOBS_DIR: str = "./_jobs"
    ENABLE_JOB_EXECUTION: bool = True

    # --- Batas resource keras subprocess job/kernel (mitigasi DoS; 0 = lewati) ---
    # CATATAN: RLIMIT_AS/memori virtual TIDAK dipakai (CUDA/PyTorch reserve address
    # space besar -> akan crash). Plafon memori ditegakkan via sampler (advisory).
    JOB_RLIMIT_NPROC: int = 16384        # maks proses/thread real-UID (cegah fork bomb); 0 = off
    JOB_RLIMIT_FSIZE_MB: int = 0         # maks ukuran 1 file (MB); 0 = off
    JOB_RLIMIT_NOFILE: int = 0           # maks file descriptor terbuka; 0 = off
    JOB_RLIMIT_NO_CORE: bool = True      # True = nonaktifkan core dump (cegah disk fill)

    # --- Sandbox isolasi (user-namespace via unshare; non-root) ---
    # True = bungkus eksekusi job/kernel dalam user+mount namespace yang MENYEMBUNYIKAN
    # file rahasia (backend/.env) dari kode user, sekaligus memblok ptrace ke proses
    # backend. GPU & jaringan TETAP jalan. Otomatis nonaktif bila unshare tak tersedia.
    JOB_SANDBOX_ENABLED: bool = True

    # --- Provisioning Docker per-user (1 user 1 docker) — OPT-IN, OFF default ---
    # KEAMANAN: hanya menyentuh container bernama PERSIS f"{DOCKER_USER_PREFIX}{user_id}".
    # TIDAK pernah prune/rm pola lebar, TIDAK ubah daemon/sudoers/grup. Default NONAKTIF
    # -> tak menjalankan docker apa pun sampai diaktifkan eksplisit (akses docker utk
    # service backend diatur TERPISAH oleh admin, BUKAN otomatis oleh aplikasi).
    DOCKER_PROVISION_ENABLED: bool = False
    # Mode provisioning per-user (saat fitur aktif):
    #   "on_demand" (DEFAULT, EFISIEN): TIDAK menjalankan container idle per-user. Isolasi
    #     "1 user 1 docker" diberikan oleh container EFEMERAL per-job (ch-job-*) & per-sesi
    #     (ch-kernel-*) yang mount volume persisten user (/persist) HANYA saat dipakai, lalu
    #     auto-hapus (--rm). Provision = pastikan folder data user ada. Hasil: 0 container idle.
    #   "eager": juga buat container ch-user-<id> (sleep infinity, --restart unless-stopped)
    #     saat user dibuat -> 1 container idle PER user (boros bila banyak user; container itu
    #     pun TIDAK dipakai utk eksekusi). Dipertahankan utk kompatibilitas/kebutuhan eksplisit.
    DOCKER_PROVISION_MODE: str = "on_demand"
    # Runtime eksekusi job: "unshare" (sandbox host, default) atau "docker" (container
    # efemeral per-job ch-job-<id> dari DOCKER_USER_IMAGE; butuh DOCKER_PROVISION_ENABLED).
    JOB_RUNTIME: str = "unshare"
    # Runtime sesi INTERAKTIF (notebook/kernel): "unshare" (host, default) atau "docker"
    # (kernel jalan di container ch-compute; butuh DOCKER_PROVISION_ENABLED).
    INTERACTIVE_RUNTIME: str = "unshare"
    # Jaringan container kernel interaktif: "bridge" (TERISOLASI: tak bisa akses layanan
    # localhost host lain, port ZMQ di-publish ke 127.0.0.1; default) atau "host" (lama,
    # --network host; kernel bisa menjangkau seluruh localhost server bersama = celah).
    INTERACTIVE_KERNEL_NET: str = "bridge"
    DOCKER_CMD: str = "docker"            # biner docker apa adanya (jangan auto-sudo)
    # Image eksekusi (job ch-job-* & kernel ch-kernel-*). Bangun dari
    # backend/docker/ch-compute.Dockerfile (Python + torch cu121 + lib compute).
    DOCKER_USER_IMAGE: str = "ch-compute:latest"
    # Pilihan MULTI-VERSI Python utk eksekusi (job & kernel interaktif): format
    # "versi=image,versi=image,..." (image dibangun dari backend/docker/
    # ch-compute-py.Dockerfile). Versi DEFAULT (DOCKER_PYTHON_DEFAULT) memakai
    # DOCKER_USER_IMAGE. Kosongkan DOCKER_PYTHON_IMAGES utk menonaktifkan pilihan.
    DOCKER_PYTHON_IMAGES: str = (
        "3.11=ch-compute:py311,3.12=ch-compute:py312,3.13=ch-compute:py313"
    )
    DOCKER_PYTHON_DEFAULT: str = "3.10"
    DOCKER_USER_PREFIX: str = "ch-user-"  # prefix nama container/volume MILIK KITA
    DOCKER_USER_DATA_ROOT: str = "~/.computehub/users"  # root volume per-user (scope project)
    DOCKER_USER_GPUS: str = "all"         # nilai --gpus; "" = tanpa GPU
    # Cara meminta GPU ke docker run:
    #   "gpus"   -> --gpus device=<idx> (default; pakai NVIDIA CDI / --gpus modern).
    #   "legacy" -> --runtime nvidia -e NVIDIA_VISIBLE_DEVICES=<idx> (nvidia-container-cli
    #     dinamis; BYPASS spesifikasi CDI /var/run/cdi/nvidia.yaml). Pakai "legacy" bila
    #     CDI basi setelah update driver (mis. galat mount libnvidia-egl-wayland.so).
    DOCKER_GPU_MODE: str = "gpus"
    DOCKER_USER_MEMORY: str = "8g"        # batas RAM/container; "" = tak dibatasi
    DOCKER_USER_CPUS: str = "2"           # batas CPU/container; "" = tak dibatasi
    DOCKER_USER_PIDS_LIMIT: int = 2048    # batas proses/container; 0 = off
    DOCKER_CMD_TIMEOUT_SECONDS: float = 30.0
    # --- Hardening container EKSEKUSI (job ch-job-* & kernel ch-kernel-*) ---
    # Jalankan kode (tak tepercaya) mahasiswa dgn hak SEMINIMAL mungkin di container.
    # DOCKER_HARDENING: --cap-drop ALL + --security-opt no-new-privileges (risiko rendah,
    #   tak butuh capability utk Python/torch/pip). DOCKER_RUN_AS_HOST_USER: --user uid:gid
    #   host -> proses non-root DI DALAM container + file hasil dimiliki user host (bukan
    #   root) sehingga cleanup tak perlu sudo. Revert: set salah satu false di .env + restart.
    DOCKER_HARDENING: bool = True
    DOCKER_RUN_AS_HOST_USER: bool = True
    # --- Jaringan container BERSAMA (devbox ch-devbox-*, job ch-job-*, kernel ch-kernel-*) ---
    # Jalur kampus punya PMTU BLACK HOLE: TCP tersambung, lalu transfer MENGGANTUNG karena
    # paket berukuran penuh hilang — dan ICMP diblokir sehingga PMTU Discovery tak pernah
    # belajar mengecilkan paket. Gejalanya: tunnel devbox gagal daftar, `pip install` macet,
    # "connection reset by peer" saat tarik image/dataset. Terukur 15 Sep 2026 ke relay
    # tunnel Microsoft: MTU 1500 -> 11/20 berhasil; MTU 1400 -> 20/20.
    # Ini jaringan bridge TERPISAH MILIK KITA (prefix ch-); docker0 bersama, daemon, dan
    # MTU host TIDAK disentuh. Nama "ch-devbox-net" dipertahankan (dipakai sejak perbaikan
    # devbox) meski kini dipakai bersama job & kernel.
    # Revert: CONTAINER_NETWORK_MTU=0 di .env + restart -> semua kembali ke bridge bawaan.
    CONTAINER_NETWORK: str = "ch-devbox-net"
    CONTAINER_NETWORK_MTU: int = 1400              # 0 = matikan (pakai bridge bawaan)
    # Blokir lalu lintas ANTAR-container di jaringan ini (enable_icc=false). Devbox/job/
    # kernel milik mahasiswa berbeda tidak punya alasan saling menghubungi, dan jaringan
    # user-defined punya DNS internal sehingga bisa saling temukan lewat NAMA container.
    # Internet keluar, port ZMQ kernel ke 127.0.0.1, dan tunnel devbox TIDAK terpengaruh.
    CONTAINER_NETWORK_ISOLATE: bool = True
    # Kuota penyimpanan /persist per-user (MB); 0 = TANPA batas. Default global di sini;
    # SUPER ADMIN bisa override per-user di Kelola Kebijakan. Ditegakkan saat unggah/simpan
    # file ke workspace (Penyimpanan).
    DEFAULT_STORAGE_QUOTA_MB: float = 0.0
    # Guard kuota disk /persist (services/storage_guard.py): pantau pemakaian tiap user vs
    # max_storage_mb. INERT selama tak ada kuota (max_storage_mb=0 -> tak ada aksi).
    #   - STORAGE_ENFORCE_ENABLED: bila user >= 100% kuota, TOLAK job/sesi baru + hentikan
    #     job/sesi berjalan miliknya (agar berhenti menulis). Revert: set false di .env.
    #   - STORAGE_ALERT_PERCENT: kirim peringatan email (via Alerts) saat pemakaian >= X% kuota.
    STORAGE_ENFORCE_ENABLED: bool = True
    STORAGE_GUARD_INTERVAL_SECONDS: float = 300.0
    STORAGE_ALERT_PERCENT: float = 90.0

    # --- Dokumentasi API (Swagger /docs, ReDoc, /openapi.json) ---
    # True = terbuka (nyaman utk dev). Di PRODUKSI sebaiknya false: endpoint tetap
    # butuh token, tapi /docs memetakan SELURUH permukaan API bagi siapa pun.
    DOCS_ENABLED: bool = True

    # --- Observability (Prometheus /metrics) ---
    # Endpoint /metrics mengekspos metrik proses + HTTP (jumlah request, latensi,
    # status) dalam format Prometheus. Nonaktifkan dengan METRICS_ENABLED=false.
    # Jika METRICS_TOKEN diisi, scrape WAJIB menyertakan `Authorization: Bearer <token>`
    # (atau ?token=) — melindungi /metrics yang terekspos publik via proxy 0.0.0.0:8088.
    METRICS_ENABLED: bool = True
    METRICS_TOKEN: str = ""

    # URL internal Prometheus (dipakai panel Monitoring super-admin untuk query
    # server-side; TIDAK diekspos ke browser). Grafana publik opsional: bila diisi
    # (mis. di balik reverse proxy ber-auth), panel menampilkan tombol "Buka Grafana".
    PROMETHEUS_URL: str = "http://localhost:9090"
    GRAFANA_PUBLIC_URL: str = ""

    # --- Mode LUNAK (throttle, BUKAN hentikan) ---
    # User minta: saat job/kernel melewati batas per-user, program TIDAK dihentikan,
    # hanya melambat/melar sesuai limit (ala laptop di 100% -> turun performa). Efek True:
    #   - RAM job/kernel: docker `--memory-reservation` (soft = cap) + `--memory`
    #     (plafon KERAS = cap * SOFT_LIMIT_RAM_HARD_MULT, lindungi node) -> tak OOM-kill
    #     di cap; job MELAR sampai plafon keras. MULT<=0 -> tanpa plafon keras (RISIKO).
    #   - Monitor RAM/VRAM & reaper interaktif: TIDAK membunuh/menjatuhkan saat lewat cap
    #     (VRAM tak bisa di-throttle -> hanya berhenti dibunuh proaktif; kode CUDA yg handle).
    #   - Kuota disk 100%: TIDAK menghentikan job/sesi & TIDAK menolak yang baru (alert saja).
    #   - CPU: sudah throttle via --cpus (tak berubah).
    # Revert: SOFT_LIMIT_ENABLED=false di .env. Konkurensi & kuota GPU harian TETAP (antre,
    # bukan dibunuh; "waktu" tak bisa di-throttle).
    SOFT_LIMIT_ENABLED: bool = False
    SOFT_LIMIT_RAM_HARD_MULT: float = 4.0
    # Mode KERAS khusus PENYIMPANAN (6 Okt 2026, permintaan pemilik): walau SOFT_LIMIT_ENABLED
    # (RAM/VRAM tetap lunak), kuota /persist 100% -> unggahan & job/sesi/Devbox BARU DITOLAK
    # dgn pesan jelas. Yang sedang berjalan TIDAK dihentikan; data TIDAK dihapus; unduh/hapus
    # tetap bisa. Notifikasi lonceng bertahap pada STORAGE_NOTIFY_STAGES (% kuota), email
    # tetap lewat pipeline Alerts (>= STORAGE_ALERT_PERCENT dan 100%).
    STORAGE_HARD_LIMIT: bool = False
    STORAGE_NOTIFY_STAGES: str = "80,90,100"
    # Batas permintaan tambahan kuota yang boleh diajukan user (MB) & panjang alasan.
    STORAGE_REQUEST_MAX_MB: float = 512000.0
    # Plafon VRAM DITEGAKKAN di dalam container ComputeHub (job, kernel, Devbox):
    # backend/runtime/vram_guard di-mount ke /opt/ch-vram + PYTHONPATH, lalu PyTorch/
    # TensorFlow dibatasi sebesar plafon efektif user (0 = tanpa batas -> tidak dipasang).
    # Driver NVIDIA tak punya pembatas VRAM per-container, jadi penegakan di lapisan
    # framework inilah yang paling dekat dengan "batas keras" tanpa menyentuh host.
    # Diaktifkan bersama pemisahan admission VRAM: karena job kini boleh MASUK walau VRAM
    # bebas kecil, plafon WAJIB ditegakkan saat jalan agar job tak melewati anggarannya
    # dan menabrak tetangga. Melebihi plafon => OutOfMemoryError pada proses user itu saja.
    VRAM_HARD_LIMIT: bool = True

    # --- Retensi & pembersihan otomatis (hemat disk server) ---
    JOB_RETENTION_DAYS: int = 14         # hapus folder job terminal > N hari (0 = off)
    ALERT_RETENTION_DAYS: int = 30       # hapus PDF peringatan > N hari (0 = off)
    MONITOR_RETENTION_DAYS: int = 7      # hapus baris resource_samples > N hari (0 = off)
    TRASH_RETENTION_DAYS: int = 7        # hapus PERMANEN job di 'Sampah' > N hari (0 = off)
    CLEANUP_INTERVAL_HOURS: float = 6.0  # interval scan pembersihan

    # --- Enforcement GPU (job GPU di-pin & wajib lihat CUDA) ---
    ENFORCE_GPU: bool = True
    ALLOW_CPU_FALLBACK: bool = False
    REQUIRE_CUDA_PREFLIGHT: bool = True
    GPU_VISIBLE_DEVICES: str = ""  # "" = semua GPU; atau "0,1"
    GPU_MIN_FREE_MEMORY_MB: float = 1024.0

    # --- Komputasi CPU (mis. Random Forest/ML klasik) dgn kolam core + antrian ---
    # False = form hanya GPU: semua job diberi GPU; kode yang tak memakai CUDA tidak
    # memakan VRAM, slot, maupun kuota GPU (GPU_COUNT_ACTUAL_USAGE).
    ALLOW_CPU_JOBS: bool = False         # True = job/sesi boleh pilih device CPU
    CPU_POOL_CORES: int = 48             # core utk job platform (0 = nproc - reserved)
    CPU_RESERVED_CORES: int = 16         # core disisakan utk OS + user server lain

    # --- GPU SHARING (banyak beban kerja berbagi 1 GPU sesuai VRAM) ---
    GPU_SHARE_ENABLED: bool = True            # True = boleh >1 job/sesi per GPU
    GPU_MAX_WORKLOADS_PER_GPU: int = 4        # batas beban kerja serempak/GPU (0 = tak terbatas)
    GPU_SHARE_HEADROOM_MB: float = 2048.0     # sisakan VRAM bebas tiap GPU (cadangan aman)
    # --- Admission VRAM dipisah dari PLAFON (cap jalan-waktu) ---
    # "Ambang masuk": VRAM bebas NYATA minimal agar beban kerja boleh MULAI di GPU.
    # BUKAN seluruh plafon (`required_mb`). Plafon ditegakkan saat proses berjalan oleh
    # vram_guard (butuh VRAM_HARD_LIMIT=True), sehingga job boleh masuk walau sisa fisik
    # kecil, lalu dibatasi pemakaiannya — melebihi plafon => OOM job itu saja ("ambar").
    GPU_ADMIT_MIN_FREE_MB: float = 1024.0
    # Izinkan JUMLAH plafon reservasi melebihi VRAM fisik (overcommit). Default False =
    # aman: total plafon di satu GPU tak pernah > kapasitas fisik (cegah OOM job tak
    # bersalah). True = utilisasi maksimum tapi job patuh bisa saling tabrak bila jumlah
    # plafonnya melewati fisik. Juga melonggarkan syarat "kedua GPU kosong total" job 2-GPU.
    GPU_ALLOW_OVERCOMMIT: bool = False
    # Slot & anggaran per GPU dihitung dari VRAM yang BENAR-BENAR dipakai (bukan plafon
    # yang dipesan). Devbox/sesi yang memegang GPU tapi belum menjalankan kode GPU tidak
    # menghabiskan slot. Klaim baru tetap dihitung aktif selama masa tenggang (belum
    # sempat alokasi). Job 2 GPU (eksklusif) selalu dihitung penuh.
    GPU_COUNT_ACTUAL_USAGE: bool = True
    GPU_CLAIM_GRACE_SECONDS: float = 120.0
    # Job GPU yang menunggu GPU lebih lama dari ini dijalankan tanpa GPU (kolam CPU).
    # 0 = selalu menunggu GPU. Job 2 GPU tidak pernah dialihkan.
    JOB_GPU_FALLBACK_WAIT_SECONDS: int = 600

    # --- Kantong VRAM (daemon host scripts/computehub_devbox.py memegang VRAM) ---
    # Nilai awal saja; status nyala/ukuran diubah admin dari UI (disimpan di
    # <data>/vram-pocket/config.json).
    VRAM_POCKET_DEFAULT_ENABLED: bool = True
    VRAM_POCKET_DEFAULT_SIZE_MB: float = 16384.0
    VRAM_POCKET_CHUNK_MB: float = 512.0
    # VRAM bebas yang dijaga di GPU yang sedang ditempati beban kerja ComputeHub
    # ("lepas duluan"): kantong melepas potongan begitu sisa bebas turun di bawah ini.
    VRAM_POCKET_BUFFER_MB: float = 3072.0
    # VRAM bebas minimum yang tetap disisakan untuk pengguna server lain.
    VRAM_POCKET_KEEP_FREE_MB: float = 2048.0
    VRAM_POCKET_TICK_SECONDS: float = 2.0

    # --- Sampling resource per-job (RAM/VRAM/GPU) ---
    JOB_SAMPLE_INTERVAL_SECONDS: float = 5.0

    # --- Sesi interaktif (notebook/console ala Colab; kernel hidup di GPU) ---
    INTERACTIVE_ENABLED: bool = True
    INTERACTIVE_MAX_SESSIONS: int = 8              # total kernel hidup serempak (sharing -> > jumlah GPU)
    INTERACTIVE_DEFAULT_VRAM_MB: float = 8192.0    # anggaran VRAM default 1 sesi (bila peran tanpa batas)
    INTERACTIVE_IDLE_TIMEOUT_SECONDS: int = 1800   # 30 mnt idle -> kernel dimatikan (bebaskan GPU)
    # Batas eksekusi 1 sel DISAMAKAN dengan umur sesi: training panjang (model.fit)
    # lazim berjam-jam di SATU sel — jangan dibunuh di tengah. Anti-runaway yang
    # sesungguhnya = umur maks sesi di bawah (reaper mematikan sesi walau busy).
    INTERACTIVE_MAX_EXEC_SECONDS: int = 28800
    # Umur maks 1 sesi 8 jam (> jatah praktis Colab gratis ~5 jam) -> bebaskan GPU.
    # Sesi TERPAKAI AKTIF boleh hidup selama ini; sesi ditinggal tetap mati oleh
    # idle timeout 30 menit di atas — itulah pelindung GPU yang sebenarnya.
    INTERACTIVE_MAX_SESSION_SECONDS: int = 28800
    INTERACTIVE_STARTUP_TIMEOUT_SECONDS: int = 90  # tunggu kernel siap
    # Auto-antrian sesi interaktif (auto-mulai saat slot kosong):
    INTERACTIVE_GRANT_TTL_SECONDS: int = 120       # jatah giliran (klaim slot) sebelum kedaluwarsa
    INTERACTIVE_QUEUE_TTL_SECONDS: int = 180        # tiket antri dibuang bila berhenti dipantau (tab ditutup)

    # --- Devbox: ngoding di VS Code sendiri, resource dari server (ala Codespaces) ---
    # Container PERSISTEN per user (ch-devbox-<uid>) berisi VS Code Remote Tunnel.
    # Default CPU saja: GPU hanya 2 keping -> jangan ditahan devbox yang ditinggal.
    DEVBOX_ENABLED: bool = False                   # OPT-IN; False = seluruh fitur inert
    DEVBOX_MAX_RUNNING: int = 6                    # total devbox menyala serempak (jaga node)
    DEVBOX_ALLOW_GPU: bool = True                  # izinkan devbox meminta GPU (tetap lewat kuota)
    DEVBOX_IDLE_TIMEOUT_SECONDS: int = 3600        # 60 mnt tanpa aktivitas -> dimatikan
    DEVBOX_GPU_IDLE_TIMEOUT_SECONDS: int = 1800    # devbox ber-GPU lebih ketat (GPU langka)
    # Jeda sebelum devbox dimatikan setelah SEMUA koneksi VS Code putus. Dibuat panjang
    # karena jaringan pengguna bisa putus beberapa menit (mis. saat hujan); klien VS Code
    # menyambung ulang sendiri selama devbox masih hidup. 0 = nonaktif.
    DEVBOX_DISCONNECT_TIMEOUT_SECONDS: int = 1800
    # Hitung mundur putus koneksi ditahan selama pemilik masih membuka ComputeHub
    # (heartbeat terakhir <= nilai ini, detik). 0 = nonaktif.
    DEVBOX_DISCONNECT_ONLINE_GRACE_SECONDS: int = 180
    DEVBOX_MAX_LIFETIME_SECONDS: int = 43200       # umur maks 12 jam -> selalu dibebaskan
    # Izin admin "jalan terus" per user (mis. training panjang): selama berlaku, putus
    # koneksi, menganggur, dan umur maks tidak menghentikan devbox. Kuota GPU tetap.
    DEVBOX_HOLD_MAX_HOURS: int = 168               # durasi izin terpanjang (7 hari)
    DEVBOX_HOLD_WARN_SECONDS: int = 1800           # notifikasi sebelum izin berakhir

    # --- Hosting Web pengguna ("Web Saya", docs/RENCANA-HOSTING-WEB.md) ---
    # Web/API/bot milik pengguna yang disetujui admin; container per web, menyala lagi
    # sendiri (crash -> supervisor backend; reboot -> backend setelah NFS siap).
    WEB_ENABLED: bool = True
    # IP jaringan kampus server tempat port web dipublikasikan. KOSONG = akses jaringan
    # kampus nonaktif (hanya domain sendiri). Diisi di .env (jangan di repo).
    WEB_LAN_BIND_IP: str = ""
    WEB_LAN_HOST: str = ""                         # host yang ditampilkan; kosong = bind IP
    WEB_PORT_MIN: int = 21000
    WEB_PORT_MAX: int = 21999
    WEB_IMAGE_NODE: str = "node:22-bookworm-slim"
    WEB_IMAGE_PYTHON: str = "python:3.12-slim-bookworm"
    WEB_IMAGE_STATIC: str = "caddy:2-alpine"
    WEB_IMAGE_TUNNEL: str = "cloudflare/cloudflared:latest"
    WEB_INSTALL_TIMEOUT_SECONDS: int = 900
    WEB_PULL_TIMEOUT_SECONDS: int = 900
    WEB_SUPERVISE_INTERVAL_SECONDS: float = 30.0
    WEB_RESTART_MAX_PER_HOUR: int = 5              # crash beruntun -> berhenti + kabari
    WEB_EXPIRY_WARN_DAYS: int = 7
    WEB_PIDS_LIMIT: int = 512
    WEB_TMPFS_MB: int = 256
    WEB_NETWORK_MTU: int = 1400                    # sama dgn devbox (PMTU jalur kampus)
    # Skrip firewall di HOST (dipasang admin: sudo install -m 755 scripts/ch-web-firewall
    # /usr/local/sbin/). Kosong = penyaringan nonaktif -> web TIDAK dinyalakan (fail-closed).
    WEB_FIREWALL_SCRIPT: str = "/usr/local/sbin/ch-web-firewall"
    WEB_SECRETS_KEY_FILE: str = "~/.computehub/web-secrets.key"
    DEVBOX_SAMPLE_INTERVAL_SECONDS: float = 60.0   # interval reaper cek aktivitas
    DEVBOX_BUSY_CPU_PERCENT: float = 2.0           # CPU >= nilai ini dianggap "sedang dipakai"
    # Saat klien VS Code TERSAMBUNG, "diam" pun tetap menyisakan aktivitas latar kecil
    # (file watcher, extension host). Ambang lebih rendah dipakai agar user yang sedang
    # MEMBACA kode tidak dikira menganggur lalu dimatikan.
    DEVBOX_BUSY_CPU_CONNECTED_PERCENT: float = 0.3
    DEVBOX_IDLE_WARN_SECONDS: int = 300            # peringatan sebelum dimatikan; 0 = tanpa peringatan
    # Hapus berkas server VS Code di HOME devbox yang lama tak dipakai; 0 = simpan.
    # Berkas login (GitHub, tunnel, kunci SSH) TIDAK ikut: disimpan selama akun ada & aktif.
    DEVBOX_HOME_RETENTION_DAYS: int = 30
    DEVBOX_CONTAINER_RETENTION_DAYS: int = 14      # hapus container devbox lama; 0 = simpan
    DEVBOX_QUEUE_TTL_SECONDS: int = 180            # tiket antrian dibuang bila berhenti dipantau
    DEVBOX_GRANT_TTL_SECONDS: int = 120            # jatah giliran sebelum kedaluwarsa
    DEVBOX_START_TIMEOUT_SECONDS: float = 120.0    # tunggu container siap
    # Kode perangkat GitHub berlaku 15 menit (expires_in 900 dtk); dulu dipotong 5 menit
    # sehingga pengguna yang agak lama di github.com harus meminta kode baru.
    DEVBOX_LOGIN_TIMEOUT_SECONDS: float = 900.0    # tunggu user menyelesaikan device login
    # Jalur kampus ke relay tunnel Microsoft PUTUS-NYAMBUNG (terukur: sebagian permintaan
    # timeout, sebagian 200). Sekali gagal != rusak -> ulangi sebelum menyerah.
    DEVBOX_TUNNEL_ATTEMPTS: int = 3
    # Sambungan PERTAMA mengunduh server VS Code ~700 MB lewat jalur yang sama. Bila ada
    # devbox lain yang versinya sama, salin (hardlink, ~0 byte) daripada mengunduh ulang.
    DEVBOX_SEED_SERVER: bool = True
    # Folder berisi Agent Skill Copilot (<nama>/SKILL.md + berkas pendukung) yang disalin ke
    # ~/.copilot/skills/<nama>/ milik tiap user saat devbox disiapkan. Kosong = nonaktif.
    DEVBOX_COPILOT_SKILLS_DIR: str = ""
    DEVBOX_CLI_DIR: str = "~/.computehub/devbox/cli"    # biner CLI VS Code (di-mount read-only)
    DEVBOX_HOME_ROOT: str = "~/.computehub/devbox/homes"  # HOME per user (kredensial+extension)
    DEVBOX_TUNNEL_PREFIX: str = "computehub"       # nama tunnel: <prefix>-<user_id>
    # --- Devbox lewat DOMAIN KAMPUS (VS Code di browser, tanpa relay Microsoft) ---
    # `code serve-web` berjalan di dalam container dan di-proxy backend di
    # <domain>/devbox-ide/<uid>/. Alasan: jalur kampus -> relay Azure (vscode.dev)
    # punya PMTU black hole (21 Sep 2026: 13/20 jabat tangan TLS menggantung), jadi
    # tunnel Microsoft dijadikan OPSIONAL (untuk VS Code Desktop) dan dinyalakan
    # hanya bila user memintanya.
    DEVBOX_WEB_ENABLED: bool = True
    DEVBOX_WEB_PORT: int = 9631                    # port serve-web DI DALAM container
    DEVBOX_WEB_PATH: str = "/devbox-ide"           # prefix path publik (di luar /api/v1)
    DEVBOX_WEB_TICKET_SECONDS: int = 60            # umur tiket sekali-pakai pembuka IDE
    DEVBOX_WEB_SESSION_MINUTES: int = 720          # umur cookie sesi IDE (<= umur maks devbox)
    # False = VS Code di browser tidak menanyakan "trust this folder" / Restricted Mode
    # (semua folder devbox milik pengguna sendiri atau materi dosennya).
    DEVBOX_WEB_WORKSPACE_TRUST: bool = False
    # Tunnel VS Code Desktop ikut dinyalakan saat devbox dinyalakan (tanpa klik tambahan).
    # Gagal/belum login GitHub tidak mengganggu IDE browser; False = hanya atas permintaan.
    DEVBOX_TUNNEL_AUTOSTART: bool = True
    # --- Remote-SSH: VS Code Desktop lewat domain kampus (tanpa relay Microsoft) ---
    # sshd non-root di dalam container; backend mem-proxy WebSocket <-> TCP di
    # <domain><DEVBOX_SSH_PATH>/<uid>. Laptop user memakai pemasang sekali-klik yang
    # berisi kunci + blok ~/.ssh/config + pembungkus WebSocket.
    DEVBOX_SSH_ENABLED: bool = True
    DEVBOX_SSH_PORT: int = 2222                    # port sshd DI DALAM container
    DEVBOX_SSH_PATH: str = "/devbox-ssh"           # prefix path publik proxy SSH
    DEVBOX_SSH_TOKEN_DAYS: int = 90                # umur token pemasang (diperbarui otomatis)
    DEVBOX_SSH_AUTOSTART: bool = True              # koneksi SSH menyalakan devbox yang mati

    # --- TensorBoard per pengguna (grafik eksperimen di web) ---
    # Satu container CPU-saja per user (image compute), folder log di-mount read-only,
    # di-proxy backend di <domain><TENSORBOARD_PATH>/<uid>/ dengan cek login.
    TENSORBOARD_ENABLED: bool = True
    TENSORBOARD_PATH: str = "/tensorboard"         # prefix path publik (di luar /api/v1)
    TENSORBOARD_PORT: int = 6006                   # port DI DALAM container
    TENSORBOARD_IDLE_MINUTES: int = 15             # mati otomatis bila tab tidak dibuka
    TENSORBOARD_MAX_ACTIVE: int = 20               # batas container serentak (semua user)
    TENSORBOARD_MEMORY_MB: int = 1536
    TENSORBOARD_CPUS: float = 1.0
    TENSORBOARD_START_TIMEOUT: int = 120           # detik menunggu TensorBoard menjawab
    TENSORBOARD_TICKET_SECONDS: int = 60           # umur tiket sekali-pakai pembuka tab
    TENSORBOARD_SESSION_MINUTES: int = 480         # umur cookie sesi tab TensorBoard

    # --- Asisten AI notebook (chat ala Copilot; provider OpenAI-compatible) ---
    # Default base URL menunjuk GitHub Models. Aktif begitu ASSISTANT_API_KEY diisi
    # (GitHub Personal Access Token, scope: models:read) di .env. Bisa diganti ke
    # OpenAI/OpenRouter/Groq atau server vLLM/Ollama lokal tanpa ubah kode.
    ASSISTANT_ENABLED: bool = True
    ASSISTANT_API_BASE: str = "https://models.github.ai/inference"
    ASSISTANT_API_KEY: str = ""                     # RAHASIA -> isi di .env (JANGAN di .env.example)
    ASSISTANT_MODEL: str = "openai/gpt-4o-mini"
    # Model asisten AI per-peran (mis. Ollama). Bisa diubah admin via Pengaturan.
    # Kosong -> fallback ke ASSISTANT_MODEL. SATU model sama utk SEMUA peran =
    # 1 instance di VRAM (~10G) dipakai bergantian semua user (throughput antre,
    # bukan menumpuk). gemma4 8B multimodal: jauh lebih mampu dari llama3.2 3B
    # utk perbaiki error/tulis kode, tetap aman utk kelas. Nilai LIVE di DB.
    ASSISTANT_MODEL_STUDENT: str = "gemma4-16k:latest"
    ASSISTANT_MODEL_DOSEN: str = "gemma4-16k:latest"
    ASSISTANT_MODEL_ADMIN: str = "gemma4-16k:latest"
    # Model VISION (multimodal) dipakai OTOMATIS saat pesan menyertakan gambar
    # (upload foto/plot/screenshot). Editable admin via Pengaturan. Kosong -> fitur nonaktif.
    # gemma4:latest multimodal (vision+audio) & = model teks -> Ollama muat 1x (hemat ~10G).
    ASSISTANT_MODEL_VISION: str = "gemma4-16k:latest"
    ASSISTANT_MAX_IMAGES: int = 4                    # maks gambar per permintaan
    ASSISTANT_MAX_IMAGE_CHARS: int = 4_000_000       # batas panjang data URL base64/gambar
    # Batas permintaan VISION yang diproses BERSAMAAN. Dgn model ringan (gemma3:4b ~7.7GB) 2
    # aman di 1 GPU; naikkan bila GPU lengang, turunkan ke 1 bila memakai model berat (27b).
    ASSISTANT_VISION_CONCURRENCY: int = 2
    # Rate-limit permintaan chat asisten per-USER (cegah spam; lindungi Ollama saat ramai).
    ASSISTANT_RATE_LIMIT_MAX: int = 15               # maks permintaan / window
    ASSISTANT_RATE_LIMIT_WINDOW_SECONDS: int = 60    # jendela hitung (detik)
    ASSISTANT_RATE_LIMIT_BLOCK_SECONDS: int = 60     # jeda setelah lewat batas
    ASSISTANT_PROVIDER_LABEL: str = "GitHub Models"
    # Batas token KELUARAN asisten. 0 (atau negatif) = TANPA BATAS: jawaban berhenti
    # secara alami (dibatasi num_ctx server), tak pernah terpotong di tengah. Nilai > 0
    # = batas keras (mis. 4096 ~300 baris) -> berguna utk provider berbayar. Live pakai 0.
    ASSISTANT_MAX_TOKENS: int = 4096
    ASSISTANT_TEMPERATURE: float = 0.2
    # Model VISION bisa lambat "cold-load" ke VRAM saat GPU server ramai (dipakai
    # user lain) -> beri jendela lebih lega agar jawaban gambar tak keburu timeout.
    ASSISTANT_TIMEOUT_SECONDS: float = 180.0

    # --- Layanan pendukung Asisten AI (stack local-ai di server yang sama) ---
    # URL kosong = fitur terkait NONAKTIF (tombol tak muncul di UI). Isi di .env.
    # Lampiran dokumen: Tika (cepat, tanpa GPU) -> Docling (cadangan utk PDF scan/tabel).
    ASSISTANT_TIKA_URL: str = ""                     # mis. http://127.0.0.1:1007
    ASSISTANT_DOCLING_URL: str = ""                  # mis. http://127.0.0.1:1010
    ASSISTANT_DOC_MAX_BYTES: int = 20 * 1024 * 1024  # batas ukuran 1 berkas unggahan
    ASSISTANT_DOC_MAX_FILES: int = 3                 # maks dokumen per pesan
    # Total isi dokumen yang disisipkan ke prompt (karakter). gemma4-16k = 16K token;
    # system prompt + INFO SISTEM sudah ~6K token -> sisakan ruang utk jawaban.
    ASSISTANT_DOC_MAX_CHARS: int = 16_000
    # Pencarian web: SearXNG (daftar hasil) + Crawl4AI (isi halaman teratas, opsional).
    ASSISTANT_SEARXNG_URL: str = ""                  # mis. http://127.0.0.1:1003
    ASSISTANT_CRAWL4AI_URL: str = ""                 # mis. http://127.0.0.1:1004
    ASSISTANT_CRAWL4AI_TOKEN: str = ""               # RAHASIA -> isi di .env
    ASSISTANT_WEB_RESULTS: int = 5                   # jumlah sumber yang disertakan
    ASSISTANT_WEB_FETCH_PAGES: int = 2               # halaman teratas yang dibaca penuh
    ASSISTANT_WEB_MAX_CHARS: int = 8_000             # total teks hasil web ke prompt
    # RAG bot Panduan: panduan resmi dipotong, di-embed (bge-m3) & disimpan di Qdrant.
    HELP_RAG_QDRANT_URL: str = ""                    # mis. http://127.0.0.1:1006
    HELP_RAG_EMBED_URL: str = ""                     # Ollama ber-model embedding, mis. http://127.0.0.1:11437
    HELP_RAG_EMBED_MODEL: str = "bge-m3:latest"
    HELP_RAG_COLLECTION: str = "computehub_help"
    HELP_RAG_TOP_K: int = 4
    HELP_RAG_MIN_SCORE: float = 0.45
    HELP_RAG_REINDEX_SECONDS: int = 3600             # cek perubahan dokumen panduan berkala
    # Tanya Dokumen pribadi: berkas asli di /persist/<folder>, teks diindeks ke Qdrant
    # (memakai HELP_RAG_QDRANT_URL + HELP_RAG_EMBED_URL). Batasnya hanya kuota disk user.
    DOCS_LIBRARY_FOLDER: str = "Dokumen-AI"
    DOCS_LIBRARY_COLLECTION: str = "computehub_user_docs"
    DOCS_LIBRARY_TOP_K: int = 6
    DOCS_LIBRARY_MIN_SCORE: float = 0.40
    DOCS_LIBRARY_MAX_CHARS: int = 3_000_000          # teks per dokumen yang diindeks
    DOCS_LIBRARY_CONTEXT_CHARS: int = 9000           # kutipan yang dikirim ke model
    DOCS_LIBRARY_WORKERS: int = 1                    # dokumen diproses bersamaan

    # --- Gerbang Ollama (akses eksternal via API key) ---
    # URL Ollama lokal (tanpa /v1). Gerbang menambahkan /v1 atau /api sendiri.
    OLLAMA_GATEWAY_ENABLED: bool = True
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_GATEWAY_TIMEOUT_SECONDS: float = 300.0
    # Instance Ollama per-GPU, mis. "0=http://127.0.0.1:11435,1=http://127.0.0.1:11436".
    # Diisi -> asisten & gerbang memilih instance di GPU dgn VRAM kosong terbanyak (hindari
    # model jatuh ke CPU saat satu GPU penuh). Kosong -> selalu OLLAMA_BASE_URL/ASSISTANT_API_BASE.
    OLLAMA_GPU_BACKENDS: str = ""
    # Ollama di devbox (mis. Copilot Chat -> Ollama, URL bawaan localhost:11434): relay di
    # dalam devbox meneruskan ke gerbang; identitas = IP container devbox yang menyala,
    # model = model asisten user (Limit khusus -> default peran). Tanpa kunci API.
    DEVBOX_OLLAMA_ENABLED: bool = True
    DEVBOX_OLLAMA_PORT: int = 11434                # port relay DI DALAM devbox
    DEVBOX_OLLAMA_BACKEND_PORT: int = 8088         # port app ComputeHub di host
    DEVBOX_OLLAMA_RATE_PER_MIN: int = 30           # per user; 0 = tanpa batas
    DEVBOX_OLLAMA_MAX_CONCURRENT: int = 2          # per user; 0 = tanpa batas

    # --- Batas waktu eksekusi job (timeout, detik) ---
    DEFAULT_JOB_TIME_LIMIT_SECONDS: int = 3600       # default 1 jam
    STUDENT_MAX_TIME_LIMIT_SECONDS: int = 7200       # plafon (mahasiswa) 2 jam
    MAX_JOB_TIME_LIMIT_SECONDS: int = 86400          # batas absolut (admin) 24 jam
    MIN_JOB_TIME_LIMIT_SECONDS: int = 120            # lantai batas waktu otomatis
    RUNTIME_SAFETY_FACTOR: float = 1.5               # faktor pengaman estimasi

    # --- Upload project (ZIP lama / FOLDER baru) ---
    MAX_UPLOAD_SIZE_MB: int = 200                    # ukuran arsip ZIP (jalur lama)
    MAX_UPLOAD_UNCOMPRESSED_MB: int = 1024           # anti zip-bomb (ZIP)
    MAX_UPLOAD_FILES: int = 50000                    # batas jumlah file (folder dataset besar)
    # Batas unggah FOLDER = sisa kuota disk per-user (ukuran NYATA file). Bila user tanpa
    # kuota (max_storage_mb=0) -> dibatasi disk fisik dikurangi cadangan ini (jaga disk server).
    UPLOAD_DISK_HEADROOM_MB: float = 20480.0         # 20 GB cadangan disk fisik

    # --- Batas buka/simpan berkas dari EDITOR web (bukan batas penyimpanan) ---
    # File apa pun boleh disimpan sebesar kuota disk user; angka ini SEMATA batas berapa
    # banyak yang dikirim ke BROWSER sekali buka, karena editor/penampil notebook
    # merender seluruh isi di memori tab. Lebih dari ini -> tetap bisa DIUNDUH utuh.
    EDITOR_MAX_FILE_MB: int = 25

    # Isi tempat sampah menu Penyimpanan dibuang otomatis setelah sekian hari.
    # 0 = tidak pernah dibuang otomatis. Tempat sampah ADA DI DALAM folder user,
    # jadi tetap terhitung kuota selama belum dibersihkan.
    WORKSPACE_TRASH_DAYS: int = 7

    # --- Foto profil (avatar) ---
    # Disimpan sbg data URL base64 di kolom users.avatar (terkompres 256px di klien),
    # bukan berkas di disk server. Batas panjang melindungi DB & payload dari kiriman besar.
    AVATAR_MAX_CHARS: int = 300_000                  # ~225KB base64 (cukup utk 256px JPEG)

    # --- Auto install dependency (requirements.txt) ---
    AUTO_PIP_INSTALL: bool = True                    # default install otomatis
    PIP_INSTALL_TIMEOUT_SECONDS: int = 600           # batas waktu pip install

    # --- Kuota GPU harian per mahasiswa (detik, rolling 24 jam) ---
    STUDENT_DAILY_GPU_SECONDS_QUOTA: int = 21600     # 6 jam/hari (reset tiap hari); 0 = tanpa batas

    # --- Kebijakan peran (mahasiswa dibatasi, dosen bebas) ---
    # Mahasiswa: prioritas TIDAK bisa diatur (mengikuti urutan submit / FIFO),
    # dan jumlah job berjalan dibatasi.
    STUDENT_MAX_CONCURRENT_JOBS: int = 1
    STUDENT_MAX_GPU_MEMORY_MB: float = 8192.0  # plafon VRAM per job (MB); 0 = tanpa batas
    STUDENT_MAX_RAM_MB: float = 8192.0      # plafon RAM proses (MB); 0 = tanpa batas
    STUDENT_MAX_CPU_THREADS: int = 2        # maks core komputasi; 0 = pakai default
    # Kuota penyimpanan /persist per peran (MB; 0 = tanpa batas). Dataset besar yang
    # dibiarkan menumpuk ikut menggandakan ukuran backup, jadi batas ini yang menjaga
    # pertumbuhan disk & waktu backup tetap wajar.
    STUDENT_MAX_STORAGE_MB: float = 10240.0          # 10 GB
    # Dosen: batas pemakaian resource (angka diisi super admin via UI; 0 = tanpa batas).
    DOSEN_MAX_CONCURRENT_JOBS: int = 1               # maks job/sesi GPU berjalan / dosen
    DOSEN_DAILY_GPU_SECONDS_QUOTA: int = 0           # detik/24jam; 0 = tanpa batas
    DOSEN_MAX_GPU_MEMORY_MB: float = 8192.0          # plafon VRAM per job (MB); 0 = penuh
    DOSEN_MAX_RAM_MB: float = 8192.0                 # plafon RAM proses (MB); 0 = tanpa batas
    DOSEN_MAX_CPU_THREADS: int = 2                   # maks core komputasi; 0 = pakai default
    DOSEN_MAX_STORAGE_MB: float = 51200.0            # 50 GB
    # Admin BIASA juga bisa dibatasi (super admin tetap bebas & jadi pengatur). 0 = tanpa batas.
    ADMIN_MAX_CONCURRENT_JOBS: int = 0
    ADMIN_DAILY_GPU_SECONDS_QUOTA: int = 0
    ADMIN_MAX_GPU_MEMORY_MB: float = 8192.0
    ADMIN_MAX_RAM_MB: float = 8192.0
    ADMIN_MAX_CPU_THREADS: int = 2
    ADMIN_MAX_STORAGE_MB: float = 0.0                # 0 = tanpa batas
    # Core komputasi default per job bila plafon peran = 0 (jaga server bersama).
    JOB_DEFAULT_CPU_THREADS: int = 2
    # Dosen & admin boleh atur prioritas (selalu di atas mahasiswa).
    DOSEN_DEFAULT_PRIORITY: int = 20
    DOSEN_MAX_PRIORITY: int = 50
    ADMIN_MAX_PRIORITY: int = 100

    # --- Sumber job dari Git (GitHub) ---
    ALLOWED_GIT_HOSTS: str = "github.com"
    GIT_CLONE_TIMEOUT_SECONDS: int = 180

    # --- Admin pertama ---
    # WAJIB di-set via .env saat instalasi BARU (tidak ada default demi keamanan).
    FIRST_ADMIN_NAME: str = "Administrator"
    FIRST_ADMIN_EMAIL: str = "admin@unismuh.ac.id"
    FIRST_ADMIN_PASSWORD: str = ""

    # --- SSO Unismuh (Keycloak / OpenID Connect) ---
    # Login via SSO kampus (OIDC Authorization Code + PKCE S256). ADDITIVE: login lokal
    # (username/password) TETAP jalan. Aktifkan setelah aplikasi didaftarkan ke admin SSO
    # (dapat client_id + client_secret). Semua endpoint diambil dari discovery:
    # {SSO_ISSUER}/.well-known/openid-configuration (JANGAN hardcode path).
    SSO_ENABLED: bool = False
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = ""

    @property
    def google_configured(self) -> bool:
        return bool(self.GOOGLE_CLIENT_ID.strip() and self.GOOGLE_CLIENT_SECRET.strip())

    @property
    def google_redirect_uri(self) -> str:
        return self.GOOGLE_REDIRECT_URI.strip() or (
            f"{self.public_base_url}{self.API_V1_PREFIX}/auth/google/callback"
        )

    SSO_ISSUER: str = "https://sso.if.unismuh.ac.id/realms/unismuh"
    SSO_CLIENT_ID: str = "computehub"
    SSO_CLIENT_SECRET: str = ""            # RAHASIA -> isi di .env (client confidential)
    # Callback backend; HARUS PERSIS sama dgn yang didaftarkan di client SSO. Kosong ->
    # diturunkan dari APP_PUBLIC_URL + {API_V1_PREFIX}/auth/sso/callback.
    SSO_REDIRECT_URI: str = ""
    SSO_SCOPES: str = "openid profile email"
    # Peran SSO (realm_access.roles) yg dipetakan ke ADMIN ComputeHub (dipisah koma).
    # Kosong = tak ada peran staf yg OTOMATIS jadi admin (admin diatur manual di app).
    SSO_ADMIN_ROLES: str = ""
    # Domain email penentu peran (FALLBACK bila realm_access.roles tak memuat mahasiswa/dosen).
    SSO_DOSEN_EMAIL_DOMAIN: str = "unismuh.ac.id"
    SSO_MAHASISWA_EMAIL_DOMAIN: str = "student.unismuh.ac.id"

    # --- MODE SATU PINTU untuk akun kampus (akun lokal punya pintu terpisah) ---
    # True -> mahasiswa & dosen kampus wajib lewat SSO. Pengecualian non-admin:
    # users.is_local yang sudah aktif lewat /welcome/user, bukan /auth/login.
    # Login username/password di pintu lama hanya untuk admin dengan "kunci pintu" yang
    # dikirim frontend dari segmen URL rahasia (berbeda untuk super admin vs admin
    # biasa). Kunci dicocokkan constant-time; kunci salah dijawab PERSIS seperti
    # password salah sehingga keberadaan pintu tak terdeteksi dari luar. Nilai kunci
    # HANYA di .env (jangan commit nilai asli). Pintu darurat bila SSO kampus mati:
    # set SSO_ONLY_LOGIN=false + restart -> login password akun lama terbuka lagi.
    SSO_ONLY_LOGIN: bool = False
    LOGIN_GATE_SUPERADMIN: str = ""
    LOGIN_GATE_ADMIN: str = ""

    # Selalu minta server SSO menampilkan form login (prompt=login), walau sesi
    # SSO-nya masih hidup. Wajib di lab: satu komputer dipakai bergantian, dan
    # tanpa ini orang berikutnya langsung masuk sebagai akun sebelumnya.
    # Set false hanya bila tiap orang memakai perangkat sendiri.
    SSO_ALWAYS_PROMPT_LOGIN: bool = True

    # ----------------------------------------------------------------- helpers
    @property
    def cors_origins(self) -> list[str]:
        """Daftar origin CORS (dipisah koma)."""
        return [o.strip() for o in self.BACKEND_CORS_ORIGINS.split(",") if o.strip()]

    @property
    def public_base_url(self) -> str:
        """URL publik aplikasi: APP_PUBLIC_URL bila diset, else origin https pertama di CORS."""
        if self.APP_PUBLIC_URL.strip():
            return self.APP_PUBLIC_URL.strip().rstrip("/")
        for o in self.cors_origins:
            if o.startswith("https://"):
                return o.rstrip("/")
        return (self.cors_origins[0].rstrip("/") if self.cors_origins else "")

    @property
    def sso_redirect_uri(self) -> str:
        """Callback SSO backend (harus terdaftar di client SSO)."""
        if self.SSO_REDIRECT_URI.strip():
            return self.SSO_REDIRECT_URI.strip()
        return f"{self.public_base_url}{self.API_V1_PREFIX}/auth/sso/callback"

    @property
    def sso_scope_list(self) -> list[str]:
        return [s for s in self.SSO_SCOPES.split() if s]

    @property
    def sso_admin_role_set(self) -> set[str]:
        return {r.strip() for r in self.SSO_ADMIN_ROLES.split(",") if r.strip()}

    @property
    def is_sqlite(self) -> bool:
        return self.DATABASE_URL.startswith("sqlite")

    @property
    def is_postgres(self) -> bool:
        return self.DATABASE_URL.startswith("postgresql")

    @property
    def jobs_path(self) -> Path:
        """Direktori kerja job (absolut, relatif ke folder backend)."""
        p = Path(self.JOBS_DIR).expanduser()
        if not p.is_absolute():
            p = BACKEND_DIR / p
        return p

    @property
    def docker_user_data_root(self) -> Path:
        """Root volume data per-user (provisioning Docker per-user)."""
        p = Path(self.DOCKER_USER_DATA_ROOT).expanduser()
        if not p.is_absolute():
            p = BACKEND_DIR / p
        return p

    @property
    def maintenance_flag_path(self) -> Path:
        """File penanda mode pemeliharaan (~/.computehub/maintenance.flag).

        Dibuat/dihapus dari LUAR aplikasi (bot Telegram pemilik) sehingga mode ini
        bisa dinyalakan tanpa login & tanpa restart. Lihat services/maintenance.py.
        """
        return self.docker_user_data_root.parent / "maintenance.flag"

    @property
    def shared_pydeps_path(self) -> Path:
        """Folder overlay library BERSAMA (read-only) yang di-mount ke SEMUA container job
        & kernel + masuk PYTHONPATH. Diisi admin (publik); install milik user (requirements/
        pip --user) TETAP per-user & DIPRIORITASKAN. Lokasi: sibling docker_user_data_root
        -> ~/.computehub/shared_pydeps.
        """
        return self.docker_user_data_root.parent / "shared_pydeps"

    @property
    def shared_models_path(self) -> Path:
        """Folder model pre-trained BERSAMA (read-only) — di-mount /opt/ch-models ke SEMUA
        container kernel & job (semua versi Python; file model version-agnostic). Diisi
        admin via scripts/download_shared_models.py agar user TIDAK download model populer
        berulang (hemat bandwidth kampus & kuota /persist). Manifest: _MANIFEST.json.
        """
        return self.docker_user_data_root.parent / "shared_models"

    @property
    def vram_guard_path(self) -> Path:
        """Folder hook plafon VRAM (sitecustomize) yang di-mount ke /opt/ch-vram."""
        return BACKEND_DIR / "runtime" / "vram_guard"

    @property
    def devbox_cli_dir(self) -> Path:
        """Folder biner CLI VS Code (dipakai `code tunnel`), di-mount read-only ke devbox."""
        p = Path(self.DEVBOX_CLI_DIR).expanduser()
        if not p.is_absolute():
            p = BACKEND_DIR / p
        return p

    @property
    def devbox_home_root(self) -> Path:
        """Root HOME devbox per-user: kredensial tunnel + extension VS Code (persisten).

        Sengaja TERPISAH dari /persist supaya berkas internal VS Code tidak mengotori
        (dan tidak memakan kuota) ruang kerja yang dilihat user di menu Penyimpanan.
        """
        p = Path(self.DEVBOX_HOME_ROOT).expanduser()
        if not p.is_absolute():
            p = BACKEND_DIR / p
        return p

    @property
    def python_image_map(self) -> dict[str, str]:
        """Peta versi Python -> image docker. Versi default -> DOCKER_USER_IMAGE."""
        out = {(self.DOCKER_PYTHON_DEFAULT or "3.10").strip(): self.DOCKER_USER_IMAGE}
        for part in (self.DOCKER_PYTHON_IMAGES or "").split(","):
            part = part.strip()
            if not part or "=" not in part:
                continue
            ver, img = part.split("=", 1)
            if ver.strip() and img.strip():
                out[ver.strip()] = img.strip()
        return out

    def image_for_python(self, version: str | None) -> str:
        """Image docker utk versi Python pilihan user (fallback: DOCKER_USER_IMAGE)."""
        if not version:
            return self.DOCKER_USER_IMAGE
        return self.python_image_map.get(str(version).strip(), self.DOCKER_USER_IMAGE)

    def is_default_python(self, version: str | None) -> bool:
        """True bila versi (None/kosong = default) memakai image default 3.10.

        Overlay shared_pydeps berisi paket yang dikompilasi utk Python default ->
        HANYA aman di-mount ke image default (cp310 merusak 3.11+).
        """
        return not version or str(version).strip() == (self.DOCKER_PYTHON_DEFAULT or "").strip()

    def resolve_python_version(self, value: str | None) -> str | None:
        """Validasi pilihan versi Python; None/kosong = default. ValueError bila tak dikenal."""
        if value is None or not str(value).strip():
            return None
        ver = str(value).strip()
        if ver not in self.python_image_map:
            raise ValueError(
                "Versi Python tidak tersedia: {}. Pilihan: {}".format(
                    ver, ", ".join(sorted(self.python_image_map))
                )
            )
        return ver

    @property
    def alerts_path(self) -> Path:
        """Direktori penyimpanan PDF peringatan."""
        p = Path(self.ALERTS_DIR).expanduser()
        if not p.is_absolute():
            p = BACKEND_DIR / p
        return p

    @property
    def log_dir_path(self) -> Path:
        """Direktori berkas log (absolut, relatif ke folder backend)."""
        p = Path(self.LOG_DIR).expanduser()
        if not p.is_absolute():
            p = BACKEND_DIR / p
        return p

    @property
    def is_first_admin_password_safe(self) -> bool:
        """True bila FIRST_ADMIN_PASSWORD layak dipakai (bukan default lemah)."""
        weak = {"", "admin", "admin123", "password", "password123", "changeme"}
        pwd = self.FIRST_ADMIN_PASSWORD.strip()
        return pwd.lower() not in weak and len(pwd) >= 8

    @property
    def smtp_configured(self) -> bool:
        """True bila SMTP siap mengirim email."""
        return bool(self.SMTP_HOST.strip())

    @property
    def assistant_configured(self) -> bool:
        """True bila asisten AI siap dipakai.

        Provider LOKAL (Ollama/vLLM di localhost) TIDAK butuh kunci API; provider cloud
        (GitHub Models/OpenAI) butuh ASSISTANT_API_KEY.
        """
        if not self.ASSISTANT_ENABLED:
            return False
        return bool(self.ASSISTANT_API_KEY.strip()) or self.assistant_is_local

    @property
    def assistant_docs_enabled(self) -> bool:
        return bool(self.ASSISTANT_TIKA_URL.strip() or self.ASSISTANT_DOCLING_URL.strip())

    @property
    def assistant_web_enabled(self) -> bool:
        return bool(self.ASSISTANT_SEARXNG_URL.strip())

    @property
    def help_rag_enabled(self) -> bool:
        return bool(self.HELP_RAG_QDRANT_URL.strip() and self.HELP_RAG_EMBED_URL.strip())

    @property
    def docs_library_enabled(self) -> bool:
        return self.assistant_docs_enabled and self.help_rag_enabled

    @property
    def assistant_is_local(self) -> bool:
        """True bila base URL asisten menunjuk endpoint lokal (Ollama/vLLM) -> tanpa kunci."""
        base = self.ASSISTANT_API_BASE.lower()
        return "localhost" in base or "127.0.0.1" in base or ":11434" in base

    @property
    def assistant_chat_url(self) -> str:
        """Endpoint chat completions (OpenAI-compatible) dari base URL provider."""
        base = self.ASSISTANT_API_BASE.strip().rstrip("/")
        if base.endswith("/chat/completions"):
            return base
        return f"{base}/chat/completions"

    @property
    def gpu_visible_indices(self) -> list[int] | None:
        """Indeks GPU yang boleh dipakai platform; None = semua."""
        raw = self.GPU_VISIBLE_DEVICES.strip()
        if not raw:
            return None
        out: list[int] = []
        for part in raw.split(","):
            part = part.strip()
            if part != "":
                out.append(int(part))
        return out

    @property
    def is_secret_key_safe(self) -> bool:
        weak = {"", "CHANGE_ME", "CHANGE_ME_PLEASE", "GANTI-DENGAN-STRING-ACAK-PANJANG"}
        return self.SECRET_KEY not in weak and len(self.SECRET_KEY) >= 32

    @property
    def allowed_git_hosts(self) -> set[str]:
        return {
            h.strip().lower()
            for h in self.ALLOWED_GIT_HOSTS.split(",")
            if h.strip()
        }


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
