"""Router Hosting Web pengguna ("Web Saya") + tinjauan admin.

Pengguna: /web-apps (ajukan, atur, deploy/nyalakan/hentikan, log, hapus).
Admin   : /admin/web-apps (setujui/tolak/tangguhkan/lanjutkan/perpanjang, batas,
          pengecualian akses jaringan kampus).
Rancangan: docs/RENCANA-HOSTING-WEB.md.
"""

from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_active_user, require_admin
from app.core.config import settings
from app.core.database import get_db
from app.core.logging import get_logger
from app.models.user import User, UserRole
from app.models.web_app import (
    RUN_STOPPED,
    RUNTIMES,
    STATUS_APPROVED,
    STATUS_EXPIRED,
    STATUS_PENDING,
    STATUS_REJECTED,
    STATUS_SUSPENDED,
    WebApp,
)
from app.services import audit as audit_svc
from app.services import maintenance as maintenance_svc
from app.services import policy as policy_svc
from app.services import user_policy as user_policy_svc
from app.services import web_secrets
from app.services import webapps as web_svc
from app.services.webapps import WebError, web_manager

logger = get_logger(__name__)
router = APIRouter()
admin_router = APIRouter()

# Status yang dihitung terhadap batas jumlah web pengguna.
_COUNTED = (STATUS_PENDING, STATUS_APPROVED, STATUS_SUSPENDED)


class WebAppCreate(BaseModel):
    name: str = Field(min_length=2, max_length=64)
    description: str = Field(default="", max_length=2000)
    runtime: str = Field(pattern="^(node|python|static)$")
    source_dir: str | None = Field(default=None, max_length=255)
    install_cmd: str | None = Field(default=None, max_length=web_svc.MAX_CMD)
    start_cmd: str | None = Field(default=None, max_length=web_svc.MAX_CMD)
    app_port: int | None = Field(default=None, ge=1024, le=65535)
    lan_enabled: bool = True
    tunnel_enabled: bool = False
    accept_terms: bool = False


class WebAppUpdate(BaseModel):
    description: str | None = Field(default=None, max_length=2000)
    runtime: str | None = Field(default=None, pattern="^(node|python|static)$")
    source_dir: str | None = Field(default=None, max_length=255)
    install_cmd: str | None = Field(default=None, max_length=web_svc.MAX_CMD)
    start_cmd: str | None = Field(default=None, max_length=web_svc.MAX_CMD)
    app_port: int | None = Field(default=None, ge=1024, le=65535)
    lan_enabled: bool | None = None
    tunnel_enabled: bool | None = None
    # Kosongkan ("") untuk menghapus token. Tidak pernah dikirim balik.
    tunnel_token: str | None = Field(default=None, max_length=4096)
    env_set: dict[str, str] | None = None
    env_unset: list[str] | None = None


class ApproveIn(BaseModel):
    valid_days: int | None = Field(default=None, ge=0, le=3650)
    cpu: float | None = Field(default=None, ge=0, le=64)
    ram_mb: float | None = Field(default=None, ge=0)
    note: str = Field(default="", max_length=1000)


class NoteIn(BaseModel):
    note: str = Field(default="", max_length=1000)


class ExtendIn(BaseModel):
    days: int = Field(ge=1, le=3650)


class AdminUpdate(BaseModel):
    cpu: float | None = Field(default=None, ge=0, le=64)
    ram_mb: float | None = Field(default=None, ge=0)
    allow_lan_egress: bool | None = None
    admin_note: str | None = Field(default=None, max_length=1000)


def _bad(exc: WebError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


def _check_enabled() -> None:
    if not settings.WEB_ENABLED:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="Fitur Web Saya belum diaktifkan.")


def _check_maintenance(user: User) -> None:
    if user.role != UserRole.admin:
        maint = maintenance_svc.state()
        if maint.active:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                                detail=maint.message)


async def _own(session: AsyncSession, app_id: int, user: User) -> WebApp:
    app = await session.get(WebApp, app_id)
    if app is None or app.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Web tidak ditemukan.")
    return app


async def _any(session: AsyncSession, app_id: int) -> WebApp:
    app = await session.get(WebApp, app_id)
    if app is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Web tidak ditemukan.")
    return app


def _limits_payload(eff, used: int) -> dict:
    return {
        "enabled": settings.WEB_ENABLED,
        "max_web_apps": eff.max_web_apps,
        "used": used,
        "cpu": eff.web_cpu,
        "ram_mb": eff.web_ram_mb,
        "valid_days": eff.web_valid_days,
        "lan_available": web_svc.lan_available(),
        "lan_host": web_svc.lan_host(),
        "port_range": [settings.WEB_PORT_MIN, settings.WEB_PORT_MAX],
        "firewall_ok": web_manager.fw_ok,
    }


