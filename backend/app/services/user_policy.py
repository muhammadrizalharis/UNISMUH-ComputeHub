"""Resolusi policy efektif per-user (override per-user + fallback default peran)."""

from __future__ import annotations

import dataclasses

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.classroom import ROLE_STUDENT, ClassMember, Classroom
from app.models.user import User, UserRole
from app.models.user_policy import UserPolicy
from app.services import policy as policy_svc
from app.services import quota as quota_svc

OVERRIDE_FIELDS = (
    "daily_gpu_seconds_quota",
    "max_concurrent_jobs",
    "max_time_limit_seconds",
    "max_gpu_memory_mb",
    "max_ram_mb",
    "max_cpu_threads",
    "max_storage_mb",
    "assistant_model",
    "allow_multi_gpu",
    "max_web_apps",
    "web_cpu",
    "web_ram_mb",
    "web_valid_days",
)


@dataclasses.dataclass
class EffectiveUserPolicy:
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


def _merge(
    glob: policy_svc.Policy,
    ov: UserPolicy | None,
    role: UserRole,
    is_superadmin: bool = False,
) -> EffectiveUserPolicy:
    # Basis default = batas peran user (mahasiswa/dosen/admin). Override per-user
    # menimpa per-field. Batas waktu tetap dari policy global (bukan per-peran).
    rl = policy_svc.role_limits(role)

    def pick(attr: str, fallback):
        value = getattr(ov, attr, None) if ov is not None else None
        return value if value is not None else fallback

    # Model asisten default per-peran (dari system_settings via policy global).
    role_model = {
        UserRole.mahasiswa: glob.assistant_model_student,
        UserRole.dosen: glob.assistant_model_dosen,
        UserRole.admin: glob.assistant_model_admin,
    }.get(role, glob.assistant_model_student)

    return EffectiveUserPolicy(
        daily_gpu_seconds_quota=pick(
            "daily_gpu_seconds_quota", rl.daily_gpu_seconds_quota
        ),
        max_concurrent_jobs=pick("max_concurrent_jobs", rl.max_concurrent_jobs),
        max_time_limit_seconds=pick(
            "max_time_limit_seconds", glob.max_job_time_limit_seconds
        ),
        max_gpu_memory_mb=pick("max_gpu_memory_mb", rl.max_gpu_memory_mb),
        max_ram_mb=pick("max_ram_mb", rl.max_ram_mb),
        max_cpu_threads=pick("max_cpu_threads", rl.max_cpu_threads),
        max_storage_mb=pick("max_storage_mb", rl.max_storage_mb),
        assistant_model=pick("assistant_model", role_model),
        # Tak ada default peran: hanya grant per-user oleh super admin.
        allow_multi_gpu=bool(pick("allow_multi_gpu", False)),
        max_web_apps=pick("max_web_apps", policy_svc.web_max_apps(role, is_superadmin)),
        web_cpu=pick("web_cpu", glob.web_cpu),
        web_ram_mb=pick("web_ram_mb", glob.web_ram_mb),
        web_valid_days=pick("web_valid_days", glob.web_valid_days),
    )


async def class_gpu_bonus_map(session: AsyncSession, user_ids: set[int]) -> dict[int, int]:
    """Tambahan kuota GPU harian dari Ruang Kelas (A3): {user_id: detik}.

    Berlaku bagi PESERTA kelas yang tidak diarsipkan dan hari ini (tanggal lokal) ada
    di periodenya. Ikut beberapa kelas -> diambil yang TERBESAR (tidak dijumlah).
    """
    if not user_ids:
        return {}
    today = quota_svc.local_today()
    rows = await session.execute(
        select(ClassMember.user_id, Classroom.gpu_bonus_seconds)
        .join(Classroom, Classroom.id == ClassMember.classroom_id)
        .where(
            ClassMember.user_id.in_(user_ids),
            ClassMember.role == ROLE_STUDENT,
            Classroom.archived.is_(False),
            Classroom.gpu_bonus_seconds > 0,
            Classroom.gpu_bonus_end.is_not(None),
            Classroom.gpu_bonus_end >= today,
            (Classroom.gpu_bonus_start.is_(None)) | (Classroom.gpu_bonus_start <= today),
        )
    )
    out: dict[int, int] = {}
    for uid, secs in rows.all():
        out[uid] = max(out.get(uid, 0), int(secs or 0))
    return out


def _with_bonus(eff: EffectiveUserPolicy, bonus: int) -> EffectiveUserPolicy:
    # Kuota 0 = tanpa batas; bonus hanya menambah kuota yang memang dibatasi.
    if bonus > 0 and eff.daily_gpu_seconds_quota > 0:
        eff.daily_gpu_seconds_quota += bonus
    return eff


async def effective(session: AsyncSession, user_id: int) -> EffectiveUserPolicy:
    user = await session.get(User, user_id)
    ov = await session.get(UserPolicy, user_id)
    role = user.role if user is not None else UserRole.mahasiswa
    sa = bool(getattr(user, "is_superadmin", False)) if user is not None else False
    bonus = (await class_gpu_bonus_map(session, {user_id})).get(user_id, 0)
    return _with_bonus(_merge(policy_svc.get(), ov, role, sa), bonus)


async def effective_map(
    session: AsyncSession, user_ids: set[int]
) -> dict[int, EffectiveUserPolicy]:
    glob = policy_svc.get()
    if not user_ids:
        return {}
    rows = (
        await session.scalars(
            select(UserPolicy).where(UserPolicy.user_id.in_(user_ids))
        )
    ).all()
    by_id = {r.user_id: r for r in rows}
    users = (
        await session.scalars(select(User).where(User.id.in_(user_ids)))
    ).all()
    role_by_id = {u.id: u.role for u in users}
    sa_by_id = {u.id: bool(getattr(u, "is_superadmin", False)) for u in users}
    bonus = await class_gpu_bonus_map(session, user_ids)
    return {
        uid: _with_bonus(
            _merge(
                glob, by_id.get(uid), role_by_id.get(uid, UserRole.mahasiswa),
                sa_by_id.get(uid, False),
            ),
            bonus.get(uid, 0),
        )
        for uid in user_ids
    }


async def get_overrides(session: AsyncSession, user_id: int) -> UserPolicy | None:
    return await session.get(UserPolicy, user_id)


async def set_overrides(
    session: AsyncSession, user_id: int, changes: dict
) -> UserPolicy:
    """Set/ubah override. Nilai None pada sebuah field = hapus override field itu."""
    ov = await session.get(UserPolicy, user_id)
    if ov is None:
        ov = UserPolicy(user_id=user_id)
        session.add(ov)
    for key, value in changes.items():
        if key in OVERRIDE_FIELDS:
            setattr(ov, key, value)
    await session.commit()
    await session.refresh(ov)
    return ov
