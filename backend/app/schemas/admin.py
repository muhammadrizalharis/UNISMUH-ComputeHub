"""Schemas pengaturan sistem (policy) untuk admin."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, Field


class LinuxLimitOut(BaseModel):
    state: Literal["limited", "unlimited", "unavailable"]
    value: float | int | None
    local_value: float | int | None
    source: str | None
    inherited: bool


class LinuxResourceLimitsOut(BaseModel):
    cpu_cores: LinuxLimitOut
    memory_high_bytes: LinuxLimitOut
    memory_max_bytes: LinuxLimitOut
    tasks: LinuxLimitOut


class LinuxOwnershipOut(BaseModel):
    by_computehub: bool
    permanent: bool = False
    external: list[str]


class LinuxAccountLimitsOut(BaseModel):
    uid: int
    username: str
    active: bool
    cgroup: str
    allowed_cpus: str | None
    limits: LinuxResourceLimitsOut | None
    managed: LinuxOwnershipOut | None = None


class LinuxLimitsOut(BaseModel):
    available: bool
    reason: str | None
    read_only: Literal[True]
    writable: bool = False
    source: Literal["cgroup_v2"]
    collected_at: dt.datetime
    users: list[LinuxAccountLimitsOut]


class LinuxLimitsUpdate(BaseModel):
    """Batas satu akun. Field yang tak dikirim = tidak diubah; null = lepaskan batas.
    permanent=True menulis drop-in permanen (bertahan reboot); default runtime."""

    cpu_cores: float | None = Field(default=None, gt=0)
    memory_high_bytes: int | None = Field(default=None, gt=0)
    memory_max_bytes: int | None = Field(default=None, gt=0)
    permanent: bool = False
    confirm_username: str = Field(min_length=1, max_length=64)


class LinuxLimitsWriteOut(BaseModel):
    unit: str
    properties: dict[str, str] = {}
    permanent: bool = False
    dropins: list[str] = []
    removed: list[str] = []
    note: str | None = None


class SettingsOut(BaseModel):
    enforce_gpu: bool
    max_concurrent_jobs: int
    student_max_concurrent_jobs: int
    student_daily_gpu_seconds_quota: int
    default_job_time_limit_seconds: int
    min_job_time_limit_seconds: int
    max_job_time_limit_seconds: int
    runtime_safety_factor: float
    student_max_gpu_memory_mb: float
    student_max_ram_mb: float
    student_max_cpu_threads: int
    student_max_storage_mb: float
    dosen_max_concurrent_jobs: int
    dosen_daily_gpu_seconds_quota: int
    dosen_max_gpu_memory_mb: float
    dosen_max_ram_mb: float
    dosen_max_cpu_threads: int
    dosen_max_storage_mb: float
    admin_max_concurrent_jobs: int
    admin_daily_gpu_seconds_quota: int
    admin_max_gpu_memory_mb: float
    admin_max_ram_mb: float
    admin_max_cpu_threads: int
    admin_max_storage_mb: float
    class_gpu_bonus_max_seconds: int = 7200
    auto_pip_install: bool
    student_max_web_apps: int = 1
    dosen_max_web_apps: int = 3
    admin_max_web_apps: int = 0
    web_cpu: float = 1.0
    web_ram_mb: float = 1024.0
    web_valid_days: int = 90
    web_max_total: int = 20
    web_allow_lan_egress: bool = False
    assistant_model_student: str
    assistant_model_dosen: str
    assistant_model_admin: str
    assistant_model_vision: str
    announcement_text: str
    announcement_level: str


class SettingsUpdate(BaseModel):
    enforce_gpu: bool | None = None
    max_concurrent_jobs: int | None = Field(default=None, ge=1, le=64)
    student_max_concurrent_jobs: int | None = Field(default=None, ge=1, le=32)
    student_daily_gpu_seconds_quota: int | None = Field(default=None, ge=0)
    default_job_time_limit_seconds: int | None = Field(default=None, ge=10)
    min_job_time_limit_seconds: int | None = Field(default=None, ge=10)
    max_job_time_limit_seconds: int | None = Field(default=None, ge=10)
    runtime_safety_factor: float | None = Field(default=None, ge=1.0, le=10.0)
    student_max_gpu_memory_mb: float | None = Field(default=None, ge=0)
    student_max_ram_mb: float | None = Field(default=None, ge=0)
    student_max_cpu_threads: int | None = Field(default=None, ge=0, le=256)
    student_max_storage_mb: float | None = Field(default=None, ge=0)
    dosen_max_concurrent_jobs: int | None = Field(default=None, ge=0, le=32)
    dosen_daily_gpu_seconds_quota: int | None = Field(default=None, ge=0)
    dosen_max_gpu_memory_mb: float | None = Field(default=None, ge=0)
    dosen_max_ram_mb: float | None = Field(default=None, ge=0)
    dosen_max_cpu_threads: int | None = Field(default=None, ge=0, le=256)
    dosen_max_storage_mb: float | None = Field(default=None, ge=0)
    admin_max_concurrent_jobs: int | None = Field(default=None, ge=0, le=64)
    admin_daily_gpu_seconds_quota: int | None = Field(default=None, ge=0)
    admin_max_gpu_memory_mb: float | None = Field(default=None, ge=0)
    admin_max_ram_mb: float | None = Field(default=None, ge=0)
    admin_max_cpu_threads: int | None = Field(default=None, ge=0, le=256)
    admin_max_storage_mb: float | None = Field(default=None, ge=0)
    class_gpu_bonus_max_seconds: int | None = Field(default=None, ge=0, le=86400)
    auto_pip_install: bool | None = None
    student_max_web_apps: int | None = Field(default=None, ge=0, le=100)
    dosen_max_web_apps: int | None = Field(default=None, ge=0, le=100)
    admin_max_web_apps: int | None = Field(default=None, ge=0, le=100)
    web_cpu: float | None = Field(default=None, ge=0, le=64)
    web_ram_mb: float | None = Field(default=None, ge=0)
    web_valid_days: int | None = Field(default=None, ge=0, le=3650)
    web_max_total: int | None = Field(default=None, ge=0, le=500)
    web_allow_lan_egress: bool | None = None
    assistant_model_student: str | None = Field(default=None, max_length=1024)
    assistant_model_dosen: str | None = Field(default=None, max_length=1024)
    assistant_model_admin: str | None = Field(default=None, max_length=1024)
    assistant_model_vision: str | None = Field(default=None, max_length=128)
    announcement_text: str | None = Field(default=None, max_length=2000)
    announcement_level: str | None = Field(default=None, pattern="^(info|warning|danger)$")


class MaintenanceOut(BaseModel):
    """Kondisi mode pemeliharaan (pekerjaan BARU ditahan)."""

    active: bool
    message: str
    since: str | None = None


class MaintenanceUpdate(BaseModel):
    active: bool
    message: str | None = Field(default=None, max_length=500)


class EffectivePolicyOut(BaseModel):
    daily_gpu_seconds_quota: int
    max_concurrent_jobs: int
    max_time_limit_seconds: int
    max_gpu_memory_mb: float
    max_ram_mb: float
    max_cpu_threads: int
    max_storage_mb: float
    assistant_model: str
    allow_multi_gpu: bool
    max_web_apps: int = 0
    web_cpu: float = 1.0
    web_ram_mb: float = 1024.0
    web_valid_days: int = 90


class UserPolicyOverrides(BaseModel):
    daily_gpu_seconds_quota: int | None = None
    max_concurrent_jobs: int | None = None
    max_time_limit_seconds: int | None = None
    max_gpu_memory_mb: float | None = None
    max_ram_mb: float | None = None
    max_cpu_threads: int | None = None
    max_storage_mb: float | None = None
    assistant_model: str | None = None
    allow_multi_gpu: bool | None = None
    max_web_apps: int | None = None
    web_cpu: float | None = None
    web_ram_mb: float | None = None
    web_valid_days: int | None = None


class UserPolicyOut(BaseModel):
    user_id: int
    overrides: UserPolicyOverrides
    effective: EffectivePolicyOut


class UserPolicyUpdate(BaseModel):
    daily_gpu_seconds_quota: int | None = Field(default=None, ge=0)
    max_concurrent_jobs: int | None = Field(default=None, ge=0)
    max_time_limit_seconds: int | None = Field(default=None, ge=0)
    max_gpu_memory_mb: float | None = Field(default=None, ge=0)
    max_ram_mb: float | None = Field(default=None, ge=0)
    max_cpu_threads: int | None = Field(default=None, ge=0, le=256)
    max_storage_mb: float | None = Field(default=None, ge=0)
    assistant_model: str | None = Field(default=None, max_length=1024)
    allow_multi_gpu: bool | None = None
    max_web_apps: int | None = Field(default=None, ge=0, le=100)
    web_cpu: float | None = Field(default=None, ge=0, le=64)
    web_ram_mb: float | None = Field(default=None, ge=0)
    web_valid_days: int | None = Field(default=None, ge=0, le=3650)


class UserUsageOut(BaseModel):
    user_id: int
    name: str
    email: str
    role: str
    jobs_total: int
    jobs_succeeded: int
    jobs_failed: int
    gpu_seconds_24h: float
    gpu_seconds_total: float