async def _count_user(session: AsyncSession, user_id: int) -> int:
    return int(await session.scalar(
        select(func.count()).select_from(WebApp).where(
            WebApp.user_id == user_id, WebApp.status.in_(_COUNTED),
        )
    ) or 0)


async def _approve(session: AsyncSession, app: WebApp, actor: User, body: ApproveIn) -> None:
    pol = policy_svc.get()
    if pol.web_max_total > 0:
        total = int(await session.scalar(
            select(func.count()).select_from(WebApp).where(
                WebApp.status == STATUS_APPROVED, WebApp.id != app.id,
            )
        ) or 0)
        if total >= pol.web_max_total:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Batas jumlah web di server ({pol.web_max_total}) sudah tercapai.",
            )
    eff = await user_policy_svc.effective(session, app.user_id)
    days = body.valid_days if body.valid_days is not None else eff.web_valid_days
    now = dt.datetime.now(dt.timezone.utc)
    app.cpu = body.cpu if body.cpu is not None else eff.web_cpu
    app.ram_mb = body.ram_mb if body.ram_mb is not None else eff.web_ram_mb
    app.expires_at = now + dt.timedelta(days=days) if days and days > 0 else None
    app.expiry_warned_at = None
    app.extension_requested_at = None
    app.status = STATUS_APPROVED
    app.approved_by = actor.id
    app.approved_at = now
    if body.note:
        app.admin_note = body.note
    if app.lan_enabled and web_svc.lan_available() and app.lan_port is None:
        try:
            app.lan_port = await web_svc.allocate_port(session)
        except WebError as exc:
            raise _bad(exc) from exc


# ======================================================================= pengguna

