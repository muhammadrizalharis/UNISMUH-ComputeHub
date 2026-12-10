"""Pengaturan sistem (policy) yang bisa diubah ADMIN saat runtime.

Satu baris (id=1). Nilai awal diisi dari default config.py, lalu bisa diubah
admin lewat API tanpa restart. Sumber kebenaran kuota/limit saat runtime.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class SystemSetting(Base):
    __tablename__ = "system_settings"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)

    # Alokasi GPU / konkurensi
    enforce_gpu: Mapped[bool] = mapped_column(Boolean, default=True)
    max_concurrent_jobs: Mapped[int] = mapped_column(Integer, default=2)
    student_max_concurrent_jobs: Mapped[int] = mapped_column(Integer, default=1)

    # Kuota GPU harian mahasiswa (detik, rolling 24 jam; 0 = tanpa batas)
    student_daily_gpu_seconds_quota: Mapped[int] = mapped_column(Integer, default=14400)

    # Batas waktu otomatis (detik)
    default_job_time_limit_seconds: Mapped[int] = mapped_column(Integer, default=3600)
    min_job_time_limit_seconds: Mapped[int] = mapped_column(Integer, default=120)
    max_job_time_limit_seconds: Mapped[int] = mapped_column(Integer, default=7200)
    runtime_safety_factor: Mapped[float] = mapped_column(Float, default=1.5)

    # Plafon resource mahasiswa (0 = tanpa batas keras)
    student_max_gpu_memory_mb: Mapped[float] = mapped_column(Float, default=0.0)
    student_max_ram_mb: Mapped[float] = mapped_column(Float, default=0.0)
    student_max_cpu_threads: Mapped[int] = mapped_column(Integer, default=0)
    student_max_storage_mb: Mapped[float] = mapped_column(Float, default=0.0)

    # Plafon/kuota DOSEN (0 = tanpa batas; diisi super admin via UI)
    dosen_max_concurrent_jobs: Mapped[int] = mapped_column(Integer, default=1)
    dosen_daily_gpu_seconds_quota: Mapped[int] = mapped_column(Integer, default=0)
    dosen_max_gpu_memory_mb: Mapped[float] = mapped_column(Float, default=0.0)
    dosen_max_ram_mb: Mapped[float] = mapped_column(Float, default=0.0)
    dosen_max_cpu_threads: Mapped[int] = mapped_column(Integer, default=0)
    dosen_max_storage_mb: Mapped[float] = mapped_column(Float, default=0.0)

    # Plafon/kuota ADMIN biasa (0 = tanpa batas; super admin tetap bebas)
    admin_max_concurrent_jobs: Mapped[int] = mapped_column(Integer, default=0)
    admin_daily_gpu_seconds_quota: Mapped[int] = mapped_column(Integer, default=0)
    admin_max_gpu_memory_mb: Mapped[float] = mapped_column(Float, default=0.0)
    admin_max_ram_mb: Mapped[float] = mapped_column(Float, default=0.0)
    admin_max_cpu_threads: Mapped[int] = mapped_column(Integer, default=0)
    admin_max_storage_mb: Mapped[float] = mapped_column(Float, default=0.0)

    # Plafon tambahan kuota GPU harian yang boleh diberikan DOSEN lewat Ruang Kelas
    # (0 = dosen tak boleh memberi; admin tetap bisa).
    class_gpu_bonus_max_seconds: Mapped[int] = mapped_column(Integer, default=7200)

    # Lain-lain
    auto_pip_install: Mapped[bool] = mapped_column(Boolean, default=True)

    # Hosting Web ("Web Saya"). Jumlah web per peran (0 = tanpa batas); CPU/RAM/masa
    # berlaku bawaan semua peran (override per user di Kelola Kebijakan).
    student_max_web_apps: Mapped[int] = mapped_column(Integer, default=1)
    dosen_max_web_apps: Mapped[int] = mapped_column(Integer, default=3)
    admin_max_web_apps: Mapped[int] = mapped_column(Integer, default=0)
    web_cpu: Mapped[float] = mapped_column(Float, default=1.0)
    web_ram_mb: Mapped[float] = mapped_column(Float, default=1024.0)
    web_valid_days: Mapped[int] = mapped_column(Integer, default=90)
    web_max_total: Mapped[int] = mapped_column(Integer, default=20)
    # False = web tidak boleh menghubungi jaringan kampus/layanan internal server.
    web_allow_lan_egress: Mapped[bool] = mapped_column(Boolean, default=False)

    # Model asisten AI per-peran (Ollama). Kosong -> fallback ASSISTANT_MODEL. Editable admin.
    assistant_model_student: Mapped[str] = mapped_column(String(1024), default="")
    assistant_model_dosen: Mapped[str] = mapped_column(String(1024), default="")
    assistant_model_admin: Mapped[str] = mapped_column(String(1024), default="")
    # Model VISION (input gambar); dipakai otomatis saat pesan berisi gambar.
    assistant_model_vision: Mapped[str] = mapped_column(String(128), default="")

    # Pengumuman platform (banner untuk semua user). Kosong = tidak tampil.
    announcement_text: Mapped[str] = mapped_column(Text, default="")
    # Level tampilan banner: info | warning | danger
    announcement_level: Mapped[str] = mapped_column(String(16), default="info")

    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