@router.get("")
async def list_my_apps(
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> dict:
    apps = (await session.scalars(
        select(WebApp).where(WebApp.user_id == current_user.id).order_by(WebApp.id)
    )).all()
    eff = await user_policy_svc.effective(session, current_user.id)
    used = sum(1 for a in apps if a.status in _COUNTED)
    running = [a.id for a in apps if a.run_state != RUN_STOPPED]
    stats = await web_manager.stats(running)
    return {
        "apps": [web_svc.info(a, stats=stats.get(a.id)) for a in apps],
        "limits": _limits_payload(eff, used),
        "runtimes": web_svc.RUNTIME_DEFAULTS,
        "terms": web_svc.TERMS,
        "terms_version": web_svc.TERMS_VERSION,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_app(
    payload: WebAppCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> dict:
    _check_enabled()
    _check_maintenance(current_user)
    if not payload.accept_terms:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Ketentuan pemakaian harus disetujui.")
    if not payload.lan_enabled and not payload.tunnel_enabled:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Pilih minimal satu cara akses: jaringan kampus atau domain sendiri.")
    if payload.lan_enabled and not payload.tunnel_enabled and not web_svc.lan_available():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Akses jaringan kampus belum tersedia di server ini.")
    eff = await user_policy_svc.effective(session, current_user.id)
    used = await _count_user(session, current_user.id)
    if eff.max_web_apps > 0 and used >= eff.max_web_apps:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Batas jumlah web akun Anda ({eff.max_web_apps}) sudah tercapai.",
        )
    slug = web_svc.slugify(payload.name)
    defaults = web_svc.RUNTIME_DEFAULTS[payload.runtime]
    try:
        source_dir = web_svc.validate_source_dir(
            current_user.id, payload.source_dir or f"Web/{slug}")
        install_cmd = web_svc.validate_cmd(
            payload.install_cmd if payload.install_cmd is not None else defaults["install_cmd"],
            "Perintah instal")
        start_cmd = web_svc.validate_cmd(
            payload.start_cmd if payload.start_cmd is not None else defaults["start_cmd"],
            "Perintah jalan")
    except WebError as exc:
        raise _bad(exc) from exc
    now = dt.datetime.now(dt.timezone.utc)
    app = WebApp(
        user_id=current_user.id, name=payload.name.strip(), slug=slug,
        description=payload.description.strip(), runtime=payload.runtime,
        source_dir=source_dir, install_cmd=install_cmd, start_cmd=start_cmd,
        app_port=payload.app_port or defaults["app_port"],
        lan_enabled=payload.lan_enabled and web_svc.lan_available(),
        tunnel_enabled=payload.tunnel_enabled,
        cpu=eff.web_cpu, ram_mb=eff.web_ram_mb,
        terms_accepted_at=now, status=STATUS_PENDING,
    )
    session.add(app)
    await session.flush()
    auto = current_user.role == UserRole.admin
    if auto:
        await _approve(session, app, current_user, ApproveIn(note="Disetujui otomatis (admin)."))
    await audit_svc.log(session, current_user, "web.create", "web_app", app.id,
                        f"{app.name} ({app.runtime}){' auto-setuju' if auto else ''}")
    await session.commit()
    await session.refresh(app)
    web_svc.event(app.id, f"DIAJUKAN oleh user #{current_user.id} ketentuan={web_svc.TERMS_VERSION}")
    if not auto:
        await web_svc.notify_admins(
            "Permohonan Web baru",
            f"{current_user.name} mengajukan web \u201c{app.name}\u201d ({app.runtime}). "
            "Tinjau di Admin \u2192 Hosting Web.",
        )
    return web_svc.info(app)


@router.get("/{app_id}")
async def get_app(
    app_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> dict:
    app = await _own(session, app_id, current_user)
    stats = await web_manager.stats([app.id]) if app.run_state != RUN_STOPPED else {}
    return web_svc.info(app, stats=stats.get(app.id))


@router.patch("/{app_id}")
async def update_app(
    app_id: int,
    payload: WebAppUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> dict:
    app = await _own(session, app_id, current_user)
    changes = payload.model_dump(exclude_unset=True)
    try:
        if "description" in changes:
            app.description = (changes["description"] or "").strip()
        if changes.get("runtime"):
            app.runtime = changes["runtime"]
        if changes.get("source_dir"):
            app.source_dir = web_svc.validate_source_dir(app.user_id, changes["source_dir"])
        if "install_cmd" in changes:
            app.install_cmd = web_svc.validate_cmd(changes["install_cmd"] or "", "Perintah instal")
        if "start_cmd" in changes:
            app.start_cmd = web_svc.validate_cmd(changes["start_cmd"] or "", "Perintah jalan")
        if changes.get("app_port"):
            app.app_port = int(changes["app_port"])
        if "tunnel_enabled" in changes and changes["tunnel_enabled"] is not None:
            app.tunnel_enabled = bool(changes["tunnel_enabled"])
        if "lan_enabled" in changes and changes["lan_enabled"] is not None:
            want = bool(changes["lan_enabled"])
            if want and not web_svc.lan_available():
                raise WebError("Akses jaringan kampus belum tersedia di server ini.")
            app.lan_enabled = want
            if want and app.status == STATUS_APPROVED and app.lan_port is None:
                app.lan_port = await web_svc.allocate_port(session)
        if not app.lan_enabled and not app.tunnel_enabled:
            raise WebError("Pilih minimal satu cara akses: jaringan kampus atau domain sendiri.")
        if "tunnel_token" in changes and changes["tunnel_token"] is not None:
            token = changes["tunnel_token"].strip()
            if token and (len(token) < 20 or any(c.isspace() for c in token)):
                raise WebError("Token tunnel tidak sah. Salin token dari Cloudflare tanpa spasi.")
            app.tunnel_token_enc = web_secrets.encrypt(token)
        if changes.get("env_set") or changes.get("env_unset"):
            env = web_secrets.decrypt_env(app.env_enc)
            for key in changes.get("env_unset") or []:
                env.pop(str(key), None)
            env.update(web_svc.validate_env(changes.get("env_set") or {}))
            if len(env) > web_svc.MAX_ENV_VARS:
                raise WebError(f"Maksimal {web_svc.MAX_ENV_VARS} variabel.")
            app.env_enc = web_secrets.encrypt_env(env)
    except WebError as exc:
        raise _bad(exc) from exc
    await session.commit()
    await session.refresh(app)
    web_svc.event(app.id, "PENGATURAN diubah: " + ", ".join(sorted(changes)))
    return web_svc.info(app)


async def _action_guard(session: AsyncSession, app_id: int, user: User) -> WebApp:
    _check_enabled()
    _check_maintenance(user)
    app = await _own(session, app_id, user)
    if app.status != STATUS_APPROVED:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="Web belum disetujui, ditangguhkan, atau masa berlakunya habis.")
    return app


@router.post("/{app_id}/deploy")
async def deploy_app(
    app_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> dict:
    app = await _action_guard(session, app_id, current_user)
    try:
        web_manager.deploy(app.id, install=True)
    except WebError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return {"ok": True}


@router.post("/{app_id}/start")
async def start_app(
    app_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> dict:
    app = await _action_guard(session, app_id, current_user)
    try:
        web_manager.deploy(app.id, install=False)
    except WebError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return {"ok": True}


@router.post("/{app_id}/stop")
async def stop_app(
    app_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> dict:
    app = await _own(session, app_id, current_user)
    await web_manager.stop_app(app.id, note="")
    return {"ok": True}


@router.get("/{app_id}/logs")
async def app_logs(
    app_id: int,
    tail: int = 300,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> dict:
    app = await _own(session, app_id, current_user)
    return await web_manager.logs(app.id, tail)


@router.post("/{app_id}/extend-request")
async def request_extension(
    app_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> dict:
    app = await _own(session, app_id, current_user)
    if app.status not in (STATUS_APPROVED, STATUS_EXPIRED):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="Perpanjangan hanya untuk web yang disetujui atau sudah habis.")
    app.extension_requested_at = dt.datetime.now(dt.timezone.utc)
    await session.commit()
    web_svc.event(app.id, "PERPANJANGAN diminta")
    await web_svc.notify_admins(
        "Permintaan perpanjangan Web",
        f"{current_user.name} meminta perpanjangan web \u201c{app.name}\u201d.",
    )
    return {"ok": True}


@router.delete("/{app_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_app(
    app_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> None:
    app = await _own(session, app_id, current_user)
    await web_manager.remove_app(app.id)
    await audit_svc.log(session, current_user, "web.delete", "web_app", app.id, app.name)
    await session.delete(app)
    await session.commit()


# ========================================================================== admin

@admin_router.get("")
async def admin_list(
    session: AsyncSession = Depends(get_db),
    _: User = Depends(require_admin),
) -> dict:
    apps = (await session.scalars(select(WebApp).order_by(WebApp.id.desc()))).all()
    owners = {u.id: u for u in (await session.scalars(
        select(User).where(User.id.in_({a.user_id for a in apps} or {0}))
    )).all()}
    stats = await web_manager.stats([a.id for a in apps if a.run_state != RUN_STOPPED])
    pol = policy_svc.get()
    return {
        "apps": [web_svc.info(a, owners.get(a.user_id), stats.get(a.id)) for a in apps],
        "approved_total": sum(1 for a in apps if a.status == STATUS_APPROVED),
        "max_total": pol.web_max_total,
        "allow_lan_egress": pol.web_allow_lan_egress,
        "lan_available": web_svc.lan_available(),
        "lan_host": web_svc.lan_host(),
        "firewall": {"ok": web_manager.fw_ok, "message": web_manager.fw_message},
    }


async def _owner_name(session: AsyncSession, app: WebApp) -> str:
    owner = await session.get(User, app.user_id)
    return owner.name if owner is not None else f"#{app.user_id}"


@admin_router.post("/{app_id}/approve")
async def admin_approve(
    app_id: int,
    payload: ApproveIn,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin),
) -> dict:
    app = await _any(session, app_id)
    if app.status not in (STATUS_PENDING, STATUS_REJECTED):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="Hanya permohonan yang menunggu/ditolak yang bisa disetujui.")
    await _approve(session, app, current_user, payload)
    await audit_svc.log(session, current_user, "web.approve", "web_app", app.id,
                        f"{app.name} cpu={app.cpu} ram={app.ram_mb} s/d={app.expires_at}")
    await session.commit()
    await session.refresh(app)
    web_svc.event(app.id, f"DISETUJUI oleh admin #{current_user.id}")
    await web_svc.notify(
        app.user_id, f"Web \u201c{app.name}\u201d disetujui",
        "Siapkan berkas di folder " + app.source_dir + " lalu tekan Deploy di menu Web Saya.",
    )
    return web_svc.info(app, await session.get(User, app.user_id))


@admin_router.post("/{app_id}/reject")
async def admin_reject(
    app_id: int,
    payload: NoteIn,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin),
) -> dict:
    app = await _any(session, app_id)
    if app.status != STATUS_PENDING:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="Hanya permohonan yang menunggu yang bisa ditolak.")
    app.status = STATUS_REJECTED
    app.admin_note = payload.note
    await audit_svc.log(session, current_user, "web.reject", "web_app", app.id, payload.note)
    await session.commit()
    web_svc.event(app.id, f"DITOLAK oleh admin #{current_user.id}")
    await web_svc.notify(app.user_id, f"Web \u201c{app.name}\u201d ditolak",
                         payload.note or "Hubungi admin untuk keterangan.")
    return web_svc.info(app, await session.get(User, app.user_id))


@admin_router.post("/{app_id}/suspend")
async def admin_suspend(
    app_id: int,
    payload: NoteIn,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin),
) -> dict:
    app = await _any(session, app_id)
    if app.status != STATUS_APPROVED:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="Hanya web yang disetujui yang bisa ditangguhkan.")
    app.status = STATUS_SUSPENDED
    app.admin_note = payload.note
    await audit_svc.log(session, current_user, "web.suspend", "web_app", app.id, payload.note)
    await session.commit()
    await web_manager.stop_app(app.id, note="Ditangguhkan admin.")
    if app.allow_lan_egress:
        await web_manager.sync_firewall()
    await web_svc.notify(app.user_id, f"Web \u201c{app.name}\u201d ditangguhkan",
                         payload.note or "Hubungi admin untuk keterangan.")
    await session.refresh(app)
    return web_svc.info(app, await session.get(User, app.user_id))


@admin_router.post("/{app_id}/resume")
async def admin_resume(
    app_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin),
) -> dict:
    app = await _any(session, app_id)
    if app.status != STATUS_SUSPENDED:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="Web ini tidak sedang ditangguhkan.")
    app.status = STATUS_APPROVED
    await audit_svc.log(session, current_user, "web.resume", "web_app", app.id, "")
    await session.commit()
    if app.allow_lan_egress:
        await web_manager.sync_firewall()
    await web_svc.notify(app.user_id, f"Web \u201c{app.name}\u201d aktif kembali",
                         "Tekan Nyalakan di menu Web Saya untuk menjalankannya lagi.")
    await session.refresh(app)
    return web_svc.info(app, await session.get(User, app.user_id))


@admin_router.post("/{app_id}/extend")
async def admin_extend(
    app_id: int,
    payload: ExtendIn,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin),
) -> dict:
    app = await _any(session, app_id)
    if app.status not in (STATUS_APPROVED, STATUS_EXPIRED):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="Hanya web yang disetujui atau sudah habis yang bisa diperpanjang.")
    now = dt.datetime.now(dt.timezone.utc)
    base = web_svc._aware(app.expires_at) or now
    app.expires_at = max(base, now) + dt.timedelta(days=payload.days)
    app.expiry_warned_at = None
    app.extension_requested_at = None
    if app.status == STATUS_EXPIRED:
        app.status = STATUS_APPROVED
    await audit_svc.log(session, current_user, "web.extend", "web_app", app.id,
                        f"+{payload.days} hari s/d {app.expires_at.isoformat(timespec='minutes')}")
    await session.commit()
    web_svc.event(app.id, f"DIPERPANJANG +{payload.days} hari oleh admin #{current_user.id}")
    await web_svc.notify(
        app.user_id, f"Web \u201c{app.name}\u201d diperpanjang",
        f"Berlaku sampai {app.expires_at.astimezone().strftime('%d/%m/%Y %H.%M')}.",
    )
    await session.refresh(app)
    return web_svc.info(app, await session.get(User, app.user_id))


@admin_router.patch("/{app_id}")
async def admin_update(
    app_id: int,
    payload: AdminUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin),
) -> dict:
    app = await _any(session, app_id)
    changes = payload.model_dump(exclude_unset=True)
    if "allow_lan_egress" in changes and not current_user.is_superadmin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Hanya administrator utama yang boleh memberi pengecualian akses jaringan kampus.",
        )
    if changes.get("cpu") is not None:
        app.cpu = float(changes["cpu"])
    if changes.get("ram_mb") is not None:
        app.ram_mb = float(changes["ram_mb"])
    if changes.get("allow_lan_egress") is not None:
        app.allow_lan_egress = bool(changes["allow_lan_egress"])
    if changes.get("admin_note") is not None:
        app.admin_note = changes["admin_note"]
    await audit_svc.log(session, current_user, "web.update", "web_app", app.id,
                        ", ".join(f"{k}={v}" for k, v in sorted(changes.items())))
    await session.commit()
    await session.refresh(app)
    if "allow_lan_egress" in changes:
        await web_manager.sync_firewall()
    if ("cpu" in changes or "ram_mb" in changes) and app.run_state != RUN_STOPPED:
        await web_manager.apply_limits(app)
    web_svc.event(app.id, "ADMIN mengubah: " + ", ".join(sorted(changes)))
    return web_svc.info(app, await session.get(User, app.user_id))


@admin_router.post("/{app_id}/stop")
async def admin_stop(
    app_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin),
) -> dict:
    app = await _any(session, app_id)
    await web_manager.stop_app(app.id, note="Dihentikan admin.")
    await audit_svc.log(session, current_user, "web.stop", "web_app", app.id, app.name)
    await session.commit()
    return {"ok": True}


@admin_router.post("/firewall/sync")
async def admin_sync_firewall(_: User = Depends(require_admin)) -> dict:
    ok = await web_manager.sync_firewall()
    return {"ok": ok, "message": web_manager.fw_message}
